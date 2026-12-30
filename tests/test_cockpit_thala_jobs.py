"""cockpit JOBS 改以 claim 為中心、資料來自 thala monitor（paulshaclaw#393，M6 WP-C6／C10）。

fixture 一律用合成值，不放真實的 claim、job 或 runtime 識別碼。
"""
from __future__ import annotations

import threading
import time
import unittest

import pytest

from paulshaclaw.cockpit.thala_jobs import build_claim_nodes, jobs_border, jobs_message
from paulshaclaw.thala.consumer import CursorStore, MemoryCursorStore
from paulshaclaw.thala.monitor import JobDetail, JobRef, ThalaMonitorClient
from paulshaclaw.thala.poller import INTERVAL_ENV, ThalaJobsPoller, interval_from_env
from paulshaclaw.thala.view import (
    MARK_ANSWER_PENDING,
    MARK_AWAITING_ANSWER,
    MARK_LAUNCH_REFUSED,
    MARK_LAUNCH_REFUSED_HISTORY,
    MARK_NEEDS_CANCEL,
    MARK_PENDING_LAUNCH,
    MARK_RUNNING,
    MISSING,
    STATE_DEGRADED,
    STATE_INCOMPATIBLE,
    STATE_NOT_CONFIGURED,
    STATE_OK,
    STATE_PENDING,
    STATE_UNAVAILABLE,
)
from thala_fake_monitor import (
    FakeMonitorServer,
    FakeMonitorState,
    claim_status,
    job_inspect,
    jobs_view_from,
    runtime_view,
)

READ_ONLY_QUERIES = {"runtime_status", "status", "decision_queue", "events", "inspect", "next_step", "recent_closures"}


def _text(spec) -> str:
    out = "".join(text for text, _ in spec.segments)
    for child in spec.children:
        out += "\n" + _text(child)
    return out


def _claim(view, claim_id):
    return next(claim for claim in view.claims if claim.claim == claim_id)


# -- ingest、標記與渲染 -------------------------------------------------------------


def test_running_pending_answer_and_retry_exhausted_claims_get_their_marks():
    view = jobs_view_from(
        [
            claim_status("claim-run", running_jobs=[{"job": "job-r", "attempt": 1}]),
            claim_status("claim-wait", pending_launch=[{"job": "job-w", "attempt": 2}]),
            claim_status("claim-ask"),
            claim_status("claim-retry", rendered={"actions": [], "blocked_reasons": [{"retry_exhausted": "build"}]}),
            claim_status("claim-strings", rendered={"actions": ["受阻：等待授權版本變更", ""]}),
        ],
        [
            ["claim-ask", {"final_approval": "ship-1"}],
            ["claim-retry", {"resolve_blocked": {"retry_exhausted": "build"}}],
        ],
    )
    assert _claim(view, "claim-run").marks == (MARK_RUNNING,)
    assert _claim(view, "claim-wait").marks == (MARK_PENDING_LAUNCH,)
    assert _claim(view, "claim-ask").marks == (MARK_AWAITING_ANSWER,)
    assert _claim(view, "claim-retry").marks == (MARK_AWAITING_ANSWER, MARK_NEEDS_CANCEL)
    strings = _claim(view, "claim-strings")
    # 只有字串原因的受阻 claim：原樣顯示、不拿字串判斷狀態（沒有任何標記）。
    assert strings.marks == ()
    assert strings.reasons == ("受阻：等待授權版本變更",)
    # 等人的排最前、執行中其次。
    assert [claim.claim for claim in view.claims][:2] == ["claim-ask", "claim-retry"]


def test_multiple_marks_hold_simultaneously_without_overriding():
    view = jobs_view_from(
        [
            claim_status(
                "claim-multi",
                running_jobs=[{"job": "job-1", "attempt": 1}],
                pending_launch=[{"job": "job-2", "attempt": 3}],
                launch_refusals=[
                    [{"job": "job-2", "attempt": 3}, ["reservation_invalid"]],
                    [{"job": "job-2", "attempt": 1}, ["job_not_current"]],
                ],
                pending_answers=2,
            )
        ],
        [["claim-multi", {"approve_child_claim": "child-a"}]],
    )
    claim = view.claims[0]
    assert claim.marks == (
        MARK_AWAITING_ANSWER,
        MARK_RUNNING,
        MARK_PENDING_LAUNCH,
        MARK_LAUNCH_REFUSED,
        MARK_LAUNCH_REFUSED_HISTORY,
        MARK_ANSWER_PENDING,
    )
    refusals = [job for job in claim.jobs if job.role == "refused"]
    assert [(job.ref.attempt, job.current) for job in refusals] == [(3, True), (1, False)]
    text = _text(build_claim_nodes(view, 200)[0])
    for mark in claim.marks:
        assert f"[{mark}]" in text
    assert "啟動受阻（歷史 attempt）" in text
    # 窄一點時放不下的標記收成「+N」，freshness 仍在。
    narrow = "".join(t for t, _ in build_claim_nodes(view, 100)[0].segments)
    assert "+2" in narrow and "推導" in narrow


def test_historical_refusal_only_is_marked_history_not_current():
    view = jobs_view_from(
        [claim_status("claim-h", launch_refusals=[[{"job": "job-1", "attempt": 1}, ["agent_model_ineligible"]]])]
    )
    assert view.claims[0].marks == (MARK_LAUNCH_REFUSED_HISTORY,)


def test_empty_actions_and_empty_refusal_lists_render_without_children():
    view = jobs_view_from([claim_status("claim-empty", rendered={"actions": []}, launch_refusals=[])])
    (spec,) = build_claim_nodes(view, 100)
    assert spec.children == ()
    assert spec.segments[0][0].startswith("  ")  # 無子列補兩格與 Tree 箭頭對齊


def test_job_children_show_stage_persona_agent_model_or_missing():
    details = {
        JobRef("job-1", 1): JobDetail(JobRef("job-1", 1), "build", "builder", "codex/m-1", "launched", True, None)
    }
    view = jobs_view_from(
        [
            claim_status(
                "claim-a",
                running_jobs=[{"job": "job-1", "attempt": 1}],
                pending_launch=[{"job": "job-2", "attempt": 1}],
            )
        ],
        details=details,
    )
    (spec,) = build_claim_nodes(view, 120)
    children = [_text(child) for child in spec.children]
    assert children[0] == "• 執行中 job-1#1 · build · builder · codex/m-1"
    assert children[1] == f"• 等待啟動 job-2#1 · {MISSING} · {MISSING} · {MISSING}"
    assert spec.expand  # 執行中的 claim 預設展開


def test_missing_unknown_fields_and_unknown_enum_variants_are_tolerated():
    view = jobs_view_from(
        [
            {"claim": "claim-min"},  # 幾乎所有欄位都缺
            claim_status(
                "claim-unknown",
                brand_new_field={"nested": [1]},
                rendered={
                    "actions": ["x"],
                    "blocked_reasons": ["brand_new_unit_variant", {"brand_new_variant": {"a": 1}}],
                    "waiting_conditions": [{"brand_new_wait": "sub"}],
                    "brand_new_rendered": True,
                },
                launch_refusals=[[{"job": "job-1", "attempt": 1}, ["brand_new_refusal"]]],
                closure={"brand_new_closure": {}},
            ),
        ],
        [["claim-min", "brand_new_question"], ["claim-min", {"brand_new_struct_question": {"x": 1}}]],
        runtime=runtime_view() | {"brand_new_runtime": 1},
    )
    minimal = _claim(view, "claim-min")
    assert (minimal.repo, minimal.target_branch, minimal.issue, minimal.workflow_kind) == (MISSING,) * 4
    assert minimal.questions == ("brand_new_question", "brand_new_struct_question")
    assert minimal.freshness == f"推導 {MISSING}"
    unknown = _claim(view, "claim-unknown")
    assert unknown.closed and unknown.closure_label == "已結案（brand_new_closure）"
    rendered = "\n".join(_text(spec) for spec in build_claim_nodes(view, 100))
    assert "claim-min" in rendered and "claim-unknown" in rendered


def test_freshness_and_identity_fields_are_shown():
    view = jobs_view_from(
        [
            claim_status(
                "claim-a",
                derived_unix=1_000,
                repo="owner/sample-repo",
                target_branch="feature/1-x",
                issue="owner/sample-repo#1",
            )
        ],
        now=1_090,
    )
    text = _text(build_claim_nodes(view, 140)[0])
    assert "推導 1m前" in text
    assert "#1 · sample-repo · feature/1-x" in text


