"""thala monitor 協定 3 consumer client（M6 WP-C6／C10）。"""
from __future__ import annotations

import json
import os
import socket
import stat
import threading
import time

import pytest

from paulshaclaw.thala import monitor
from paulshaclaw.thala.monitor import (
    CursorExpired,
    IncompatibleProtocol,
    JobRef,
    MonitorSession,
    NotFound,
    TableQueryFailed,
    ThalaMonitorClient,
    ThalaNotConfigured,
    ThalaUnavailable,
    ViewUnavailable,
    resolve_socket_path,
)
from thala_fake_monitor import (
    OMITTED,
    FakeMonitorServer,
    FakeMonitorState,
    claim_status,
    closure_view,
    doctor_view,
    job_inspect,
    runtime_view,
    table,
)


def test_socket_path_resolution_prefers_explicit_env_then_container_root() -> None:
    assert resolve_socket_path({}) is None
    assert resolve_socket_path({"THALA_HOST_ROOT": "/srv/thala"}) == "/srv/thala/monitor-consumer/sock/monitor.sock"
    assert (
        resolve_socket_path({"THALA_HOST_ROOT": "/srv/thala", "PSC_THALA_CONSUMER_SOCKET": "/run/x/consumer/monitor.sock"})
        == "/run/x/consumer/monitor.sock"
    )


def test_socket_path_falls_back_to_the_standard_direct_deployment_socket(tmp_path) -> None:
    """兩個設定都沒有時，用同 UID 直接部署的標準位置；只有那個 socket 真的存在才算數。"""
    env = {"XDG_RUNTIME_DIR": str(tmp_path)}
    path = tmp_path / "thala-default" / "consumer" / "monitor.sock"
    assert resolve_socket_path(env) is None
    path.parent.mkdir(parents=True)
    path.write_text("", encoding="utf-8")
    assert resolve_socket_path(env) is None, "一般檔案不是 socket"
    path.unlink()
    os.mknod(path, stat.S_IFSOCK | 0o600)  # 不用 bind：pytest 的暫存路徑可能超過 AF_UNIX 長度上限
    assert resolve_socket_path(env) == str(path)
    # 明確設定一律優先，即使指到的 socket 不存在。
    assert resolve_socket_path({**env, "PSC_THALA_CONSUMER_SOCKET": "/run/x.sock"}) == "/run/x.sock"
    assert (
        resolve_socket_path({**env, "THALA_HOST_ROOT": "/srv/thala"})
        == "/srv/thala/monitor-consumer/sock/monitor.sock"
    )


def test_socket_path_fallback_ignores_sockets_of_other_accounts_and_symlinks(tmp_path, monkeypatch) -> None:
    """標準位置只用於同 UID 直接部署：別的帳號擁有的 socket、指向 socket 的 symlink 都不採用。"""
    env = {"XDG_RUNTIME_DIR": str(tmp_path)}
    path = tmp_path / "thala-default" / "consumer" / "monitor.sock"
    path.parent.mkdir(parents=True)
    real = tmp_path / "elsewhere.sock"
    os.mknod(real, stat.S_IFSOCK | 0o600)
    path.symlink_to(real)
    assert resolve_socket_path(env) is None, "symlink 不跟隨"
    path.unlink()
    os.mknod(path, stat.S_IFSOCK | 0o600)
    assert resolve_socket_path(env) == str(path)
    owner = os.geteuid()
    monkeypatch.setattr(os, "geteuid", lambda: owner + 1)
    assert resolve_socket_path(env) is None, "擁有者不是目前帳號"


def test_tests_never_resolve_the_live_consumer_socket() -> None:
    """conftest 的隔離也要涵蓋標準位置，否則在有 Thala 的機器上跑測試會連到真的 socket。"""
    assert resolve_socket_path() is None


