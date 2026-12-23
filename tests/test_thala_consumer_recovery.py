"""M6 §5.3 consumer 狀態恢復契約（X5）：四個情境各有測試，對假 monitor server 執行。

1. 重啟或查詢中斷、cursor 仍有效：``events(after_cursor)`` 取回；重複收到同一事件結果不變。
2. ``CursorExpired``：丟棄 cursor，重查 status 與 decision queue，從 ``oldest - 1`` 接續。
3. DB 或 runtime 身分改變：視同 cursor 失效；不得拿舊 DB 的 cursor 去查新 DB。
4. 處理事件後、保存 cursor 前當掉：重啟後重播同一批，結果與只處理一次相同。
"""
from __future__ import annotations

import pytest

from paulshaclaw.thala.consumer import (
    CursorState,
    CursorStore,
    MemoryCursorStore,
    ThalaConsumer,
)
from paulshaclaw.thala.monitor import ThalaMonitorClient
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, claim_status, runtime_view


class RecordingHandler:
    """冪等的 handler：以 event_id 為鍵累積效果；``applied`` 記錄每次呼叫（含重播）。"""

    def __init__(self) -> None:
        self.effects: dict[str, str] = {}
        self.closed: set[str] = set()
        self.applied: list[str] = []
        self.snapshots = 0
        self.snapshot_claims: tuple[str, ...] = ()

    def apply_snapshot(self, status, queue) -> None:
        self.snapshots += 1
        self.snapshot_claims = tuple(claim.claim for claim in status.claims)
        self.closed = {claim.claim for claim in status.claims if claim.closure is not None}

    def apply_event(self, event) -> None:
        self.applied.append(event.event_id)
        self.effects[event.event_id] = event.kind
        if event.kind == "claim_closed" and event.claim:
            self.closed.add(event.claim)

    def state(self) -> tuple[dict[str, str], set[str]]:
        return dict(self.effects), set(self.closed)


def _sync(server: FakeMonitorServer, consumer: ThalaConsumer):
    client = ThalaMonitorClient(server.path, timeout=2)
    with client.session() as session:
        return consumer.sync(session)


def _events_queries(server: FakeMonitorServer) -> list[tuple[int, int]]:
    return [(query["after"], query["limit"]) for query in server.queries("events")]


def test_first_sync_without_cursor_queries_authority_then_follows_events(tmp_path) -> None:
    state = FakeMonitorState(claims=[claim_status("claim-a")])
    for _ in range(3):
        state.add_notification()
    store = CursorStore(tmp_path / "cursor.json")
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        result = _sync(server, ThalaConsumer(store, handler))
        assert result.mode == "resync" and result.reason == "no_cursor"
        assert handler.snapshots == 1
        assert [query["query"] for query in server.queries()][:4] == [
            "runtime_status",
            "events",  # events(0, 0)：只驗證 retention、取接續點
            "status",
            "decision_queue",
        ]
    assert store.load() == CursorState(3, "db-a", "rt-a")
    assert len(handler.effects) == 3


# -- 情境 1 -------------------------------------------------------------------


def test_scenario1_restart_with_valid_cursor_replays_from_cursor_and_is_idempotent(tmp_path) -> None:
    state = FakeMonitorState(claims=[claim_status("claim-a")])
    for _ in range(2):
        state.add_notification()
    path = tmp_path / "cursor.json"
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        _sync(server, ThalaConsumer(CursorStore(path), handler))
        assert CursorStore(path).load().cursor == 2
        # 中斷期間新增事件（含結案），consumer 重啟（新的 consumer 物件、同一個 cursor 檔）。
        state.add_notification()
        state.add_notification("claim_closed", "claim-a")
        server.requests.clear()
        restarted = ThalaConsumer(CursorStore(path), handler)
        result = _sync(server, restarted)
        assert result.mode == "replay" and result.reason == "ok"
        assert _events_queries(server)[0][0] == 2  # 以保存的 cursor 取回
        assert not server.queries("status")  # cursor 有效：不必重查 authority
        once = handler.state()
        # 同一批事件再收一次（例如 cursor 檔被還原成舊值）：結果不變。
        CursorStore(path).save(CursorState(2, "db-a", "rt-a"))
        _sync(server, ThalaConsumer(CursorStore(path), handler))
    assert handler.state() == once
    assert handler.closed == {"claim-a"}
    assert handler.applied.count("evt-0004") == 2  # 確實重播過，效果仍只有一份


