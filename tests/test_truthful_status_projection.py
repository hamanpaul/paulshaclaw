"""Operator projections must not turn absent authority into execution or success.

M6 起資料來源是 thala monitor（唯讀 consumer 入口）：缺欄位顯示 ``--``、不捏造
「執行中」或「已結案」；結案只以 ``closure`` 有無判斷（``closed`` 只是 view 提示）。
"""

import io
import json

import pytest

from paulshaclaw.bot.listener import TelegramApiClient, TelegramListener
from paulshaclaw.bot.telegram import TelegramCommandRouter
from paulshaclaw.core.config import AppConfig, CoordinatorSettings
from paulshaclaw.core.daemon import PaulShiaBroDaemon
from paulshaclaw.thala.monitor import ClaimStatus, StatusSnapshot, ThalaMonitorClient
from paulshaclaw.thala.view import (
    MARK_RUNNING,
    MISSING,
    build_jobs_view,
)
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, claim_status, runtime_view


def _snapshot(*claims: dict, runtime: dict | None = None) -> StatusSnapshot:
    return StatusSnapshot.parse(
        {"claims": list(claims), "runtime": runtime or runtime_view(), "degraded": False}
    )


@pytest.mark.parametrize("missing", [None, "", 0, [], {}])
def test_absent_identity_fields_render_as_missing_not_guessed(missing):
    raw = claim_status("claim-a", repo=missing, target_branch=missing, issue=missing, derived_unix=None)
    view = build_jobs_view(_snapshot(raw), (), now=2_000)
    (claim,) = view.claims
    assert (claim.repo, claim.target_branch, claim.issue, claim.project) == (MISSING,) * 4
    assert claim.freshness == f"推導 {MISSING}"


def test_no_running_jobs_never_marks_running_or_closed():
    view = build_jobs_view(_snapshot(claim_status("claim-a")), (), now=2_000)
    (claim,) = view.claims
    assert MARK_RUNNING not in claim.marks
    assert not claim.closed and claim.closure_label == ""


def test_closed_view_hint_without_closure_is_not_reported_as_closed():
    view = build_jobs_view(_snapshot(claim_status("claim-a", closed=True)), (), now=2_000)
    assert not view.claims[0].closed


@pytest.mark.parametrize(
    ("closure", "label"),
    [
        ({"done": {"ship_candidate": "s", "merge_operation": "o", "merge_commit": "c", "closing_operations": []}}, "已結案（done）"),
        ({"reject": {"reason": "r", "decided_by": "decision-1"}}, "已結案（reject）"),
        ({"reject": {"reason": "r", "decided_by": "cancel-1"}}, "已結案（cancel）"),
        ({"future_variant": {}}, "已結案（future_variant）"),
    ],
)
def test_closure_presence_is_the_only_closed_signal(closure, label):
    view = build_jobs_view(_snapshot(claim_status("claim-a", closure=closure)), (), now=2_000)
    assert view.claims[0].closed and view.claims[0].closure_label == label


def test_open_count_uses_thala_count_and_falls_back_explicitly():
    claims = (claim_status("claim-a"), claim_status("claim-b", closure={"reject": {"reason": "r", "decided_by": "d"}}))
    with_tick = build_jobs_view(_snapshot(*claims, runtime=runtime_view(open_claims=7)), (), now=2_000)
    assert (with_tick.open_count, with_tick.open_count_source) == (7, "thala")
    without_tick = build_jobs_view(_snapshot(*claims), (), now=2_000)
    assert (without_tick.open_count, without_tick.open_count_source) == (1, "status")


def test_unparseable_claim_entries_are_dropped_not_fabricated():
    snapshot = StatusSnapshot.parse({"claims": [{"no": "claim"}, "x", None], "runtime": {}, "degraded": False})
    assert snapshot.claims == ()
    assert ClaimStatus.parse({}) is None


def make_router(state: FakeMonitorState | None = None, server: FakeMonitorServer | None = None):
    config = AppConfig("test", "example", (1,), CoordinatorSettings("build", None, {}), ())
    client = ThalaMonitorClient(server.path if server else None, timeout=2)
    daemon = PaulShiaBroDaemon(config, thala_client=client)
    return TelegramCommandRouter(daemon)


def test_bot_exposes_thala_reason_strings_and_question_without_judging_them():
    state = FakeMonitorState(
        claims=[
            claim_status(
                "claim-a",
                rendered={"actions": ["", "等待訂閱 sub-x 的週額度重置"], "action_attempts": [None, None]},
                running_jobs=[{"job": "job-1", "attempt": 1}],
            )
        ],
        queue=[["claim-a", {"resolve_blocked": {"retry_exhausted": "build"}}]],
    )
    with FakeMonitorServer(state) as server:
        message = make_router(server=server).handle_message(user_id=1, text="/manager status")["message"]
        assert {query["query"] for query in server.queries()} <= {"status", "decision_queue", "inspect"}
    assert "claim-a" in message
    assert "等待訂閱 sub-x 的週額度重置" in message
    assert "待主 agent 回答" in message
    assert "需 cancel 或調整授權" in message
    assert "執行中 -- · -- · --" in message  # inspect 不到：stage／persona／agent_model 顯示 --


def test_bot_reports_degraded_when_thala_unavailable(tmp_path):
    config = AppConfig("test", "example", (1,), CoordinatorSettings("build", None, {}), ())
    daemon = PaulShiaBroDaemon(config, thala_client=ThalaMonitorClient(str(tmp_path / "absent.sock"), timeout=1))
    message = TelegramCommandRouter(daemon).handle_message(user_id=1, text="/manager status")["message"]
    assert "degraded" in message
    assert "thala 不可用" in message


@pytest.mark.parametrize("text", ["failure details\n" * 700, "蝦🦞 &lt;failed&gt; <literal>\n" * 400], ids=["ascii", "unicode-plain-text"])
def test_long_manager_reply_reaches_transport_as_lossless_plain_text(text):
    requests = []

    def opener(request, timeout):
        payload = json.loads(request.data)
        # Exercise the real API serializer; only the remote HTTP boundary is fake.
        requests.append(payload)
        return io.BytesIO(b'{"ok": true, "result": {"message_id": 1}}')

    listener = TelegramListener(client=TelegramApiClient("test", opener=opener), router=make_router())
    listener._safe_send(chat_id=1, text=text)
    assert len(requests) > 1
    assert "".join(request["text"] for request in requests) == text
    assert all(0 < len(request["text"].encode("utf-16-le")) // 2 <= 4096 for request in requests)
    assert all(request["chat_id"] == 1 and "parse_mode" not in request and "entities" not in request for request in requests)