def test_unconfigured_client_raises_not_configured() -> None:
    client = ThalaMonitorClient(None)
    assert not client.configured
    with pytest.raises(ThalaNotConfigured):
        client.status()


def test_request_framing_is_one_json_line_with_protocol_3() -> None:
    state = FakeMonitorState()
    state.jobs[("claim-a", "job-1", 2)] = job_inspect(
        "claim-a", "job-1", 2, stage="plan", persona="planner", harness="claude", model="m-2"
    )
    with FakeMonitorServer(state) as server:
        client = ThalaMonitorClient(server.path, timeout=2)
        with client.session() as session:
            session.runtime_status()
            session.status()
            session.decision_queue()
            session.events(after=0, limit=10)
            session.recent_closures(limit=5)
            session.inspect_job("claim-a", JobRef("job-1", 2))
        assert server.connections == 1  # 同一 session 共用一條連線
        assert [request["protocol"] for request in server.requests] == [3] * 6
        assert server.requests[0]["query"] == {"query": "runtime_status"}
        assert server.requests[1]["query"] == {"query": "status", "claim": None}
        assert server.requests[3]["query"] == {"query": "events", "after": 0, "limit": 10}
        assert server.requests[4]["query"] == {"query": "recent_closures", "limit": 5, "before": None}
        assert server.requests[5]["query"] == {
            "query": "inspect",
            "claim": "claim-a",
            "target": {"job": {"job": "job-1", "attempt": 2}},
        }


def test_status_parses_identity_closure_and_tolerates_unknown_keys_and_variants() -> None:
    state = FakeMonitorState(
        runtime=runtime_view(open_claims=3) | {"future_field": {"x": 1}},
        claims=[
            claim_status(
                "claim-a",
                repo="owner/repo-a",
                target_branch="feature/1-x",
                issue="owner/repo-a#1",
                workflow_kind="satisfy_until_done",
                running_jobs=[{"job": "job-1", "attempt": 1}],
                launch_refusals=[[{"job": "job-0", "attempt": 1}, ["job_not_current", "brand_new_refusal"]]],
                rendered={
                    "actions": ["", "等待訂閱 sub-x 的速率限制重置"],
                    "blocked_reasons": [{"retry_exhausted": "build"}, "brand_new_unit_reason"],
                    "waiting_conditions": [{"rate_limit_retry_after": {"subscription": "sub-x"}}],
                    "projection_errors": [{"code": "new_code", "job": None, "cause_code": None, "detail": "d"}],
                    "unknown_rendered_key": 1,
                },
                unknown_claim_key=[1, 2],
            ),
            claim_status(
                "claim-b",
                closed=True,
                closure={"reject": {"reason": "no", "decided_by": "cancel-01"}},
                closure_unix=1_234,
            ),
            claim_status("claim-c", closure={"some_future_closure": {}}),
            {"no_claim_id": True},
        ],
    )
    with FakeMonitorServer(state) as server:
        snapshot = ThalaMonitorClient(server.path, timeout=2).status()
    assert snapshot.runtime.identity.db_identity == "db-a"
    assert snapshot.runtime.identity.runtime_instance_id == "rt-a"
    assert snapshot.runtime.open_claims == 3
    assert [claim.claim for claim in snapshot.claims] == ["claim-a", "claim-b", "claim-c"]
    first = snapshot.claims[0]
    assert first.repo == "owner/repo-a"
    assert first.running_jobs == (JobRef("job-1", 1),)
    assert first.launch_refusals[0].reasons == ("job_not_current", "brand_new_refusal")
    assert [reason.kind for reason in first.blocked_reasons] == ["retry_exhausted", "brand_new_unit_reason"]
    assert first.projection_errors[0].code == "new_code"
    assert first.closure is None
    second = snapshot.claims[1]
    assert second.closure is not None and second.closure.is_cancel
    assert second.closure_unix == 1_234
    assert snapshot.claims[2].closure is not None and snapshot.claims[2].closure.kind == "some_future_closure"