def test_closed_claims_sink_into_collapsed_group():
    view = jobs_view_from(
        [
            claim_status("claim-done", closure={"done": {"ship_candidate": "s", "merge_operation": "o", "merge_commit": "c", "closing_operations": []}}),
            claim_status("claim-open"),
        ]
    )
    specs = build_claim_nodes(view, 100)
    assert [spec.key for spec in specs] == ["claim-open", "__closed__"]
    assert specs[1].expand is False
    assert "已結案（done）" in _text(specs[1])


def test_closed_claims_are_listed_newest_first():
    """thala 的 status 依 claim 名稱排序；結案群是「最近結案」，依結案時間由新到舊。"""
    from paulshaclaw.thala.view import format_status_text

    done = {"done": {"merge_commit": "c"}}
    view = jobs_view_from(
        [
            claim_status("claim-a-unknown", closure=done),  # 舊紀錄沒有結案時間：排最後
            # 啟動受阻的歷史紀錄不影響順序。
            claim_status(
                "claim-b-old", closure=done, closure_unix=100,
                launch_refusals=[[{"job": "job-1", "attempt": 1}, ["reservation_invalid"]]],
            ),
            claim_status("claim-c-newest", closure=done, closure_unix=300),
            claim_status("claim-d-middle", closure={"reject": {"reason": "r", "decided_by": "d"}}, closure_unix=200),
            claim_status("claim-e-open"),
        ]
    )  # fmt: skip
    opened, closed = build_claim_nodes(view, 100)
    assert opened.key == "claim-e-open"
    assert _text(closed).startswith("• 最近結案 4 件（全部：m）")
    assert [spec.key for spec in closed.children] == [
        "claim-c-newest", "claim-d-middle", "claim-b-old", "claim-a-unknown",
    ]  # fmt: skip
    assert "最近結案: 4" in format_status_text(view)


def test_questions_left_on_closed_claims_are_not_counted_as_pending():
    view = jobs_view_from(
        [
            claim_status(
                "claim-withdrawn",
                closure={"reject": {"reason": "r", "decided_by": "cancel-1"}},
                rendered={"actions": ["x"], "blocked_reasons": [{"retry_exhausted": "build"}]},
            ),
            claim_status("claim-ask"),
        ],
        [
            ["claim-withdrawn", {"resolve_blocked": {"retry_exhausted": "build"}}],
            ["claim-ask", {"final_approval": "ship-1"}],
        ],
    )
    assert view.attention_count == 1
    assert view.decision_count == 1
    assert not _claim(view, "claim-withdrawn").needs_attention
    assert _claim(view, "claim-ask").needs_attention
    assert "1 待回答" in jobs_border(view)[0]


def test_open_count_comes_from_thala_open_claim_count():
    view = jobs_view_from([claim_status("claim-a")], runtime=runtime_view(open_claims=5))
    assert jobs_border(view) == ("JOBS · 5 open", "thala")


@pytest.mark.parametrize(
    ("state", "subtitle"),
    [
        (STATE_PENDING, "thala · 查詢中"),
        (STATE_NOT_CONFIGURED, "thala · 未設定"),
        (STATE_INCOMPATIBLE, "thala · 不相容"),
        (STATE_UNAVAILABLE, "degraded"),
        (STATE_DEGRADED, "degraded"),
    ],
)
def test_non_ok_states_render_a_single_message(state, subtitle):
    from paulshaclaw.thala.view import JobsView

    view = JobsView(state=state, reason="r")
    assert jobs_border(view) == ("JOBS", subtitle)
    message, _ = jobs_message(view)
    assert message


# -- 背景 poller ---------------------------------------------------------------------


def _poller(server: FakeMonitorServer | None, **kwargs) -> ThalaJobsPoller:
    client = ThalaMonitorClient(server.path if server else None, timeout=kwargs.pop("timeout", 2))
    return ThalaJobsPoller(client, store=kwargs.pop("store", MemoryCursorStore()), **kwargs)


def test_poller_end_to_end_matches_thala_open_count_and_jobs(tmp_path):
    state = FakeMonitorState(
        runtime=runtime_view(open_claims=2),
        claims=[
            claim_status(
                "claim-a",
                running_jobs=[{"job": "job-1", "attempt": 1}],
                pending_launch=[{"job": "job-2", "attempt": 1}],
            ),
            claim_status("claim-b"),
        ],
        queue=[["claim-b", {"final_approval": "ship-1"}]],
    )
    state.jobs[("claim-a", "job-1", 1)] = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
    state.jobs[("claim-a", "job-2", 1)] = job_inspect("claim-a", "job-2", 1, stage="review", persona="reviewer", harness="claude", model="m-2")
    store = CursorStore(tmp_path / "cursor.json")
    with FakeMonitorServer(state) as server:
        poller = _poller(server, store=store)
        view = poller.poll_once()
        assert view.state == STATE_OK
        assert view.open_count == 2 and view.open_count_source == "thala"
        claim_a = _claim(view, "claim-a")
        assert [(job.role, job.stage, job.persona, job.agent_model) for job in claim_a.jobs] == [
            ("running", "build", "builder", "codex/m-1"),
            ("pending", "review", "reviewer", "claude/m-2"),
        ]
        assert _claim(view, "claim-b").marks == (MARK_AWAITING_ANSWER,)
        # 第二輪：cursor 有效 → 重播事件；job 細節走快取，不再 inspect。
        inspects_before = len(server.queries("inspect"))
        second = poller.poll_once()
        assert second.sync_note == "replay:ok"
        assert len(server.queries("inspect")) == inspects_before
        assert {query["query"] for query in server.queries()} <= READ_ONLY_QUERIES
    assert store.load() is not None  # cursor 已保存（§5.3）


def test_poller_event_for_claim_invalidates_job_cache():
    state = FakeMonitorState(claims=[claim_status("claim-a", running_jobs=[{"job": "job-1", "attempt": 1}])])
    state.jobs[("claim-a", "job-1", 1)] = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
    with FakeMonitorServer(state) as server:
        poller = _poller(server)
        poller.poll_once()
        poller.poll_once()
        assert len(server.queries("inspect")) == 1
        state.add_notification("job_launched", "claim-a")
        poller.poll_once()
        assert len(server.queries("inspect")) == 2


@pytest.mark.parametrize("failure", ["eof", "hang", "malformed", "missing"])
def test_poller_degrades_on_timeout_eof_or_failure(failure):
    if failure == "missing":
        view = ThalaJobsPoller(ThalaMonitorClient("/nonexistent/thala/monitor.sock", timeout=0.3), store=MemoryCursorStore()).poll_once()
        assert view.state == STATE_UNAVAILABLE
        return
    with FakeMonitorServer() as server:
        if failure == "malformed":
            server.overrides["runtime_status"] = lambda query: {"error": "malformed"}
        else:
            server.overrides["runtime_status"] = lambda query: failure
        started = time.monotonic()
        view = _poller(server, timeout=0.3).poll_once()
        assert time.monotonic() - started < 3
    assert view.state in {STATE_UNAVAILABLE, STATE_DEGRADED}
    message, color = jobs_message(view)
    assert message.startswith("degraded") and color == "#FBBF24"


def test_poller_reports_incompatible_protocol():
    with FakeMonitorServer(FakeMonitorState(protocol=9)) as server:
        view = _poller(server).poll_once()
    assert view.state == STATE_INCOMPATIBLE and view.supported_protocol == 9


def test_poller_survives_unexpected_internal_errors():
    class Boom(MemoryCursorStore):
        def load(self):
            raise RuntimeError("boom")

    with FakeMonitorServer() as server:
        view = _poller(server, store=Boom()).poll_once()
    assert view.state == STATE_DEGRADED and "RuntimeError" in view.reason


def test_unconfigured_poller_starts_no_thread_and_reports_not_configured():
    created = []
    poller = ThalaJobsPoller(ThalaMonitorClient(None), thread_factory=lambda **kw: created.append(kw))
    poller.start()
    assert created == []
    assert poller.latest().state == STATE_NOT_CONFIGURED


def test_background_poll_never_blocks_latest_and_publishes_degraded():
    with FakeMonitorServer() as server:
        release = threading.Event()

        def slow(query):
            release.wait(5)
            return "eof"

        server.overrides["runtime_status"] = slow
        updates: list = []
        poller = _poller(server, timeout=2, interval=60)
        poller.start(on_update=updates.append)
        try:
            started = time.monotonic()
            view = poller.latest()  # 背景查詢卡住時，UI 取值仍立即返回
            assert time.monotonic() - started < 0.1
            assert view.state == STATE_PENDING
            release.set()
            deadline = time.monotonic() + 5
            while not updates and time.monotonic() < deadline:
                time.sleep(0.02)
        finally:
            poller.stop()
    assert updates and updates[-1].state == STATE_UNAVAILABLE
    assert poller.latest().state == STATE_UNAVAILABLE