def test_scenario1_query_interrupted_mid_replay_resumes_from_last_saved_page(tmp_path) -> None:
    state = FakeMonitorState(claims=[claim_status("claim-a")])
    path = tmp_path / "cursor.json"
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        _sync(server, ThalaConsumer(CursorStore(path), handler, page_limit=2))
        for _ in range(5):
            state.add_notification()
        calls = {"n": 0}

        def flaky(query):
            calls["n"] += 1
            if calls["n"] == 2:
                return "eof"  # 第二頁查詢中斷
            return state.events_after(int(query["after"]), int(query["limit"]))

        server.overrides["events"] = flaky
        with pytest.raises(Exception):
            _sync(server, ThalaConsumer(CursorStore(path), handler, page_limit=2))
        assert CursorStore(path).load().cursor == 2  # 第一頁已處理並保存
        server.overrides.clear()
        result = _sync(server, ThalaConsumer(CursorStore(path), handler, page_limit=2))
    assert result.mode == "replay"
    assert CursorStore(path).load().cursor == 5
    assert sorted(handler.effects) == [f"evt-{n:04d}" for n in range(1, 6)]


# -- 情境 2 -------------------------------------------------------------------


def test_scenario2_cursor_expired_discards_cursor_requeries_and_resumes_from_oldest(tmp_path) -> None:
    state = FakeMonitorState(claims=[claim_status("claim-a"), claim_status("claim-b")])
    for _ in range(10):
        state.add_notification()
    state.prune_before(8)  # retention 清掉 1..7
    path = tmp_path / "cursor.json"
    CursorStore(path).save(CursorState(3, "db-a", "rt-a"))
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        result = _sync(server, ThalaConsumer(CursorStore(path), handler))
        names = [query["query"] for query in server.queries()]
    assert result.mode == "resync" and result.reason == "cursor_expired"
    assert handler.snapshots == 1 and handler.snapshot_claims == ("claim-a", "claim-b")
    # runtime_status → events(3) 收到 CursorExpired{oldest: 8} → status → decision_queue → events(7)
    assert names == ["runtime_status", "events", "status", "decision_queue", "events"]
    assert _events_queries(server)[1][0] == 7
    assert CursorStore(path).load() == CursorState(10, "db-a", "rt-a")
    assert sorted(handler.effects) == ["evt-0008", "evt-0009", "evt-0010"]


def test_scenario2_cursor_ahead_of_restored_backup_is_treated_as_expired(tmp_path) -> None:
    """還原換版前備份：DB 身分不變但通知序號倒退，cursor 超過高水位也是 CursorExpired。"""
    state = FakeMonitorState(claims=[claim_status("claim-a")])
    for _ in range(4):
        state.add_notification()
    path = tmp_path / "cursor.json"
    CursorStore(path).save(CursorState(9, "db-a", "rt-a"))
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        result = _sync(server, ThalaConsumer(CursorStore(path), handler))
    assert result.reason == "cursor_expired"
    assert handler.snapshots == 1
    assert CursorStore(path).load().cursor == 4


# -- 情境 3 -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("runtime", "reason"),
    [
        (runtime_view(db_identity="db-new"), "identity_changed"),
        (runtime_view(runtime_instance_id="rt-new"), "identity_changed"),
        (runtime_view(db_identity=None), "identity_missing"),
        (runtime_view(runtime_instance_id=None), "identity_missing"),
    ],
)
def test_scenario3_identity_change_invalidates_cursor_and_never_queries_new_db_with_old_cursor(
    tmp_path, runtime, reason
) -> None:
    state = FakeMonitorState(runtime=runtime, claims=[claim_status("claim-new")])
    # 新 DB：通知序號從頭開始；舊 cursor 50 若被拿去查會落在合法區間外或指到別的事件。
    for _ in range(60):
        state.add_notification()
    path = tmp_path / "cursor.json"
    CursorStore(path).save(CursorState(50, "db-a", "rt-a"))
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        result = _sync(server, ThalaConsumer(CursorStore(path), handler))
        afters = [after for after, _ in _events_queries(server)]
    assert result.mode == "resync" and result.reason == reason
    assert 50 not in afters, "不得拿舊 DB 的 cursor 去查新 DB"
    assert afters[0] == 0  # 接續點由新 DB 決定（events(0, 0) 只驗 retention）
    assert handler.snapshots == 1 and handler.snapshot_claims == ("claim-new",)
    saved = CursorStore(path).load()
    # 身分改變：從新 DB 的接續點重播；身分缺失：每輪都重查 authority，不重播整段事件。
    assert saved.cursor == (60 if reason == "identity_changed" else 0)
    assert len(handler.effects) == (60 if reason == "identity_changed" else 0)
    assert saved.db_identity == runtime.get("db_identity")
    assert saved.runtime_instance_id == runtime.get("runtime_instance_id")