def test_decision_queue_detects_retry_exhausted_and_keeps_unknown_questions() -> None:
    state = FakeMonitorState(
        queue=[
            ["claim-a", {"resolve_blocked": {"retry_exhausted": "build"}}],
            ["claim-a", {"final_approval": "ship-1"}],
            ["claim-b", "some_future_unit_question"],
            ["claim-c", {"some_future_question": {"x": 1}}],
            ["malformed"],
        ]
    )
    with FakeMonitorServer(state) as server:
        queue = ThalaMonitorClient(server.path, timeout=2).decision_queue()
    assert [(item.claim, item.kind) for item in queue] == [
        ("claim-a", "resolve_blocked"),
        ("claim-a", "final_approval"),
        ("claim-b", "some_future_unit_question"),
        ("claim-c", "some_future_question"),
    ]
    assert queue[0].retry_exhausted
    assert not queue[1].retry_exhausted


def test_events_tolerate_unknown_notification_kind() -> None:
    state = FakeMonitorState()
    state.add_notification("claim_closed")
    state.add_notification("brand_new_kind")
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            page = session.events(after=0, limit=10)
    assert [event.kind for event in page.events] == ["claim_closed", "brand_new_kind"]
    assert page.next == 2


def test_inspect_job_extracts_stage_persona_agent_model() -> None:
    state = FakeMonitorState()
    state.jobs[("claim-a", "job-1", 1)] = job_inspect(
        "claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1"
    )
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            detail = session.inspect_job("claim-a", JobRef("job-1", 1))
            with pytest.raises(NotFound):
                session.inspect_job("claim-a", JobRef("job-9", 1))
    assert (detail.stage, detail.persona, detail.agent_model, detail.state) == (
        "build",
        "builder",
        "codex/m-1",
        "launched",
    )


def test_doctor_returns_the_reply_untouched_including_unknown_fields() -> None:
    state = FakeMonitorState(doctor=doctor_view(candidate_refs=7, future_field={"x": 1}))
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path).session() as session:
            assert session.doctor() == state.doctor
        assert server.queries() == [{"query": "doctor"}]


def test_error_replies_map_to_typed_exceptions() -> None:
    with FakeMonitorServer() as server:
        server.overrides["status"] = lambda query: {
            "error": {"view_unavailable": {"claim": "claim-a", "reason": "corrupt"}}
        }
        server.state.add_notification()
        server.state.add_notification()
        server.state.prune_before(2)
        client = ThalaMonitorClient(server.path, timeout=2)
        with client.session() as session:
            with pytest.raises(ViewUnavailable) as excinfo:
                session.status("claim-a")
            assert excinfo.value.reason == "corrupt"
            with pytest.raises(CursorExpired) as expired:
                session.events(after=0, limit=1)
            assert expired.value.oldest == 2


# -- 協定協商（#393 驗收：版本相同、降版重送一次成功、降版後仍不符、超出範圍）--


def test_protocol_negotiation_same_version_sends_once() -> None:
    with FakeMonitorServer() as server:
        ThalaMonitorClient(server.path, timeout=2).runtime_status()
    assert [request["protocol"] for request in server.requests] == [3]


def test_protocol_negotiation_downgrade_resends_once_and_sticks() -> None:
    with FakeMonitorServer(FakeMonitorState(protocol=2)) as server:
        client = ThalaMonitorClient(server.path, timeout=2, supported_protocols=(2, 3))
        client.runtime_status()
        client.runtime_status()
    assert [request["protocol"] for request in server.requests] == [3, 2, 2]


def test_protocol_negotiation_still_mismatched_after_resend_is_incompatible() -> None:
    with FakeMonitorServer() as server:
        # 送 3 → server 支援 2；重送 2 → server 已改成只支援 4：只重送一次就回報不相容。
        server.protocol_script = [2, 4]
        client = ThalaMonitorClient(server.path, timeout=2, supported_protocols=(2, 3))
        with pytest.raises(IncompatibleProtocol) as excinfo:
            client.runtime_status()
    assert excinfo.value.supported == 4
    assert [request["protocol"] for request in server.requests] == [3, 2]