# -- cockpit 整合：UI 不因 thala 卡住而阻塞，也不當掉 ------------------------------------

try:
    from textual.app import App as _TextualApp

    HAS_TEXTUAL = hasattr(_TextualApp, "run_test")
except Exception:  # pragma: no cover
    HAS_TEXTUAL = False


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class CockpitNonBlockingTests(unittest.IsolatedAsyncioTestCase):
    def _app(self, poller):
        from paulshaclaw.cockpit.actions import LayoutActionService
        from paulshaclaw.cockpit.app import CockpitApp
        from paulshaclaw.cockpit.models import PaneRecord

        pane = PaneRecord("%0", "main", "0", "cockpit", "python", 0, 0, 120, 40, True)
        return CockpitApp.from_snapshot(
            panes=(pane,),
            cockpit_pane_id="%0",
            cockpit_session_name="main",
            jobs_by_pane={},
            actions=LayoutActionService(),
            jobs_poller=poller,
        )

    async def test_cockpit_shows_pending_then_degraded_without_blocking_ui(self):
        with FakeMonitorServer() as server:
            release = threading.Event()

            def slow(query):
                release.wait(5)
                return "eof"

            server.overrides["runtime_status"] = slow
            poller = _poller(server, timeout=3, interval=60)
            app = self._app(poller)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                jobs = app.query_one("#global-jobs")
                started = time.monotonic()
                app._refresh_jobs_panel()  # thala 卡住時 UI 刷新仍立即完成
                assert time.monotonic() - started < 0.2
                assert "查詢中" in str(jobs.root.children[0].label)
                release.set()
                deadline = time.monotonic() + 6
                while str(jobs.border_subtitle) != "degraded" and time.monotonic() < deadline:
                    await pilot.pause(0.1)
                assert poller.latest().state == STATE_UNAVAILABLE
                assert str(jobs.border_subtitle) == "degraded"
                assert "degraded" in str(jobs.root.children[0].label)
            deadline = time.monotonic() + 3
            while poller.running and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not poller.running
            assert poller._thread is None or not poller._thread.is_alive()

    async def test_shutdown_does_not_block_ui_and_thread_really_ends(self):
        """關閉時背景執行緒正卡在查詢：unmount 不長時間 join，執行緒在查詢結束後確實結束，
        也不會再回呼 UI 或發布該輪結果。"""
        with FakeMonitorServer() as server:
            entered = threading.Event()
            release = threading.Event()

            def stuck(query):
                entered.set()
                release.wait(10)
                return "eof"

            server.overrides["runtime_status"] = stuck
            poller = _poller(server, timeout=8, interval=60)
            app = self._app(poller)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                assert entered.wait(3), "背景執行緒應已卡在 runtime_status"
                thread = poller._thread
                assert thread is not None and thread.is_alive()
            # 離開 run_test 會 unmount → stop()：此時執行緒仍卡著，stop 不得等滿逾時。
            started = time.monotonic()
            assert poller.stop() is False
            assert time.monotonic() - started < 0.5
            assert poller._thread is thread and thread.is_alive()
            assert not poller.running
            published_before = poller.latest()
            release.set()
            thread.join(5)
            assert not thread.is_alive()
            assert poller.latest() is published_before  # 停止後的結果不發布
            assert poller.stop() is True and poller._thread is None


# -- 主列寬度不變式（審查 important #2）與節點 key ------------------------------------

from paulshaclaw.cockpit.jobs_panel import _display_width  # noqa: E402

_ARROW = 2
_GUIDE = 2


def _is_detail(spec):
    """job／原因／待回答／投影錯誤子列；其餘（群組、claim 列）都是主列。"""
    return "/job/" in spec.key or "/reason/" in spec.key or spec.key.endswith(("/questions", "/projection-errors"))


def _main_rows(specs, depth=1):
    """(主列顯示寬度含箭頭／guide, 主列文字, spec, depth)：走所有群組與 claim 列，略過 job／原因子列。
    群組列沒有推導時間，以 view 的 claim key 區分群組與 claim。"""
    for spec in specs:
        if _is_detail(spec):
            continue
        text = "".join(t for t, _ in spec.segments)
        width = _GUIDE * (depth - 1) + (_ARROW if spec.children else 0) + _display_width(text)
        yield width, text, spec, depth
        yield from _main_rows(spec.children, depth + 1)


def _node(specs, key):
    """依 key 找節點（樹的任何層級）。"""
    stack = list(specs)
    while stack:
        spec = stack.pop()
        if spec.key == key:
            return spec
        stack.extend(spec.children)
    raise KeyError(key)


def _crowded_view(now=1_090):
    nine_marks = claim_status(
        "claim-with-a-rather-long-identifier-0001",
        repo="owner/sample-repo-with-long-name",
        target_branch="feature/393-thala-jobs-claim-centric-panel",
        issue="owner/sample-repo-with-long-name#393",
        derived_unix=1_000,
        running_jobs=[{"job": "job-1", "attempt": 1}],
        pending_launch=[{"job": "job-2", "attempt": 3}],
        launch_refusals=[
            [{"job": "job-2", "attempt": 3}, ["reservation_invalid"]],
            [{"job": "job-2", "attempt": 1}, ["job_not_current"]],
        ],
        pending_answers=1,
        view_stale=True,
        rendered={
            "actions": ["x"],
            "blocked_reasons": [{"retry_exhausted": "build"}],
            "projection_errors": [{"code": "facts_unavailable", "job": None, "cause_code": None, "detail": "d"}],
        },
    )
    branch_only = claim_status(
        "claim-b",
        target_branch="feature/1-very-long-branch-name-that-eats-the-row",
        repo="owner/repo-b",
        issue="owner/repo-b#1",
        derived_unix=1_000,
    )
    closed = claim_status(
        "claim-closed-with-long-id-0002",
        closure={"reject": {"reason": "r", "decided_by": "cancel-1"}},
        target_branch="feature/2-closed",
        derived_unix=1_000,
    )
    return jobs_view_from(
        [nine_marks, branch_only, closed],
        [["claim-with-a-rather-long-identifier-0001", {"resolve_blocked": {"retry_exhausted": "build"}}]],
        now=now,
    )


def test_crowded_fixture_really_has_nine_marks():
    view = _crowded_view()
    assert len(view.claims[0].marks) == 9


@pytest.mark.parametrize("width", [24, 40, 60, 88, 120, 200])
def test_main_rows_never_exceed_width_and_keep_freshness(width):
    view = _crowded_view()
    claim_keys = {claim.claim for claim in view.claims}
    specs = build_claim_nodes(view, width)
    rows = list(_main_rows(specs))
    # 兩個 repo 群、兩個 open claim、已結案群頭、群內一個 claim（已結案只有一個 repo，不畫 repo 層）。
    assert len(rows) == 6
    for row_width, text, spec, depth in rows:
        assert row_width <= width, (width, depth, text)
        if spec.key in claim_keys and width >= 40:
            assert "推導 1m前" in text, (width, text)


def test_overflowing_marks_collapse_into_plus_n():
    specs = build_claim_nodes(_crowded_view(), 60)
    text = "".join(t for t, _ in _node(specs, "claim-with-a-rather-long-identifier-0001").segments)
    assert "+" in text
    shown = text.count("[")
    hidden = int(text.split("+")[1].split()[0])
    assert shown + hidden == 9


def test_branch_does_not_push_out_freshness_at_88():
    specs = build_claim_nodes(_crowded_view(), 88)
    text = "".join(t for t, _ in _node(specs, "claim-b").segments)
    assert "claim-b" in text and "推導 1m前" in text


def test_wide_panel_has_no_ellipsis():
    specs = build_claim_nodes(_crowded_view(), 400)
    for _, text, _, _ in _main_rows(specs):
        assert "…" not in text and "+" not in text.split("推導")[0].replace("+N", ""), text
    head = _node(specs, "claim-with-a-rather-long-identifier-0001")
    assert "feature/393-thala-jobs-claim-centric-panel" in "".join(t for t, _ in head.segments)


@pytest.mark.parametrize("width", [40, 88, 200])
def test_expand_arrow_does_not_shift_alignment(width):
    """有子節點（Tree 加 2 欄箭頭）與沒子節點（補 2 格）的主列：glyph 與標記同欄起點。"""
    view = jobs_view_from(
        [
            claim_status("claim-run", running_jobs=[{"job": "job-1", "attempt": 1}]),
            claim_status("claim-leaf"),
            claim_status("claim-longer-identifier", rendered={"actions": ["r"]}),
        ]
    )
    specs = build_claim_nodes(view, width)
    glyph_cols, trailer_cols = set(), set()
    for spec in specs:
        arrow = _ARROW if spec.children else 0
        first = spec.segments[0][0]
        glyph_cols.add(arrow + _display_width(first) - _display_width(first.lstrip()))
        trailer_cols.add(arrow + _display_width(spec.segments[0][0] + spec.segments[1][0]))
    assert glyph_cols == {_ARROW}
    assert len(trailer_cols) == 1


