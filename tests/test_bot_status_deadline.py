"""bot `/manager status` 的整體期限與 inspect 上限（審查 minor #7）。

listener 迴圈同步處理指令；thala 卡住時不得拖住 Telegram 輪詢：整體 3 秒內回覆，
最多補查 5 個 job，逾時回部分結果或降級訊息。
"""
from __future__ import annotations

import threading
import time

from paulshaclaw.bot.telegram import TelegramCommandRouter
from paulshaclaw.core.config import AppConfig, CoordinatorSettings
from paulshaclaw.core.daemon import PaulShiaBroDaemon
from paulshaclaw.thala.monitor import ThalaMonitorClient
from paulshaclaw.thala.poller import query_jobs_view
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, claim_status, job_inspect

DEADLINE = PaulShiaBroDaemon.STATUS_DEADLINE_SECONDS


def _router(server: FakeMonitorServer) -> TelegramCommandRouter:
    config = AppConfig("t", "t", (1,), CoordinatorSettings("build", None, {}), ())
    # client 單一請求逾時 5 秒（預設）；整體期限要由 daemon 的 3 秒收斂。
    return TelegramCommandRouter(PaulShiaBroDaemon(config, thala_client=ThalaMonitorClient(server.path)))


def _many_jobs_state(count: int = 10) -> FakeMonitorState:
    claims = [
        claim_status(f"claim-{index:02d}", running_jobs=[{"job": f"job-{index:02d}", "attempt": 1}])
        for index in range(count)
    ]
    state = FakeMonitorState(claims=claims)
    for index in range(count):
        state.jobs[(f"claim-{index:02d}", f"job-{index:02d}", 1)] = job_inspect(
            f"claim-{index:02d}", f"job-{index:02d}", 1, stage="build", persona="builder", harness="h", model="m"
        )
    return state


def test_inspects_are_capped_and_missing_details_are_reported():
    with FakeMonitorServer(_many_jobs_state()) as server:
        result = _router(server).handle_message(user_id=1, text="/manager status")
        inspects = len(server.queries("inspect"))
    assert inspects == PaulShiaBroDaemon.STATUS_MAX_INSPECTS == 5
    assert "5 個 job 沒有細節" in result["message"]
    assert "claim-09" in result["message"]


def test_hanging_inspect_returns_partial_result_within_deadline():
    with FakeMonitorServer(_many_jobs_state()) as server:
        release = threading.Event()
        server.overrides["inspect"] = lambda query: (release.wait(10), "eof")[1]
        started = time.monotonic()
        try:
            result = _router(server).handle_message(user_id=1, text="/manager status")
        finally:
            release.set()
        elapsed = time.monotonic() - started
    assert elapsed < DEADLINE + 0.8, elapsed
    message = result["message"]
    assert "claim-00" in message and "claim-09" in message  # status 已拿到：照樣列出
    assert "只顯示部分結果" in message
    assert result["result"]["state"] == "ok"


def test_hanging_status_returns_degraded_within_deadline():
    with FakeMonitorServer(_many_jobs_state()) as server:
        release = threading.Event()
        server.overrides["status"] = lambda query: (release.wait(10), "eof")[1]
        started = time.monotonic()
        try:
            result = _router(server).handle_message(user_id=1, text="/manager status")
        finally:
            release.set()
        elapsed = time.monotonic() - started
    assert elapsed < DEADLINE + 0.8, elapsed
    assert result["result"]["state"] == "unavailable"
    assert "degraded" in result["message"] and "逾時" in result["message"]


def test_query_without_deadline_keeps_previous_behaviour():
    with FakeMonitorServer(_many_jobs_state(3)) as server:
        view = query_jobs_view(ThalaMonitorClient(server.path, timeout=2), max_inspects=10)
    assert view.warnings == ()
    assert all(job.stage == "build" for claim in view.claims for job in claim.jobs)