def test_protocol_negotiation_reported_version_out_of_range_is_incompatible() -> None:
    with FakeMonitorServer(FakeMonitorState(protocol=4)) as server:
        with pytest.raises(IncompatibleProtocol) as excinfo:
            ThalaMonitorClient(server.path, timeout=2).runtime_status()
    assert excinfo.value.supported == 4
    assert [request["protocol"] for request in server.requests] == [3]


# -- 傳輸失敗 → ThalaUnavailable -------------------------------------------------


def test_missing_socket_is_unavailable(tmp_path) -> None:
    with pytest.raises(ThalaUnavailable):
        ThalaMonitorClient(str(tmp_path / "absent.sock"), timeout=1).runtime_status()


def test_eof_without_reply_is_unavailable() -> None:
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: "eof"
        with pytest.raises(ThalaUnavailable):
            ThalaMonitorClient(server.path, timeout=2).runtime_status()


def test_timeout_is_unavailable_and_bounded() -> None:
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: "hang"
        started = time.monotonic()
        with pytest.raises(ThalaUnavailable):
            ThalaMonitorClient(server.path, timeout=0.3).runtime_status()
        assert time.monotonic() - started < 3


def test_non_json_reply_is_unavailable() -> None:
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: b"not json\n"
        with pytest.raises(ThalaUnavailable):
            ThalaMonitorClient(server.path, timeout=2).runtime_status()


def test_partial_line_then_close_is_unavailable() -> None:
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: b'{"runtime_status":'
        # 送出半行後 server 會等下一個請求；client 的逾時保證不會卡住。
        with pytest.raises(ThalaUnavailable):
            ThalaMonitorClient(server.path, timeout=0.3).runtime_status()


def test_closures_page_backwards_and_keep_the_raw_reply() -> None:
    state = FakeMonitorState(
        closures=[closure_view(f"claim-{seq}", seq, future_field=seq) for seq in range(1, 6)]
        + [closure_view("claim-old", 0, closure_unix=None)]
    )
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            first = session.recent_closures(limit=4)
            second = session.recent_closures(limit=4, before=first.next)
    assert [item.claim for item in first.closures] == ["claim-5", "claim-4", "claim-3", "claim-2"]
    assert [item.claim for item in second.closures] == ["claim-1", "claim-old"]
    assert second.next is None
    assert first.closures[0].raw == state.closures[4]


def test_inspect_returns_the_whole_reply() -> None:
    state = FakeMonitorState()
    detail = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
    detail["future_field"] = {"x": 1}
    state.jobs[("claim-a", "job-1", 1)] = detail
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            assert session.inspect("claim-a", JobRef("job-1", 1)) == {"job": detail}
            assert session.inspect_job("claim-a", JobRef("job-1", 1)).stage == "build"


def test_tables_and_table_rows_carry_names_counts_filters_and_omitted_cells() -> None:
    state = FakeMonitorState(
        tables={
            "jobs": table("job_id attempt note", ("job-1", 1, None), ("job-1", 2, OMITTED), ("job-2", 2, "x")),
            "empty": table("a"),
        }
    )
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            assert [(info.name, info.rows, info.columns) for info in session.tables()] == [
                ("empty", 0, ("a",)),
                ("jobs", 3, ("job_id", "attempt", "note")),
            ]
            one, null, missing = session.table_rows(
                [("jobs", {"job_id": "job-1", "attempt": 2}), ("jobs", {"note": None}), ("jobs", {"nope": 1})]
            )
            newest, *_ = session.table_rows([("jobs", {})], limit=1)
            (older,) = session.table_rows([("jobs", {})], before=newest.next)
        assert server.queries("table_rows")[0] == {
            "query": "table_rows",
            "table": "jobs",
            "filter": {"job_id": "job-1", "attempt": 2},
            "before": None,
            "limit": 100,
        }
    # 多欄條件要全部符合；未提供的儲存格與 NULL 分得出來，也不會被 null 條件比對到。
    (row,) = one.rows
    assert (row.rowid, row.values, row.omitted) == (2, {"job_id": "job-1", "attempt": 2, "note": None}, ("note",))
    assert [(row.rowid, row.omitted) for row in null.rows] == [(1, ())]
    assert isinstance(missing, NotFound), "一個查詢失敗不影響同一批的其他查詢"
    assert [row.rowid for row in newest.rows] == [3] and newest.next == 3
    assert [row.rowid for row in older.rows] == [2, 1] and older.next is None