def test_node_keys_are_stable_and_unique():
    first = build_claim_nodes(_crowded_view(), 88)
    second = build_claim_nodes(_crowded_view(), 88)

    def keys(specs):
        out = []
        for spec in specs:
            out.append(spec.key)
            out.extend(keys(spec.children))
        return out

    assert keys(first) == keys(second)
    assert len(keys(first)) == len(set(keys(first)))
    # 同一個 JobRef 同時是等待啟動與啟動受阻：role 不同，key 不撞。
    job_keys = [key for key in keys(first) if "/job/" in key]
    assert "claim-with-a-rather-long-identifier-0001/job/pending/job-2#3" in job_keys
    assert "claim-with-a-rather-long-identifier-0001/job/refused/job-2#3" in job_keys
    # 寬度不同不影響 key（重排時展開狀態與游標得以保留）。
    assert keys(build_claim_nodes(_crowded_view(), 40)) == keys(first)


@pytest.mark.parametrize("width", range(0, 60))
def test_fit_trailer_never_exceeds_budget(width):
    from paulshaclaw.cockpit.jobs_panel import _fit_trailer

    parts = ("sample-repo", "feature/393-thala-jobs-claim-centric-panel", "owner/sample-repo#393")
    assert _display_width(_fit_trailer(parts, width)) <= max(width, 0)


# -- cursor 存不了不擋顯示（審查 minor #4） ------------------------------------------


class _FailingStore(MemoryCursorStore):
    def __init__(self, *, fail_load=False, fail_save=False, fail_clear=False):
        super().__init__()
        self.fail_load, self.fail_save, self.fail_clear = fail_load, fail_save, fail_clear

    def load(self):
        if self.fail_load:
            raise PermissionError("read-only state dir")
        return super().load()

    def save(self, state):
        if self.fail_save:
            raise OSError(28, "No space left on device")
        super().save(state)

    def clear(self):
        if self.fail_clear:
            raise PermissionError("read-only state dir")
        super().clear()


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"fail_save": True}, "cursor 無法保存（OSError）"),
        ({"fail_load": True}, "cursor 無法讀取（PermissionError）"),
        ({"fail_clear": True}, "cursor 無法清除（PermissionError）"),
    ],
)
def test_cursor_store_failure_only_warns_and_keeps_jobs_visible(kwargs, expected):
    state = FakeMonitorState(claims=[claim_status("claim-a")], runtime=runtime_view(open_claims=1))
    state.add_notification()
    with FakeMonitorServer(state) as server:
        view = _poller(server, store=_FailingStore(**kwargs)).poll_once()
    assert view.state == STATE_OK
    assert [claim.claim for claim in view.claims] == ["claim-a"]
    assert expected in view.warnings
    title, subtitle = jobs_border(view)
    assert title == "JOBS · 1 open" and f"⚠ {expected}" in subtitle
    from paulshaclaw.thala.view import format_status_text

    assert f"⚠ {expected}" in format_status_text(view)


def test_failed_save_replays_next_round_without_breaking():
    state = FakeMonitorState(claims=[claim_status("claim-a")])
    store = _FailingStore(fail_save=True)
    with FakeMonitorServer(state) as server:
        poller = _poller(server, store=store)
        first = poller.poll_once()
        second = poller.poll_once()  # 沒有保存成功的 cursor → 再重查一次 authority，照樣顯示
    assert first.state == second.state == STATE_OK
    assert second.sync_note == "resync:no_cursor"


# -- 結案只看 authority（審查 minor #10：移除未使用的 closed_hints） ---------------------


def test_claim_closed_event_only_invalidates_and_never_marks_closed():
    from paulshaclaw.thala.monitor import Notification
    from paulshaclaw.thala.poller import ClaimEventTracker

    tracker = ClaimEventTracker()
    event = Notification(7, "evt-7", "claim-a", "claim_closed", 7, None, None)
    tracker.apply_event(event)
    tracker.apply_event(event)  # 重播：冪等
    assert tracker.take() == ({"claim-a"}, False)
    assert not hasattr(tracker, "closed_hints")


def test_view_ignores_claim_closed_event_until_status_has_closure():
    state = FakeMonitorState(claims=[claim_status("claim-a", running_jobs=[{"job": "job-1", "attempt": 1}])])
    with FakeMonitorServer(state) as server:
        poller = _poller(server)
        poller.poll_once()
        state.add_notification("claim_closed", "claim-a")
        lagging = poller.poll_once()  # 事件到了，但 status 還沒有 closure
        assert not lagging.claims[0].closed
        state.claims[0]["closure"] = {"reject": {"reason": "r", "decided_by": "cancel-1"}}
        state.claims[0]["running_jobs"] = []
        settled = poller.poll_once()
    assert settled.claims[0].closed and settled.claims[0].closure_label == "已結案（cancel）"


# -- job 子列寬度預算與大量 claim 重建時間（收尾 minor #1、#2） ------------------------


def _job_rows(specs, depth=1):
    """(含 guide 縮排的顯示寬度, 文字)：所有 job 子列（包含各群組底下 claim 的 job）。"""
    for spec in specs:
        if "/job/" in spec.key:
            text = "".join(t for t, _ in spec.segments)
            yield _GUIDE * (depth - 1) + _display_width(text), text
        yield from _job_rows(spec.children, depth + 1)


@pytest.mark.parametrize("width", [24, 40, 60, 88, 200])
def test_job_rows_never_exceed_width(width):
    view = _crowded_view()
    rows = list(_job_rows(build_claim_nodes(view, width)))
    assert len(rows) == 4  # 執行中、等待啟動、兩筆啟動受阻
    for row_width, text in rows:
        assert row_width <= width, (width, text)


def test_job_rows_keep_role_and_ref_before_details_when_narrow():
    rows = [text for _, text in _job_rows(build_claim_nodes(_crowded_view(), 40))]
    assert rows[0].startswith("• 執行中 job-1#1")
    wide = [text for _, text in _job_rows(build_claim_nodes(_crowded_view(), 200))]
    assert wide[2] == f"• 啟動受阻 job-2#3 · {MISSING} · {MISSING} · {MISSING} · reservation_invalid"


def test_rebuilding_many_claims_is_linear_enough_for_the_ui_thread():
    claims = [
        claim_status(
            f"claim-{index:05d}",
            running_jobs=[{"job": f"job-{index:05d}", "attempt": 1}],
            target_branch=f"feature/{index}-x",
            closure={"reject": {"reason": "r", "decided_by": "d"}} if index % 5 == 0 else None,
        )
        for index in range(2000)
    ]
    view = jobs_view_from(claims)
    started = time.perf_counter()
    specs = build_claim_nodes(view, 120)
    elapsed = time.perf_counter() - started
    assert len(specs) == 1601  # 1600 個未結案 + 已結案群
    # 寬鬆門檻（O(n²) 時 1000 個就約 1.7 秒）；只防退化，不量效能。
    assert elapsed < 1.5, elapsed


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class TreeHorizontalOverflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_expanded_claims_and_jobs_fit_the_panel_without_horizontal_scroll(self):
        """實際交給 Tree 排版：主列與 job 子列全展開後，虛擬寬度不超過面板寬度。

        原因行是 thala 的說明文字，刻意不截斷（交給橫向捲動），所以 fixture 不帶原因。
        """
        from textual.app import App

        from paulshaclaw.cockpit.jobs_panel import JobsPanel

        class Host(App):
            def compose(self):
                yield JobsPanel(id="global-jobs")

        view = jobs_view_from(
            [
                claim_status(
                    "claim-with-a-rather-long-identifier-0001",
                    repo="owner/sample-repo-with-long-name",
                    target_branch="feature/393-thala-jobs-claim-centric-panel",
                    running_jobs=[{"job": "job-with-long-identifier-1", "attempt": 12}],
                    pending_launch=[{"job": "job-2", "attempt": 3}],
                    launch_refusals=[[{"job": "job-2", "attempt": 3}, ["reservation_invalid", "job_not_current"]]],
                    pending_answers=1,
                ),
                claim_status("claim-closed", closure={"done": {}}),
            ]
        )
        # 對照：不套預算時最長的 job 子列（含 guide 縮排）比 50 欄面板寬，這個檢查不是空驗證。
        unbudgeted = max(
            _display_width(f"• {job.role_label} {job.ref.label} · -- · -- · -- · {'、'.join(job.refusals)}")
            for job in view.claims[0].jobs
        )
        assert unbudgeted + _GUIDE > 50
        for width in (50, 80):
            app = Host()
            async with app.run_test(size=(width, 30)) as pilot:
                panel = app.query_one("#global-jobs", JobsPanel)
                panel.set_nodes(lambda w: build_claim_nodes(view, w))
                await pilot.pause()
                pending = list(panel.root.children)
                while pending:  # 全部展開（含 repo／issue 群與 job 子列）
                    node = pending.pop()
                    node.expand()
                    pending.extend(node.children)
                await pilot.pause()
                assert panel.virtual_size.width <= panel.size.width, (width, panel.virtual_size, panel.size)


