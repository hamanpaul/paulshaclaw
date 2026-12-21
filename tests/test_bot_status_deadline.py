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


# -- 期限可設定（收尾 minor #3） ------------------------------------------------------

import pytest  # noqa: E402

from paulshaclaw.core.daemon import STATUS_DEADLINE_ENV, status_deadline_seconds  # noqa: E402


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 3.0), ("", 3.0), ("1.5", 1.5), ("10", 10.0), ("0", 3.0), ("-2", 3.0), ("abc", 3.0), ("nan", 3.0), ("999", 30.0)],
)
def test_status_deadline_is_configurable_with_safe_default(raw, expected):
    env = {} if raw is None else {STATUS_DEADLINE_ENV: raw}
    assert status_deadline_seconds(env) == expected


def test_degraded_message_shows_the_configured_deadline(monkeypatch):
    monkeypatch.setenv(STATUS_DEADLINE_ENV, "1.5")
    with FakeMonitorServer(_many_jobs_state()) as server:
        release = threading.Event()
        server.overrides["status"] = lambda query: (release.wait(10), "eof")[1]
        started = time.monotonic()
        try:
            result = _router(server).handle_message(user_id=1, text="/manager status")
        finally:
            release.set()
        elapsed = time.monotonic() - started
    assert elapsed < 1.5 + 0.8, elapsed
    assert "（整體期限 1.5 秒）" in result["message"]


def test_partial_result_message_shows_the_default_deadline():
    with FakeMonitorServer(_many_jobs_state()) as server:
        release = threading.Event()
        server.overrides["inspect"] = lambda query: (release.wait(10), "eof")[1]
        try:
            result = _router(server).handle_message(user_id=1, text="/manager status")
        finally:
            release.set()
    assert "補查 job 細節時逾時（整體期限 3 秒）" in result["message"]
