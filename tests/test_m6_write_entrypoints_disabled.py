"""M6 X4／WP-C8／C10：三個寫入入口都回停用訊息，且不產生任何請求、不觸發任何舊服務。

1. ``core/daemon.py`` 的 ``dispatch``（``/dispatch <task_id>``）
2. ``core/daemon.py`` 的 ``/manager tick``
3. ``cockpit/app.py`` 的 manager tick 動作（``t``）

「沒有請求」的證據：thala consumer socket 指向假 server 時，觸發入口前後 server 收到的
請求數不變；沒有起任何 subprocess 或執行緒；舊編排的 control 目錄（requests）沒有寫入任何檔。
"""
from __future__ import annotations

import json
import threading
import unittest
from pathlib import Path
from unittest import mock

import pytest

from paulshaclaw.bot.telegram import TelegramCommandRouter
from paulshaclaw.core import daemon as daemon_module
from paulshaclaw.core.config import AppConfig, CoordinatorSettings
from paulshaclaw.core.daemon import (
    DISPATCH_DISABLED_MESSAGE,
    MANAGER_TICK_DISABLED_MESSAGE,
    PaulShiaBroDaemon,
)
from paulshaclaw.thala.monitor import ThalaMonitorClient
from paulshaclaw.thala.consumer import MemoryCursorStore
from paulshaclaw.thala.poller import ThalaJobsPoller
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, claim_status

try:
    from textual.app import App as _TextualApp

    HAS_TEXTUAL = hasattr(_TextualApp, "run_test")
except Exception:  # pragma: no cover
    HAS_TEXTUAL = False


@pytest.fixture()
def isolated_roots(tmp_path, monkeypatch):
    agents = tmp_path / "agents"
    monkeypatch.setenv("PSC_AGENTS_ROOT", str(agents))
    monkeypatch.setenv("PSC_CONTROL_ROOT", str(agents / "control"))
    return agents


def _files_under(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()] if root.exists() else []


def _daemon(server: FakeMonitorServer) -> PaulShiaBroDaemon:
    config = AppConfig("m6", "m6", (1,), CoordinatorSettings("build", "control", {"source": "m6"}), ())
    return PaulShiaBroDaemon(config, thala_client=ThalaMonitorClient(server.path, timeout=2))


@pytest.mark.parametrize(
    ("command", "entrypoint", "message"),
    [
        ("/dispatch task-m6", "dispatch", DISPATCH_DISABLED_MESSAGE),
        ("/dispatch task-m6 with words", "dispatch", DISPATCH_DISABLED_MESSAGE),
        ("/manager tick", "manager_tick", MANAGER_TICK_DISABLED_MESSAGE),
    ],
)
def test_core_write_entrypoints_reply_disabled_and_send_nothing(isolated_roots, command, entrypoint, message):
    with FakeMonitorServer(FakeMonitorState(claims=[claim_status("claim-a")])) as server:
        daemon = _daemon(server)
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen, mock.patch.object(
            threading.Thread, "start"
        ) as thread_start:
            result = daemon.handle_command(command)
            routed = TelegramCommandRouter(daemon).handle_message(user_id=1, text=command)
        assert server.requests == [] and server.connections == 0
    assert result == {"ok": False, "kind": "disabled", "entrypoint": entrypoint, "text": message, **(
        {"task_id": command.split(" ", 1)[1]} if entrypoint == "dispatch" else {}
    )}
    assert routed["message"] == message
    run.assert_not_called()
    popen.assert_not_called()
    thread_start.assert_not_called()
    assert _files_under(isolated_roots) == []


def test_dispatch_method_has_no_backend_to_call():
    """daemon 不再持有任何派工後端；``dispatch()`` 直接回停用。"""
    assert not hasattr(daemon_module, "LocalCoordinator")
    assert not hasattr(daemon_module, "CoordinatorClient")
    config = AppConfig("m6", "m6", (1,), CoordinatorSettings("build", "control", {}), ())
    daemon = PaulShiaBroDaemon(config, thala_client=ThalaMonitorClient(None))
    assert not hasattr(daemon, "coordinator")
    assert daemon.dispatch("task-x")["kind"] == "disabled"


def test_pane_forward_is_not_a_write_entrypoint_and_still_works(isolated_roots):
    """``/dispatch %<pane> <訊息>`` 只是 tmux 轉送，不經任何編排後端。"""
    config = AppConfig("m6", "m6", (1,), CoordinatorSettings("build", None, {}), ())
    daemon = PaulShiaBroDaemon(config, thala_client=ThalaMonitorClient(None))
    with mock.patch.object(daemon, "_send_to_pane", return_value={"ok": True, "pane_id": "%3", "sent": "hi"}) as send:
        result = daemon.handle_command("/dispatch %3 hi")
    send.assert_called_once_with("%3", "hi")
    assert result["sent"] == "hi"


def test_daemon_cli_reports_disabled_with_nonzero_exit(tmp_path, isolated_roots, capsys):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "daemon_name": "m6",
                "default_project": "m6",
                "allowed_user_ids": [1],
                "coordinator": {"phase": "build", "backend": "control", "default_payload": {}},
                "pane_assignments": [],
            }
        ),
        encoding="utf-8",
    )
    for command in ("/dispatch task-x", "/manager tick"):
        assert daemon_module.main(["--config", str(config), "--command", command]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["kind"] == "disabled"
    assert _files_under(isolated_roots) == []


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class CockpitManagerTickDisabledTests(unittest.IsolatedAsyncioTestCase):
    async def test_t_key_notifies_disabled_and_sends_no_request(self):
        from paulshaclaw.cockpit.actions import LayoutActionService
        from paulshaclaw.cockpit.app import MANAGER_TICK_DISABLED_NOTICE, CockpitApp
        from paulshaclaw.cockpit.models import PaneRecord

        pane = PaneRecord("%0", "main", "0", "cockpit", "python", 0, 0, 120, 40, True)
        with FakeMonitorServer(FakeMonitorState(claims=[claim_status("claim-a")])) as server:
            poller = ThalaJobsPoller(
                ThalaMonitorClient(server.path, timeout=2), store=MemoryCursorStore(), interval=3600
            )
            poller.poll_once()  # 先有一輪唯讀查詢，作為基準
            baseline = len(server.requests)
            app = CockpitApp.from_snapshot(
                panes=(pane,),
                cockpit_pane_id="%0",
                cockpit_session_name="main",
                jobs_by_pane={},
                actions=LayoutActionService(),
                jobs_poller=poller,
            )
            notices: list[str] = []
            app.notify = lambda message, **kwargs: notices.append(message)  # type: ignore[method-assign]
            # 背景 poller 的啟動不屬於本入口；這裡只量 `t` 本身。
            poller.start = lambda on_update=None: None  # type: ignore[method-assign]
            with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.press("t")
                    await pilot.pause()
            self.assertEqual(len(server.requests), baseline)
        self.assertEqual(notices, [MANAGER_TICK_DISABLED_NOTICE])
        run.assert_not_called()
        popen.assert_not_called()