# -- 停止中再啟動：記成待啟動，由同一條執行緒接手（收尾 minor #4） ------------------------


def _poller_threads():
    return [t for t in threading.enumerate() if t.name == "thala-jobs-poller" and t.is_alive()]


def test_start_while_old_thread_is_stopping_resumes_on_the_same_thread():
    with FakeMonitorServer(FakeMonitorState(claims=[claim_status("claim-a")])) as server:
        entered = threading.Event()
        release = threading.Event()
        calls = {"n": 0}

        def first_call_stuck(query):
            calls["n"] += 1
            if calls["n"] == 1:
                entered.set()
                release.wait(10)
                return "eof"
            return {"runtime_status": runtime_view()}

        server.overrides["runtime_status"] = first_call_stuck
        poller = _poller(server, timeout=8, interval=60)
        before = set(_poller_threads())
        assert poller.start() is True
        assert entered.wait(3)
        thread = poller._thread
        assert poller.stop() is False and not poller.running

        updates: list = []
        assert poller.start(on_update=updates.append) is False  # 舊的還沒結束：記成待啟動
        assert poller.pending_start
        assert set(_poller_threads()) - before == {thread}  # 沒有起第二條

        release.set()
        deadline = time.monotonic() + 5
        while not updates and time.monotonic() < deadline:
            time.sleep(0.02)
        try:
            assert updates and updates[-1].state == STATE_OK  # 待啟動自動生效、恢復輪詢
            assert poller.running and poller._thread is thread  # 同一條執行緒接手
            assert not poller.pending_start
            assert set(_poller_threads()) - before == {thread}
            assert poller.start() is True  # 已在輪詢：不起第二條
            assert set(_poller_threads()) - before == {thread}
        finally:
            poller.stop(timeout=5)
        assert not thread.is_alive()


def test_stop_cancels_a_pending_start():
    with FakeMonitorServer() as server:
        entered = threading.Event()
        release = threading.Event()

        def stuck(query):
            entered.set()
            release.wait(10)
            return "eof"

        server.overrides["runtime_status"] = stuck
        poller = _poller(server, timeout=8, interval=60)
        poller.start()
        assert entered.wait(3)
        thread = poller._thread
        poller.stop()
        assert poller.start() is False and poller.pending_start
        poller.stop()  # 再次停止：取消待啟動
        assert not poller.pending_start
        release.set()
        thread.join(5)
        assert not thread.is_alive() and not poller.running
        assert poller.start() is True  # 舊的結束後可以正常再啟動
        poller.stop(timeout=5)


# -- 輪詢間隔的邊界值（終審 #2） ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 30.0),
        ("", 30.0),
        ("abc", 30.0),
        ("5", 30.0),
        ("-1", 30.0),
        ("600", 600.0),
        # 非有限值：inf 會讓 Event.wait 溢位、執行緒結束；nan 會立即返回而忙迴圈打 socket。
        ("inf", 30.0),
        ("-inf", 30.0),
        ("1e999", 30.0),
        ("nan", 30.0),
        # 有限但過大：同樣會溢位，收斂到上限。
        ("1e10", 3600.0),
        ("3601", 3600.0),
    ],
)
def test_poll_interval_is_always_finite_and_bounded(raw, expected):
    env = {} if raw is None else {INTERVAL_ENV: raw}
    assert interval_from_env(env) == expected


# -- 受阻標記與標題計數（終審 #4、#7） ------------------------------------------------

ISOLATION_INCIDENT = {"isolation_incident": {"job": {"job": "job-1", "attempt": 1}, "kind": "k"}}


def _blocked(claim, *reasons, **overrides):
    return claim_status(claim, rendered={"actions": ["目前受阻"], "blocked_reasons": list(reasons)}, **overrides)


def _status_line(view, claim_id):
    from paulshaclaw.thala.view import format_status_text

    return next(line for line in format_status_text(view).splitlines() if line.startswith(f"- {claim_id} "))


@pytest.mark.parametrize(
    ("reason", "mark"),
    [
        ({"retry_exhausted": "build"}, "需 cancel 或調整授權"),
        ({"adversarial_review_exhausted": {"rounds": 4}}, "需 cancel 或調整授權"),
        (ISOLATION_INCIDENT, "受阻"),
        # 「衝突後 builder 未產生變更」只能靠診斷文字辨識（#393 不准），所以給一般標記。
        ({"no_legal_path": {"diagnostics": [{"resource_policy": "x"}]}}, "受阻"),
        ("no_eligible_agent_model", "受阻"),
        ({"brand_new_reason": {"a": 1}}, "受阻"),
        ({"odd": 1, "shape": 2}, "受阻"),
    ],
)
def test_every_blocked_open_claim_is_marked_coloured_and_sorted_first(reason, mark):
    from paulshaclaw.cockpit.thala_jobs import claim_color

    view = jobs_view_from([claim_status("claim-ok"), _blocked("claim-stuck", reason)])
    assert [claim.claim for claim in view.claims] == ["claim-stuck", "claim-ok"]
    stuck, ordinary = view.claims
    assert stuck.marks == (mark,) and ordinary.marks == ()
    assert stuck.needs_attention and not ordinary.needs_attention
    assert claim_color(stuck) == "#EF4444" != claim_color(ordinary)
    segments = build_claim_nodes(view, 120)[0].segments
    assert (f"[{mark}] ", "#EF4444") in segments
    assert f"[{mark}]" in _status_line(view, "claim-stuck")
    # 沒有可回答的詢問：標題不得說成「待回答」，且與狀態文字一致。
    assert jobs_border(view)[0] == "JOBS · 2 open · 1 需處理"
    from paulshaclaw.thala.view import format_status_text

    assert "待回答 0 · 需處理 1 ·" in format_status_text(view)


def test_blocked_claim_with_an_offered_question_counts_as_awaiting_answer_only():
    """一般受阻且 thala 提供 resolve_blocked 詢問：回答就能處理，不重複算進「需處理」。"""
    from paulshaclaw.cockpit.thala_jobs import claim_color
    from paulshaclaw.thala.view import format_status_text

    reason = {"no_legal_path": {"diagnostics": []}}
    view = jobs_view_from(
        [_blocked("claim-ask", reason), _blocked("claim-cancel", {"retry_exhausted": "verify"})],
        [
            ["claim-ask", {"resolve_blocked": reason}],
            ["claim-ask", {"approve_child_claim": "child-a"}],
        ],
    )
    asked = _claim(view, "claim-ask")
    assert asked.marks == (MARK_AWAITING_ANSWER, "受阻")
    assert claim_color(asked) == "#F97316"
    assert jobs_border(view)[0] == "JOBS · 2 open · 1 待回答 · 1 需處理"
    # 狀態文字用同一個 claim 數；題數不同時另外註明。
    assert "待回答 1（2 題） · 需處理 1 ·" in format_status_text(view)


#: 68 欄終端機裡 JOBS 面板的可寫寬度（JobsPanel._panel_width）。
NARROW_PANEL = 62
NO_LEGAL_PATH = {"no_legal_path": {"diagnostics": []}}


def _narrow_rows(claims, queue=()):
    view = jobs_view_from(claims, queue, now=1_035)  # 推導 35s前
    rows = {}
    for width, text, spec, _ in _main_rows(build_claim_nodes(view, NARROW_PANEL)):
        assert width <= NARROW_PANEL and "推導 35s前" in text, text
        rows[spec.key] = text
    return rows