def test_older_thala_rejects_table_queries_but_keeps_the_connection() -> None:
    with FakeMonitorServer() as server:
        with ThalaMonitorClient(server.path, timeout=2).session() as session:
            with pytest.raises(TableQueryFailed):
                session.tables()
            assert isinstance(session.table_rows([("jobs", {})])[0], TableQueryFailed)
            assert session.runtime_status().identity.db_identity == "db-a"
        assert server.connections == 1


def test_a_batch_is_sent_before_waiting_for_the_first_reply() -> None:
    """thala 每次等下一個請求至少 10 毫秒；逐一往返的話，展開一個 claim 要多等半秒以上。"""
    ours, theirs = socket.socketpair()

    def serve() -> None:
        with theirs, theirs.makefile("rwb") as stream:
            queries = [json.loads(stream.readline())["query"] for _ in range(3)]  # 收齊三個才回覆
            for query in queries:
                stream.write(json.dumps({"table_rows": {"columns": [query["table"]], "rows": []}}).encode() + b"\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    session = MonitorSession(ours, timeout=2, protocol=3, supported_protocols=(3,))
    replies = session.request_all([{"query": "table_rows", "table": name} for name in "abc"], "table_rows")
    session.close()
    thread.join(timeout=2)
    assert [reply["columns"] for reply in replies] == [["a"], ["b"], ["c"]]


def test_large_batches_are_split_and_stay_in_order(monkeypatch) -> None:
    """一次送太多會讓兩邊都卡在寫入。"""
    sent: list[int] = []
    send_line = MonitorSession._send_line

    def record(session, payload, deadline) -> None:
        sent.append(payload.count(b"\n"))
        send_line(session, payload, deadline)

    state = FakeMonitorState(tables={"t": table("n", *((n,) for n in range(250)))})
    with FakeMonitorServer(state) as server:
        with ThalaMonitorClient(server.path, timeout=5).session() as session:
            monkeypatch.setattr(MonitorSession, "_send_line", record)
            pages = session.table_rows([("t", {"n": n}) for n in range(250)])
    assert sent == [100, 100, 50]
    assert [page.rows[0].values["n"] for page in pages] == list(range(250))


def test_a_batch_of_long_requests_and_replies_does_not_block_both_sides() -> None:
    """thala 逐筆讀、逐筆回；回覆沒人收時它就停止讀請求，兩邊不能都停在寫入。"""
    ours, theirs = socket.socketpair()
    long = "x" * 300_000

    def serve() -> None:
        with theirs, theirs.makefile("rwb") as stream:
            for line in stream:
                name = json.loads(line)["query"]["table"]
                stream.write(json.dumps({"table_rows": {"columns": [name, long], "rows": []}}).encode() + b"\n")
                stream.flush()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    session = MonitorSession(ours, timeout=5, protocol=3, supported_protocols=(3,))
    names = [str(n) for n in range(10)]
    queries = [{"query": "table_rows", "table": name, "filter": {"note": long}} for name in names]
    replies = session.request_all(queries, "table_rows")
    session.close()
    thread.join(timeout=2)
    assert [reply["columns"][0] for reply in replies] == names


def test_client_never_sends_write_shaped_queries() -> None:
    """consumer 只送唯讀查詢；本模組沒有 submit／decide／cancel 之類的請求。"""
    names = {
        "runtime_status",
        "status",
        "decision_queue",
        "next_step",
        "inspect",
        "events",
        "recent_closures",
        "doctor",
        "tables",
        "table_rows",
    }
    source = open(monitor.__file__, encoding="utf-8").read()
    sent = {
        token.split('"')[0]
        for token in source.split('{"query": "')[1:]
    }
    assert sent <= names


# -- 4 MiB 單行邊界（server.rs write_reply：len + 1 > MAX 改回 Malformed） -------------

from paulshaclaw.thala.monitor import MAX_JSON_LINE, Malformed, ThalaMonitorError  # noqa: E402


def _runtime_reply_of_size(total: int) -> bytes:
    prefix = b'{"runtime_status":{"runtime_instance_id":"'
    suffix = b'"}}\n'
    return prefix + b"a" * (total - len(prefix) - len(suffix)) + suffix


def test_reply_of_exactly_max_line_including_newline_is_accepted():
    reply = _runtime_reply_of_size(MAX_JSON_LINE)
    assert len(reply) == MAX_JSON_LINE  # = server 允許的最大回覆（JSON 長度 + 1 == MAX）
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: reply
        summary = ThalaMonitorClient(server.path, timeout=5).runtime_status()
    assert len(summary.identity.runtime_instance_id or "") == MAX_JSON_LINE - len(b'{"runtime_status":{"runtime_instance_id":""}}\n')


def test_reply_one_byte_over_max_line_is_rejected_as_too_large():
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: _runtime_reply_of_size(MAX_JSON_LINE + 1)
        with pytest.raises(ThalaUnavailable, match="回覆過大"):
            ThalaMonitorClient(server.path, timeout=5).runtime_status()


def test_unterminated_oversized_reply_fails_fast_not_by_timeout():
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: b"a" * MAX_JSON_LINE  # 沒有換行、之後也不再送
        started = time.monotonic()
        with pytest.raises(ThalaUnavailable, match="回覆過大"):
            ThalaMonitorClient(server.path, timeout=10).runtime_status()
        assert time.monotonic() - started < 5


def _status_request_bytes(claim: str) -> int:
    import json as _json

    return len(_json.dumps({"protocol": 3, "query": {"query": "status", "claim": claim}}, separators=(",", ":")).encode()) + 1


def test_request_line_boundary_matches_client_rs():
    """client.rs：bytes.len() + 1 > MAX 拒送；含換行正好 MAX 位元組可以送出。"""
    base = _status_request_bytes("")
    exact = "c" * (MAX_JSON_LINE - base)
    assert _status_request_bytes(exact) == MAX_JSON_LINE
    with FakeMonitorServer() as server:
        client = ThalaMonitorClient(server.path, timeout=5)
        with pytest.raises(NotFound):  # 送得出去，server 查無此 claim
            client.status(exact)
        with pytest.raises(ThalaMonitorError, match="exceeds 4 MiB"):
            client.status(exact + "c")
        assert len(server.queries("status")) == 1  # 超長的那個沒有送出


def test_malformed_reply_is_reported_with_too_large_hint():
    from paulshaclaw.thala.consumer import MemoryCursorStore
    from paulshaclaw.thala.poller import ThalaJobsPoller, view_for_error

    assert "回覆過大" in view_for_error(Malformed()).reason
    with FakeMonitorServer() as server:
        server.overrides["status"] = lambda query: {"error": "malformed"}
        view = ThalaJobsPoller(ThalaMonitorClient(server.path, timeout=2), store=MemoryCursorStore()).poll_once()
    assert view.state == "degraded" and "回覆過大" in view.reason