def test_scenario3_old_cursor_is_discarded_before_requery_even_if_requery_fails(tmp_path) -> None:
    state = FakeMonitorState(runtime=runtime_view(db_identity="db-new"))
    path = tmp_path / "cursor.json"
    CursorStore(path).save(CursorState(50, "db-a", "rt-a"))
    with FakeMonitorServer(state) as server:
        server.overrides["status"] = lambda query: "eof"
        with pytest.raises(Exception):
            _sync(server, ThalaConsumer(CursorStore(path), RecordingHandler()))
    assert CursorStore(path).load() is None


# -- 情境 4 -------------------------------------------------------------------


class CrashBeforeSave(Exception):
    pass


class CrashingStore(MemoryCursorStore):
    """第一次保存「事件處理後的 cursor」時當掉（模擬處理後、保存前 crash）。"""

    def __init__(self, inner: CursorStore) -> None:
        super().__init__(inner.load())
        self.inner = inner
        self.crash_next_advance = True

    def save(self, state: CursorState) -> None:
        current = self.inner.load()
        if self.crash_next_advance and current is not None and state.cursor > current.cursor:
            self.crash_next_advance = False
            raise CrashBeforeSave()
        self.inner.save(state)

    def load(self) -> CursorState | None:
        return self.inner.load()

    def clear(self) -> None:
        self.inner.clear()


def test_scenario4_crash_after_processing_before_saving_replays_with_same_result(tmp_path) -> None:
    state = FakeMonitorState(claims=[claim_status("claim-a"), claim_status("claim-b")])
    path = tmp_path / "cursor.json"
    reference = RecordingHandler()
    crashed = RecordingHandler()
    with FakeMonitorServer(state) as server:
        _sync(server, ThalaConsumer(CursorStore(path), crashed))
        baseline = CursorStore(path).load()
        state.add_notification()
        state.add_notification("claim_closed", "claim-b")
        state.add_notification("job_terminal_collected", "claim-a")

        with pytest.raises(CrashBeforeSave):
            _sync(server, ThalaConsumer(CrashingStore(CursorStore(path)), crashed))
        assert CursorStore(path).load() == baseline  # cursor 未前進
        assert len(crashed.applied) == 3  # 事件已處理

        # 重啟：重播同一批。
        result = _sync(server, ThalaConsumer(CursorStore(path), crashed))
        assert result.mode == "replay" and result.events == 3

        # 對照：只處理一次的 consumer。
        reference_path = tmp_path / "reference.json"
        _sync(server, ThalaConsumer(CursorStore(reference_path), reference))
    assert crashed.state() == reference.state()
    assert crashed.applied.count("evt-0002") == 2
    assert CursorStore(path).load().cursor == 3


def test_identity_missing_requeries_authority_every_sync_without_using_cursor(tmp_path):
    state = FakeMonitorState(runtime=runtime_view(db_identity=None), claims=[claim_status("claim-a")])
    for _ in range(5):
        state.add_notification()
    path = tmp_path / "cursor.json"
    handler = RecordingHandler()
    with FakeMonitorServer(state) as server:
        first = _sync(server, ThalaConsumer(CursorStore(path), handler))
        second = _sync(server, ThalaConsumer(CursorStore(path), handler))
        statuses = len(server.queries("status"))
    assert (first.reason, second.reason) == ("no_cursor", "identity_missing")
    assert handler.snapshots == 2 and statuses == 2
    assert handler.applied == []  # 無法確認身分：不重播保留期事件，只靠 authority