@pytest.mark.parametrize("length", [12, 27, 28, 40])
def test_narrow_panel_names_the_awaiting_answer_mark_beside_a_long_claim_name(length):
    """thala 對受阻 claim 逾期後會另外提供 resolve_blocked 詢問：「受阻」不得把「待主 agent 回答」擠成 +2。"""
    name = "c" * length
    rows = _narrow_rows(
        [_blocked("claim-ask", NO_LEGAL_PATH, derived_unix=1_000), _blocked(name, NO_LEGAL_PATH, derived_unix=1_000)],
        [["claim-ask", {"resolve_blocked": NO_LEGAL_PATH}], [name, {"resolve_blocked": NO_LEGAL_PATH}]],
    )
    for text in rows.values():
        assert f"[{MARK_AWAITING_ANSWER}]" in text and "+" not in text, text
    if length <= 28:
        assert name in rows[name]  # 欄寬不因標記縮短，claim 名稱完整


@pytest.mark.parametrize("length", [12, 26, 28, 40])
@pytest.mark.parametrize("reason", [{"retry_exhausted": "build"}, {"adversarial_review_exhausted": {"rounds": 4}}])
def test_narrow_panel_names_the_needs_cancel_mark_beside_a_long_claim_name(reason, length):
    name = "c" * length
    rows = _narrow_rows(
        [
            _blocked("claim-cancel", reason, derived_unix=1_000),
            _blocked("claim-busy", reason, derived_unix=1_000, running_jobs=[{"job": "job-1", "attempt": 1}]),
            claim_status(name, derived_unix=1_000),
        ]
    )
    assert f"[{MARK_NEEDS_CANCEL}] 推導" in rows["claim-cancel"]
    assert f"[{MARK_NEEDS_CANCEL}] +1 推導" in rows["claim-busy"] or f"[{MARK_NEEDS_CANCEL}] [{MARK_RUNNING}]" in rows["claim-busy"]


def test_blocked_mark_stays_when_the_question_is_about_something_else():
    view = jobs_view_from([_blocked("claim-ask", NO_LEGAL_PATH)], [["claim-ask", {"approve_child_claim": "child-a"}]])
    text = "".join(part for part, _ in build_claim_nodes(view, 120)[0].segments)
    assert f"[{MARK_AWAITING_ANSWER}] [受阻] " in text


def test_needs_cancel_claim_is_still_counted_when_it_also_has_another_question():
    view = jobs_view_from(
        [_blocked("claim-both", {"adversarial_review_exhausted": {"rounds": 4}})],
        [["claim-both", {"approve_child_claim": "child-a"}]],
    )
    assert view.claims[0].marks == (MARK_AWAITING_ANSWER, MARK_NEEDS_CANCEL)
    assert jobs_border(view)[0] == "JOBS · 1 open · 1 待回答 · 1 需處理"


@pytest.mark.parametrize(
    "closure", [{"done": {}}, {"reject": {"reason": "r", "decided_by": "cancel-1"}}, {"brand_new_closure": {}}]
)
def test_closed_claims_never_get_marks(closure):
    """thala 的 done claim 常留著 no_legal_path；已結案的只顯示結案標籤，不標記也不計數。"""
    view = jobs_view_from(
        [
            _blocked(
                "claim-closed",
                {"no_legal_path": {"diagnostics": []}},
                {"retry_exhausted": "build"},
                {"adversarial_review_exhausted": {"rounds": 4}},
                ISOLATION_INCIDENT,
                closure=closure,
                view_stale=True,
                pending_answers=1,
                running_jobs=[{"job": "job-1", "attempt": 1}],
            )
        ],
        [["claim-closed", {"resolve_blocked": {"retry_exhausted": "build"}}]],
    )
    claim = view.claims[0]
    assert claim.marks == () and not claim.needs_attention
    assert jobs_border(view)[0] == "JOBS · 0 open"
    group = build_claim_nodes(view, 200)[0]
    (row,) = group.children
    text = "".join(part for part, _ in row.segments)
    assert text.count("[") == 1 and f"[{claim.closure_label}]" in text


# -- Core 停擺時 tick 變舊（終審 #0） -------------------------------------------------


def test_old_core_tick_is_warned_and_open_count_is_not_labelled_as_thala_live_count():
    """Core 停擺但 monitor 照常回覆：thala 的計數停在最後一次 tick，不得當成即時計數。"""
    from paulshaclaw.thala.view import format_status_text

    six_hours = 6 * 3600
    view = jobs_view_from(
        [claim_status("claim-a")], runtime=runtime_view(open_claims=0, tick_unix=100_000), now=100_000 + six_hours
    )
    warning = "Core 已 360 分鐘沒有 tick，資料可能過時"
    assert view.warnings == (warning,)
    assert (view.open_count, view.open_count_source) == (1, "status")
    title, subtitle = jobs_border(view)
    assert title == "JOBS · 1 open" and subtitle == f"thala · 本頁計數 · ⚠ {warning}"
    text = format_status_text(view)
    assert f"⚠ {warning}" in text and "open: 1（本頁未結案數）" in text


@pytest.mark.parametrize(
    ("tick_age", "stale"), [(-5, False), (0, False), (180, False), (181, True), (3_600, True)]
)
def test_core_tick_threshold_is_three_minutes(tick_age, stale):
    view = jobs_view_from([], runtime=runtime_view(open_claims=4, tick_unix=100_000), now=100_000 + tick_age)
    assert bool(view.warnings) is stale
    assert view.open_count_source == ("status" if stale else "thala")


def test_missing_core_tick_is_not_flagged():
    view = jobs_view_from([claim_status("claim-a")], runtime=runtime_view())
    assert view.warnings == () and view.open_count_source == "status"


def test_poller_puts_the_stale_core_warning_before_other_warnings():
    state = FakeMonitorState(
        claims=[claim_status("claim-a")], runtime=runtime_view(open_claims=1, tick_unix=int(time.time()) - 600)
    )
    with FakeMonitorServer(state) as server:
        view = _poller(server, store=_FailingStore(fail_save=True)).poll_once()
    assert view.state == STATE_OK and len(view.warnings) == 2
    assert view.warnings[0].startswith("Core 已 10 分鐘沒有 tick")
    assert "⚠ Core 已 10 分鐘沒有 tick" in jobs_border(view)[1]


# -- 補查 inspect 卡住或變慢時保留已拿到的結果（終審 #1） --------------------------------


def _running_state(count: int) -> FakeMonitorState:
    state = FakeMonitorState(
        claims=[
            claim_status(f"claim-{index}", running_jobs=[{"job": f"job-{index}", "attempt": 1}])
            for index in range(count)
        ],
        queue=[["claim-0", {"final_approval": "ship-1"}]],
    )
    for index in range(count):
        state.jobs[(f"claim-{index}", f"job-{index}", 1)] = job_inspect(
            f"claim-{index}", f"job-{index}", 1, stage="build", persona="builder", harness="h", model="m"
        )
    return state


@pytest.mark.parametrize("failure", ["hang", "eof"])
def test_failed_inspect_keeps_status_queue_and_cached_details(failure):
    state = _running_state(2)
    with FakeMonitorServer(state) as server:

        def second_job_fails(query):
            job = query["target"]["job"]["job"]
            return {"inspect": {"job": state.jobs[("claim-0", "job-0", 1)]}} if job == "job-0" else failure

        server.overrides["inspect"] = second_job_fails
        poller = _poller(server, timeout=0.4)
        for _ in range(2):  # 該 job 每輪都卡住：面板仍持續顯示
            view = poller.poll_once()
            assert view.state == STATE_OK
            assert [claim.claim for claim in view.claims] == ["claim-0", "claim-1"]
            assert _claim(view, "claim-0").marks == (MARK_AWAITING_ANSWER, MARK_RUNNING)
            assert [_claim(view, f"claim-{i}").jobs[0].stage for i in (0, 1)] == ["build", MISSING]
            assert len(view.warnings) == 1 and "只顯示部分結果" in view.warnings[0]
            assert "⚠ 補查 job 細節" in jobs_border(view)[1]
        assert len(server.queries("inspect")) == 3  # job-0 走快取，只有失敗的再問一次

        # 中途放棄的那一輪也記下 job → claim：事件仍能讓已快取的細節失效。
        state.add_notification("job_launched", "claim-0")
        del server.overrides["inspect"]
        recovered = poller.poll_once()
        assert len(server.queries("inspect")) == 5
    assert recovered.warnings == ()
    assert _claim(recovered, "claim-1").jobs[0].stage == "build"


