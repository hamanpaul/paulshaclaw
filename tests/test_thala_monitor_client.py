"""thala monitor 協定 3 consumer client（M6 WP-C6／C10）。"""
from __future__ import annotations

import time

import pytest

from paulshaclaw.thala import monitor
from paulshaclaw.thala.monitor import (
    CursorExpired,
    IncompatibleProtocol,
    JobRef,
    NotFound,
    ThalaMonitorClient,
    ThalaNotConfigured,
    ThalaUnavailable,
    ViewUnavailable,
    resolve_socket_path,
)
from thala_fake_monitor import (
    FakeMonitorServer,
    FakeMonitorState,
    claim_status,
    job_inspect,
    runtime_view,
)


def test_socket_path_resolution_prefers_explicit_env_then_container_root() -> None:
    assert resolve_socket_path({}) is None
    assert resolve_socket_path({"THALA_HOST_ROOT": "/srv/thala"}) == "/srv/thala/monitor-consumer/sock/monitor.sock"
    assert (
        resolve_socket_path({"THALA_HOST_ROOT": "/srv/thala", "PSC_THALA_CONSUMER_SOCKET": "/run/x/consumer/monitor.sock"})
        == "/run/x/consumer/monitor.sock"
    )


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
    }
    source = open(monitor.__file__, encoding="utf-8").read()
    sent = {
        token.split('"')[0]
        for token in source.split('{"query": "')[1:]
    }
    assert sent <= names