def test_slow_inspects_stop_at_the_per_poll_time_budget(monkeypatch):
    monkeypatch.setattr("paulshaclaw.thala.poller.INSPECT_BUDGET_SECONDS", 0.5)
    state = _running_state(10)
    with FakeMonitorServer(state) as server:

        def slow(query):
            time.sleep(0.15)
            ref = query["target"]["job"]
            return {"inspect": {"job": state.jobs[(query["claim"], ref["job"], ref["attempt"])]}}

        server.overrides["inspect"] = slow
        poller = _poller(server, timeout=5)
        started = time.monotonic()
        view = poller.poll_once()
        elapsed = time.monotonic() - started
        assert elapsed < 1.2, elapsed  # 10 個都等完要 1.5 秒
        assert view.state == STATE_OK and len(view.claims) == 10
        done = sum(1 for claim in view.claims if claim.jobs[0].stage == "build")
        assert 1 <= done < 10
        assert len(view.warnings) == 1 and "只顯示部分結果" in view.warnings[0]
        # 已補到的留在快取，下一輪接著補其餘的。
        again = poller.poll_once()
        assert sum(1 for claim in again.claims if claim.jobs[0].stage == "build") > done


# -- 取得時間以收到 status 為準，推導時間可依重畫當下重算（終審 #3） ----------------------


def test_fetch_time_is_when_the_status_reply_arrived_not_when_the_poll_ended():
    state = _running_state(1)
    with FakeMonitorServer(state) as server:
        asked_inspect: list[float] = []

        def inspect(query):
            asked_inspect.append(time.time())
            return {"inspect": {"job": state.jobs[("claim-0", "job-0", 1)]}}

        server.overrides["inspect"] = inspect
        poller = _poller(server)
        for mode in ("resync", "replay"):  # 兩條取得 status 的路徑
            before = time.time()
            view = poller.poll_once()
            assert view.sync_note.startswith(mode)
            assert before <= view.fetched_unix <= asked_inspect[-1]
            state.add_notification("job_launched", "claim-0")  # 讓下一輪再補查一次
        assert len(asked_inspect) == 2


def test_view_without_derived_time_keeps_missing_freshness_when_aged():
    view = jobs_view_from([{"claim": "claim-min"}, claim_status("claim-a", derived_unix=1_000)], now=1_005)
    aged = view.with_ages_at(1_090)
    assert [_claim(aged, name).freshness for name in ("claim-min", "claim-a")] == [f"推導 {MISSING}", "推導 1m前"]
    assert aged.fetched_unix == view.fetched_unix == 1_005


# -- 兩個 repo 共用分支名：各列只顯示自己的 repo、工作與受阻原因（JOBS 回歸） ------------------


def _row_text(spec) -> str:
    return "".join(text for text, _ in spec.segments)


@pytest.mark.parametrize("width", [120, 200])
def test_same_branch_name_in_two_repos_never_crosses_rows(width):
    """兩個 repo 都用 feature/7-shared-branch：每個 claim 的主列與子列只能出現自己的 repo、
    job 與受阻原因，另一個 repo 的內容不得串進同一列。"""
    shared_branch = "feature/7-shared-branch"
    details = {
        JobRef("job-alpha-1", 1): JobDetail(JobRef("job-alpha-1", 1), "build", "builder", "codex/m-alpha", "launched", True, None),
        JobRef("job-beta-2", 2): JobDetail(JobRef("job-beta-2", 2), "review", "reviewer", "claude/m-beta", "launched", True, None),
    }
    view = jobs_view_from(
        [
            claim_status(
                "claim-alpha-7",
                repo="owner/alpha-repo",
                target_branch=shared_branch,
                derived_unix=1_000,
                running_jobs=[{"job": "job-alpha-1", "attempt": 1}],
                rendered={"actions": ["受阻：等待 alpha 授權版本變更"], "blocked_reasons": [NO_LEGAL_PATH]},
            ),
            claim_status(
                "claim-beta-7",
                repo="owner/beta-repo",
                target_branch=shared_branch,
                derived_unix=1_000,
                pending_launch=[{"job": "job-beta-2", "attempt": 2}],
                rendered={"actions": ["受阻：等待 beta 上游 CI 結果"], "blocked_reasons": [NO_LEGAL_PATH]},
            ),
        ],
        details=details,
        now=1_090,
    )
    specs = build_claim_nodes(view, width)
    alpha_group = _node(specs, "open/repo/owner/alpha-repo")
    beta_group = _node(specs, "open/repo/owner/beta-repo")
    assert "alpha-repo" in _row_text(alpha_group) and "beta" not in _text(alpha_group)
    assert "beta-repo" in _row_text(beta_group) and "alpha" not in _text(beta_group)
    alpha, = alpha_group.children
    beta, = beta_group.children
    assert (alpha.key, beta.key) == ("claim-alpha-7", "claim-beta-7")

    # repo 在群組標題，列內只列自己的 claim、共用分支與推導時間。
    alpha_row, beta_row = _row_text(alpha), _row_text(beta)
    assert "alpha-repo" not in alpha_row and "claim-alpha-7" in alpha_row and shared_branch in alpha_row
    assert "beta" not in alpha_row and "claim-beta-7" not in alpha_row
    assert "beta-repo" not in beta_row and "claim-beta-7" in beta_row and shared_branch in beta_row
    assert "alpha" not in beta_row and "claim-alpha-7" not in beta_row
    assert "推導 1m前" in alpha_row and "推導 1m前" in beta_row

    # 子列：自己的 job、stage／persona／model 與原因可見；另一庫的 job 與原因不在這棵子樹。
    alpha_children = [_text(child) for child in alpha.children]
    beta_children = [_text(child) for child in beta.children]
    assert "• 執行中 job-alpha-1#1 · build · builder · codex/m-alpha" in alpha_children
    assert "↳ 受阻：等待 alpha 授權版本變更" in alpha_children
    assert not any("beta" in text or "job-beta-2" in text or "m-beta" in text for text in alpha_children)
    assert "• 等待啟動 job-beta-2#2 · review · reviewer · claude/m-beta" in beta_children
    assert "↳ 受阻：等待 beta 上游 CI 結果" in beta_children
    assert not any("alpha" in text or "job-alpha-1" in text or "m-alpha" in text for text in beta_children)


# -- JOBS 依 repo → issue 分群（paulshaclaw#407） ----------------------------------------


def _skeleton(specs):
    """樹的骨架：只留群組與 claim 列的 key（略過 job／原因子列），用來固定結構與順序。"""
    return [(spec.key, _skeleton(spec.children)) for spec in specs if not _is_detail(spec)]


def _flat(specs):
    for spec in specs:
        yield spec
        yield from _flat(spec.children)


def _labels(specs):
    """群組標題文字（略過 glyph）。"""
    return ["".join(t for t, _ in spec.segments[1:]) for spec in specs]


def _grouped_view(now=1_035):
    """合成的多 repo 面板：兩個同名 project、一個缺 repo、同 issue 兩張＋單張、已結案一張。"""
    claims = [
        claim_status("claim-b1", repo="beta/tools", derived_unix=1_000),
        claim_status("claim-c1", repo="solo", derived_unix=1_000, rendered={"actions": ["x"], "blocked_reasons": [NO_LEGAL_PATH]}),
        claim_status(
            "claim-a1", repo="alpha/tools", issue="alpha/tools#5", target_branch="feature/5-x", derived_unix=1_000,
            running_jobs=[{"job": "job-1", "attempt": 1}],
        ),
        claim_status("claim-a2", repo="alpha/tools", issue="alpha/tools#5", target_branch="feature/5-y", derived_unix=1_000),
        claim_status("claim-a3", repo="alpha/tools", issue="alpha/tools#6", derived_unix=1_000),
        claim_status("claim-n1", derived_unix=1_000),
        claim_status("claim-d1", repo="solo", derived_unix=1_000, closure={"done": {"merge_commit": "c"}}),
    ]
    return jobs_view_from(claims, [["claim-b1", {"final_approval": "ship-1"}]], now=now)


def test_repos_group_in_priority_order_with_owner_qualified_names_and_counts():
    specs = build_claim_nodes(_grouped_view(), 120)
    assert _skeleton(specs) == [
        ("open/repo/beta/tools", [("claim-b1", [])]),
        ("open/repo/solo", [("claim-c1", [])]),
        (
            "open/repo/alpha/tools",
            [
                ("open/repo/alpha/tools/issue/alpha/tools#5", [("claim-a1", []), ("claim-a2", [])]),
                ("claim-a3", []),
            ],
        ),
        ("open/repo/--", [("claim-n1", [])]),
        ("__closed__", [("claim-d1", [])]),  # 已結案只有一個 repo：不畫 repo 層
    ]
    # 同名 project（tools）來自不同 owner → 完整 owner/name；標題列帶未結案數與非零的待回答／需處理／執行中。
    assert _labels(specs[:4]) == [
        "beta/tools · 未結案 1 · 待回答 1",
        "solo · 未結案 1 · 需處理 1",
        "alpha/tools · 未結案 3 · 執行中 1",
        "-- · 未結案 1",
    ]
    assert all(spec.expand for spec in specs[:4]) and not specs[4].expand


def test_issue_group_needs_two_open_claims_and_singles_keep_their_issue_number():
    specs = build_claim_nodes(_grouped_view(), 200)
    alpha = _node(specs, "open/repo/alpha/tools")
    group = _node(specs, "open/repo/alpha/tools/issue/alpha/tools#5")
    assert _labels([group]) == ["#5 · 2 張"] and group.expand
    single = _node(specs, "claim-a3")
    assert "#6" in _row_text(single) and "tools" not in _row_text(single)
    for child, branch in zip(group.children, ("feature/5-x", "feature/5-y"), strict=True):
        row = _row_text(child)
        assert branch in row and "#5" not in row and "tools" not in row
    assert [child.key for child in alpha.children] == [group.key, "claim-a3"]


def test_closed_single_issues_keep_their_number_before_a_long_branch():
    done = {"done": {"merge_commit": "c"}}
    branch = "feature/" + "long-" * 12
    view = jobs_view_from(
        [
            claim_status("claim-a", repo="org/sample-project", issue="129", target_branch=branch, closure=done, derived_unix=1_000),
            claim_status("claim-b", repo="org/sample-project", issue="org/sample-project#144", target_branch=branch, closure=done, derived_unix=1_000),
            claim_status("claim-" + "x" * 44, repo="org/other", closure=done, derived_unix=1_000),
        ],
        now=1_090,
    )
    # 120 欄含邊框、留白與捲動條，面板內可寫 114 欄。
    narrow = build_claim_nodes(view, 114)
    wide = build_claim_nodes(view, 220)
    for key, issue in (("claim-a", "#129"), ("claim-b", "#144")):
        row = _row_text(_node(narrow, key))
        assert issue in row and "推導 1m前" in row
        assert "sample-project" not in row and "feature/" not in row
        assert f"{issue} · {branch}" in _row_text(_node(wide, key))
        exact = _display_width(row.replace(" …", "")) + 4  # 最近結案與 repo 的 guide
        assert issue in _row_text(_node(build_claim_nodes(view, exact), key))


def test_claims_without_repo_form_their_own_group_and_single_repo_has_no_repo_layer():
    view = jobs_view_from(
        [claim_status("claim-x", repo="owner/only", issue="owner/only#1", derived_unix=1_000), claim_status("claim-y", repo="owner/only", issue="owner/only#1", derived_unix=1_000)]
    )
    specs = build_claim_nodes(view, 120)
    assert _skeleton(specs) == [("open/issue/owner/only#1", [("claim-x", []), ("claim-y", [])])]
    assert _labels(specs) == ["#1 · 2 張"]  # 只有一個 repo：頂層直接是 issue 群，沒有 repo 層

    missing = jobs_view_from([claim_status("claim-m", derived_unix=1_000), claim_status("claim-r", repo="owner/r", derived_unix=1_000)])
    # 缺 repo 的 claim 自成「--」群；兩個群依各自最優先的 claim（view 順序）排列。
    assert _skeleton(build_claim_nodes(missing, 120)) == [
        ("open/repo/--", [("claim-m", [])]),
        ("open/repo/owner/r", [("claim-r", [])]),
    ]


def test_all_closed_leaves_only_the_collapsed_group_with_repo_and_issue_layers():
    done = {"done": {"merge_commit": "c"}}
    view = jobs_view_from(
        [
            claim_status("claim-p", repo="alpha/tools", issue="alpha/tools#2", closure=done, derived_unix=1_000),
            claim_status("claim-q", repo="alpha/tools", issue="alpha/tools#2", closure=done, derived_unix=1_000),
            claim_status("claim-r", repo="beta/tools", closure=done, derived_unix=1_000),
        ]
    )
    specs = build_claim_nodes(view, 120)
    assert [spec.key for spec in specs] == ["__closed__"] and specs[0].expand is False
    assert _skeleton(specs) == [
        (
            "__closed__",
            [
                (
                    "closed/repo/alpha/tools",
                    [("closed/repo/alpha/tools/issue/alpha/tools#2", [("claim-p", []), ("claim-q", [])])],
                ),
                ("closed/repo/beta/tools", [("claim-r", [])]),
            ],
        )
    ]
    assert all(not node.expand for node in _flat(specs[0].children))
    assert _labels(specs[0].children) == ["alpha/tools · 已結案 2", "beta/tools · 已結案 1"]


def test_repo_group_order_follows_the_top_priority_claim_even_when_it_comes_later():
    """alpha 的一般 claim 原本排在前面；但 beta 的待回答最優先，beta 群就排到最前。"""
    view = jobs_view_from(
        [
            claim_status("claim-alpha-plain", repo="alpha/x", derived_unix=1_000),
            claim_status("claim-beta-ask", repo="beta/x", derived_unix=1_000),
            claim_status("claim-alpha-running", repo="alpha/x", derived_unix=1_000, running_jobs=[{"job": "j", "attempt": 1}]),
        ],
        [["claim-beta-ask", {"final_approval": "ship-1"}]],
    )
    specs = build_claim_nodes(view, 120)
    assert [spec.key for spec in specs] == ["open/repo/beta/x", "open/repo/alpha/x"]
    # 群內順序沿用 view.claims（需要處理、執行中、其他）。
    assert [child.key for child in specs[1].children] == ["claim-alpha-running", "claim-alpha-plain"]


def test_group_titles_are_bold_only_when_they_need_attention():
    specs = build_claim_nodes(_grouped_view(), 120)
    assert _node(specs, "open/repo/beta/tools").segments[1][1] == "bold"
    assert _node(specs, "open/repo/alpha/tools").segments[1][1] == ""  # 執行中但無需處理


#: 最深一層（repo → issue → claim）的 claim 列：guide 4 + 對齊補白 2 + glyph 2 + 「推導 35s前」10。
#: 低於這個寬度時推導時間不可能完整顯示，只保證不超寬；這之上一律完整保留。
FRESHNESS_FLOOR = 18
#: 最深一層的 guide（4）＋展開箭頭／補白（2）；更窄的面板連縮排都放不下，只保證截到面板寬。
GUIDE_FLOOR = 6


@pytest.mark.parametrize("width", list(range(GUIDE_FLOOR, 131)))
def test_every_row_fits_any_width_with_guides_and_arrow_and_claims_keep_freshness(width):
    for view in (_grouped_view(), _crowded_view()):
        claim_keys = {claim.claim for claim in view.claims}
        specs = build_claim_nodes(view, width)
        rows = list(_main_rows(specs))
        assert claim_keys <= {spec.key for _, _, spec, _ in rows}, width
        for row_width, text, spec, depth in rows:
            assert row_width <= width, (width, depth, text)
            if spec.key in claim_keys and width >= FRESHNESS_FLOOR:
                assert "推導 35s前" in text or "推導 1m前" in text, (width, depth, text)


def test_node_keys_are_unique_and_identical_across_builds_and_widths():
    def keys(specs):
        return [spec.key for spec in _flat(specs)]

    first = keys(build_claim_nodes(_grouped_view(), 88))
    assert first == keys(build_claim_nodes(_grouped_view(), 88))
    assert len(first) == len(set(first))
    assert keys(build_claim_nodes(_grouped_view(), 40)) == first == keys(build_claim_nodes(_grouped_view(), 200))


def _big_view(count: int):
    claims = []
    for index in range(count):
        repo = f"owner{index % 8}/repo{index % 5}"  # 同名 project 來自不同 owner
        claims.append(
            claim_status(
                f"claim-{index:05d}",
                repo=repo,
                issue=f"{repo}#{index % 50}",
                target_branch=f"feature/{index}-x",
                derived_unix=1_000,
                closure={"reject": {"reason": "r", "decided_by": "d"}} if index % 5 == 0 else None,
                running_jobs=[{"job": f"job-{index:05d}", "attempt": 1}] if index % 3 == 0 else [],
            )
        )
    return jobs_view_from(claims)


def test_rebuilding_thousands_of_grouped_claims_stays_linear():
    small, large = _big_view(1_000), _big_view(4_000)

    def best_of(view, runs=5):
        timings = []
        for _ in range(runs):
            started = time.perf_counter()
            build_claim_nodes(view, 120)
            timings.append(time.perf_counter() - started)
        return min(timings)

    t_small, t_large = best_of(small), best_of(large)
    assert t_large < 1.5, t_large
    # 線性時 4 倍資料約 4 倍時間；O(n²) 會約 16 倍。門檻寬鬆，只防退化。
    assert t_large < 10 * max(t_small, 1e-4), (t_small, t_large)
