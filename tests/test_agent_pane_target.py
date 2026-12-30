"""#410：Telegram 訊息的目標 pane 必須是同一個、且仍有 agent 在跑。

全部測試都跑在獨立的 tmux server 上：`TMUX_TMPDIR` 指向暫存目錄、`HOME` 與狀態目錄也在
暫存目錄內，並移除 `TMUX` 變數，因此不會碰到使用者現有的 tmux server。agent 以複製的
`sleep`（名稱 `claude`）與 `head`（名稱 `stopper`）模擬；兩者都是非 shell 的前景行程，
走的是與正式環境相同的 tmux 與 ps 偵測路徑。
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from paulshaclaw.bot.listener import TelegramListener
from paulshaclaw.bot.reply import MessagePaneMap
from paulshaclaw.bot.telegram import TelegramCommandRouter
from paulshaclaw.core import agent_attach, bro_queue, bro_queue_alert
from paulshaclaw.core.config import load_config
from paulshaclaw.core.daemon import PaulShiaBroDaemon

USER_ID = 1001
# 最後一行避免 bash 以 sleep 取代自己，前景程式才會維持 agent 的名稱。
AGENT_SCRIPT = "sleep 600\nexit\n"


def _write_config(directory: Path) -> Path:
    config = {
        "daemon_name": "PaulShiaBro",
        "default_project": "pane-target-test",
        "allowed_user_ids": [USER_ID],
        "coordinator": {"phase": "build", "default_payload": {"source": "pane-target-test"}},
        "pane_assignments": [],
    }
    path = directory / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


class IsolatedTmuxTestCase(unittest.TestCase):
    """每個測試一個獨立 tmux server；環境變數與暫存目錄都在測試期間才生效。"""

    def setUp(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="psc-pane-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.root = root
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        self.work = root / "work"
        for name in ("repo-alpha", "repo-beta"):
            (self.work / name).mkdir(parents=True)
        # 名稱決定 pane_current_command；內容是真實的 sleep／head，能收字、能被 Ctrl-C 結束。
        self.claude_bin = self.bin_dir / "claude"
        self.stopper_bin = self.bin_dir / "stopper"
        self.make_agent(self.claude_bin)
        self.make_agent(self.stopper_bin)
        # bash 在目前目錄找不到腳本時會查 PATH，`claude 600` 因此執行這裡的 600。
        scripts = root / "agent-scripts"
        scripts.mkdir()
        (scripts / "600").write_text(AGENT_SCRIPT, encoding="utf-8")
        (scripts / "until-line").write_text("read -r _\n", encoding="utf-8")
        self.config_path = _write_config(root)

        env = {
            "TMUX_TMPDIR": str(root / "tmux"),
            "HOME": str(root / "home"),
            "SHELL": "/bin/sh",
            "PATH": f"{scripts}{os.pathsep}{os.environ['PATH']}",
            "PSC_AGENTS_ROOT": str(root / "agents"),
            "PSC_AGENT_COMMAND": str(self.claude_bin),
        }
        (root / "tmux").mkdir()
        (root / "home").mkdir()
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("TMUX", None)
        self.addCleanup(self._kill_server)

    def _kill_server(self) -> None:
        subprocess.run(["tmux", "kill-server"], capture_output=True, text=True, check=False)

    def _wait_for_server_exit(self, timeout: float = 5.0) -> None:
        """kill-server 非同步結束；等 socket 不再回應，才能安全地重新啟動同一個 server。"""
        deadline = time.monotonic() + timeout
        while subprocess.run(["tmux", "list-sessions"], capture_output=True, text=True).returncode == 0:
            if time.monotonic() > deadline:
                raise AssertionError("isolated tmux server 未能結束")
            time.sleep(0.05)

    @staticmethod
    def make_agent(path: Path) -> None:
        """改名的 bash 充當 agent，讓 pane 的前景程式名稱等於檔名。

        不能複製 sleep、head：新版 Ubuntu 的 coreutils 合成一個執行檔，依檔名決定功能，改名就無法執行。"""
        shutil.copy2(shutil.which("bash") or "/bin/bash", path)

    # ---- tmux helpers -------------------------------------------------------
    def tmux(self, *args: str) -> str:
        return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True).stdout.strip()

    def new_pane(self, session: str, cwd: Path, *, window: bool = False) -> str:
        """建立 pane 並回傳 pane ID；第一次建立 session 會同時啟動 server。"""
        if window:
            return self.tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", f"{session}:", "-c", str(cwd))
        return self.tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", session, "-c", str(cwd))

    def run_agent(self, pane: str, binary: Path, args: str = "600") -> None:
        self.tmux("send-keys", "-t", pane, f"{binary} {args}", "Enter")
        self.wait_for_command(pane, {binary.name})

    def start_agent_pane(self, session: str, cwd: Path, *, window: bool = False) -> str:
        pane = self.new_pane(session, cwd, window=window)
        self.run_agent(pane, self.claude_bin)
        return pane

    def wait_for_command(self, pane: str, names: set[str], timeout: float = 5.0) -> str:
        deadline = time.monotonic() + timeout
        while True:
            current = self.tmux("display-message", "-p", "-t", pane, "#{pane_current_command}")
            if current in names:
                return current
            if time.monotonic() > deadline:
                raise AssertionError(f"pane {pane} 等不到 {sorted(names)}，目前為 {current!r}")
            time.sleep(0.05)

    def interrupt(self, pane: str) -> None:
        """Ctrl-C 結束 agent，pane 退回 shell。"""
        self.tmux("send-keys", "-t", pane, "C-c")
        self.wait_for_command(pane, {"sh", "bash", "dash"})

    def capture(self, pane: str) -> str:
        return self.tmux("capture-pane", "-p", "-t", pane, "-S", "-200")

    def pane_pid(self, pane: str) -> int:
        return int(self.tmux("display-message", "-p", "-t", pane, "#{pane_pid}"))

    # ---- daemon helpers -----------------------------------------------------
    def make_daemon(self) -> PaulShiaBroDaemon:
        return PaulShiaBroDaemon(config=load_config(config_path=self.config_path))

    def route(self, daemon: PaulShiaBroDaemon, marker: str, **kwargs: object) -> str:
        return daemon.route_to_agent(user_id=USER_ID, text=marker, **kwargs)

    @staticmethod
    def route_text_for_payload(payload: dict[str, object]) -> str:
        """`/agent` 候選清單的文字（與 Telegram 呈現相同），供斷言指令提示。"""
        from paulshaclaw.bot.telegram import _format_message

        return _format_message(payload)


class AgentPaneTargetTests(IsolatedTmuxTestCase):
    # ---- 規則 1：沒有 attach 時 -------------------------------------------------
    def test_single_agent_is_used_automatically(self) -> None:
        pane = self.start_agent_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()

        result = self.route(daemon, "auto-single-7f3")

        self.assertEqual(result, "…")
        self.assertIn("auto-single-7f3", self.capture(pane))

    def test_multiple_agents_without_attach_list_candidates_and_send_nothing(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()

        result = self.route(daemon, "ambiguous-41c")

        self.assertIn(alpha, result)
        self.assertIn(beta, result)
        self.assertIn(f"/agent attach {alpha}", result)
        self.assertIn(f"/agent attach {beta}", result)
        self.assertIn("訊息未送出", result)
        self.assertNotIn("ambiguous-41c", self.capture(alpha))
        self.assertNotIn("ambiguous-41c", self.capture(beta))
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(alpha)), [])
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(beta)), [])

    # ---- 規則 2：attach 與重啟後沿用 ---------------------------------------------
    def test_attached_target_is_unchanged_across_swap_pane(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {alpha}")

        self.tmux("swap-pane", "-s", alpha, "-t", beta)
        result = self.route(daemon, "swap-3a9")

        self.assertEqual(result, "…")
        self.assertIn("swap-3a9", self.capture(alpha))
        self.assertNotIn("swap-3a9", self.capture(beta))

    def test_attached_target_is_restored_after_restart(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        self.make_daemon().handle_command(f"/agent attach {alpha}")

        restarted = self.make_daemon()  # 模擬 listener 重啟
        result = self.route(restarted, "restart-88e")

        self.assertEqual(result, "…")
        self.assertIn("restart-88e", self.capture(alpha))
        self.assertNotIn("restart-88e", self.capture(beta))

    def test_pane_killed_after_attach_never_falls_back_to_autodetect(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {alpha}")

        self.tmux("kill-pane", "-t", alpha)
        first = self.route(daemon, "gone-5b2")
        second = self.route(daemon, "gone-6c4")

        for result in (first, second):
            self.assertIn("不存在或無法存取", result)
            self.assertIn("不會自動改用其他 agent", result)
        self.assertNotIn("gone-5b2", self.capture(beta))
        self.assertNotIn("gone-6c4", self.capture(beta))
        saved = agent_attach.load_attachment()
        self.assertIsNotNone(saved.lost)

        # 只有使用者重新選擇（這裡是 detach）才會解除失效，之後才回到一般規則。
        daemon.handle_command("/agent detach")
        self.assertEqual(self.route(daemon, "after-detach-9d1"), "…")
        self.assertIn("after-detach-9d1", self.capture(beta))

    def test_agent_exit_back_to_shell_invalidates_attach(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {alpha}")

        self.interrupt(alpha)
        result = self.route(daemon, "shell-0ae")

        self.assertIn("目前沒有 agent 在跑", result)
        self.assertNotIn("shell-0ae", self.capture(alpha))
        self.assertNotIn("shell-0ae", self.capture(beta))

    def test_attach_pane_switched_to_non_agent_program_sends_nothing(self) -> None:
        """agent 結束後 pane 改跑非 shell、非 agent 的程式（如 vim、minicom）也不能送字。"""
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {alpha}")

        self.interrupt(alpha)
        self.run_agent(alpha, self.stopper_bin, args="")  # 非 shell 的前景程式，但不是 agent
        result = self.route(daemon, "editor-7e3")

        self.assertIn("目前沒有 agent 在跑", result)
        self.assertNotIn("editor-7e3", self.capture(alpha))
        self.assertNotIn("editor-7e3", self.capture(beta))
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(alpha)), [])

    def test_reused_pane_id_is_not_mistaken_for_the_attached_agent(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {alpha}")
        old_pid = self.pane_pid(alpha)

        self._kill_server()  # tmux server 重啟後 pane ID 會從頭編號，可能重用同一個 ID
        self._wait_for_server_exit()
        new_pane = self.start_agent_pane("main", self.work / "repo-alpha")
        self.assertEqual(new_pane, alpha)
        self.assertNotEqual(self.pane_pid(new_pane), old_pid)

        result = self.route(daemon, "reused-2f7")

        self.assertIn("pane ID 可能已被重用", result)
        self.assertNotIn("reused-2f7", self.capture(new_pane))

    # ---- 規則 3：/agent stop -------------------------------------------------------
    def test_stop_with_attach_only_stops_the_attached_agent(self) -> None:
        alpha = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(alpha, self.stopper_bin, "until-line")  # 收到一行 exit 後結束，模擬可停止的 agent
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": str(self.stopper_bin)}):
            daemon = self.make_daemon()
            daemon.handle_command(f"/agent attach {alpha}")

            result = daemon.handle_command("/agent stop")

        self.assertTrue(result["stopped"])
        self.assertEqual(result["pane_id"], alpha)
        self.assertEqual(self.wait_for_command(beta, {"claude"}), "claude")

    def test_stop_without_attach_and_multiple_agents_does_nothing(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()

        result = daemon.handle_command("/agent stop")

        self.assertTrue(result["stop_skipped"])
        self.assertIn("/agent attach", self.route_text_for_payload(result))
        self.assertEqual(self.tmux("display-message", "-p", "-t", alpha, "#{pane_current_command}"), "claude")
        self.assertEqual(self.tmux("display-message", "-p", "-t", beta, "#{pane_current_command}"), "claude")

    def test_stop_with_single_agent_stops_it(self) -> None:
        pane = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(pane, self.stopper_bin, "until-line")
        env = {"PSC_AGENT_COMMAND": str(self.stopper_bin)}
        with mock.patch.dict(os.environ, env):
            daemon = self.make_daemon()
            result = daemon.handle_command("/agent stop")

        self.assertTrue(result["stopped"])
        self.wait_for_command(pane, {"sh", "bash", "dash"})

    def test_stop_without_any_agent_reports_already_stopped(self) -> None:
        self.new_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()

        result = daemon.handle_command("/agent stop")

        self.assertTrue(result["already_stopped"])

    # ---- 規則 4：回覆（reply-to）路徑 ------------------------------------------------
    def _reply_update(self, marker: str, message_id: int) -> dict[str, object]:
        return {
            "update_id": 1,
            "message": {
                "message_id": 900,
                "chat": {"id": USER_ID, "type": "private"},
                "from": {"id": USER_ID},
                "text": marker,
                "reply_to_message": {"message_id": message_id},
            },
        }

    def _listener(self, daemon: PaulShiaBroDaemon, pane_map: MessagePaneMap) -> tuple[TelegramListener, mock.Mock]:
        client = mock.Mock()
        listener = TelegramListener(
            client=client,
            router=TelegramCommandRouter(daemon=daemon),
            message_pane_map=pane_map,
        )
        return listener, client

    def test_reply_to_pane_that_returned_to_shell_sends_nothing(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        pid = self.pane_pid(alpha)
        pane_map = MessagePaneMap(self.root / "map.json")
        pane_map.remember(message_id=42, pane_id=alpha, pane_pid=pid)
        self.interrupt(alpha)
        listener, client = self._listener(self.make_daemon(), pane_map)

        listener.process_update(self._reply_update("reply-shell-6d0", 42))

        self.assertNotIn("reply-shell-6d0", self.capture(alpha))
        sent = client.send_message.call_args.kwargs["text"]
        self.assertIn("目前沒有 agent 在跑", sent)
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(alpha)), [])

    def test_reply_to_reused_pane_sends_nothing(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        pane_map = MessagePaneMap(self.root / "map.json")
        pane_map.remember(message_id=43, pane_id=alpha, pane_pid=1)  # PID 對不上＝pane 已被重用
        listener, client = self._listener(self.make_daemon(), pane_map)

        listener.process_update(self._reply_update("reply-reuse-1a8", 43))

        self.assertNotIn("reply-reuse-1a8", self.capture(alpha))
        self.assertIn("pane ID 可能已被重用", client.send_message.call_args.kwargs["text"])

    def test_reply_whose_target_returns_to_shell_mid_send_is_not_left_queued(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        pid = self.pane_pid(alpha)
        daemon = self.make_daemon()
        real_flush = bro_queue.flush

        def exit_agent_then_flush(pane_id: str, **kwargs: object) -> bro_queue.FlushResult:
            # 通過送出前的第一次檢查之後，agent 才結束、pane 退回 shell。
            self.interrupt(alpha)
            return real_flush(pane_id, **kwargs)

        with mock.patch.object(bro_queue, "flush", side_effect=exit_agent_then_flush):
            result = self.route(daemon, "mid-send-4b9", pane_id=alpha, pane_pid=pid)

        self.assertIn("未排入佇列", result)
        self.assertNotIn("mid-send-4b9", self.capture(alpha))
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(alpha)), [])

    def test_auto_target_returning_to_shell_mid_send_is_not_left_queued(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()
        real_flush = bro_queue.flush

        def exit_agent_then_flush(pane_id: str, **kwargs: object) -> bro_queue.FlushResult:
            self.interrupt(alpha)
            return real_flush(pane_id, **kwargs)

        with mock.patch.object(bro_queue, "flush", side_effect=exit_agent_then_flush):
            result = self.route(daemon, "auto-mid-9e2")

        self.assertIn("未排入佇列", result)
        self.assertNotIn("auto-mid-9e2", self.capture(alpha))
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(alpha)), [])

    def test_cleanup_codex_queue_never_delivers_to_reused_pane(self) -> None:
        codex_bin = self.bin_dir / "codex"
        self.make_agent(codex_bin)
        pane = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(pane, codex_bin)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {pane}")
        attached = agent_attach.load_attachment()
        self.assertIsNotNone(attached)
        # 模擬 pane ID 被重用：attach 記錄的 PID 與現在不符。
        agent_attach.save_attachment(dataclasses.replace(attached, pane_pid=1))
        bro_queue.enqueue(pane, "codex-cleanup-3c1", codex=True, pane_pid=self.pane_pid(pane))
        daemon = self.make_daemon()
        daemon.tmate_manager = mock.Mock()  # tmate 與本測試無關，不在隔離環境啟動

        with mock.patch("paulshaclaw.core.codex_delivery.deliver", return_value=True) as deliver:
            daemon.cleanup_idle_resources()

        deliver.assert_not_called()
        self.assertNotIn("codex-cleanup-3c1", self.capture(pane))
        self.assertIsNotNone(agent_attach.load_attachment().lost)

    def test_cleanup_codex_queue_delivers_for_valid_attach(self) -> None:
        codex_bin = self.bin_dir / "codex"
        self.make_agent(codex_bin)
        pane = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(pane, codex_bin)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {pane}")
        bro_queue.enqueue(pane, "codex-valid-7a4", codex=True, pane_pid=self.pane_pid(pane))
        daemon.tmate_manager = mock.Mock()

        with mock.patch("paulshaclaw.core.codex_delivery.deliver", return_value=True) as deliver:
            daemon.cleanup_idle_resources()

        deliver.assert_called_once()
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(pane)), [])

    def test_reply_to_legacy_map_entry_without_pid_still_routes(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        self.start_agent_pane("main", self.work / "repo-beta", window=True)
        map_path = self.root / "legacy-map.json"
        # 舊格式：只有 pane_id 與 ts，沒有 pane_pid。
        map_path.write_text(json.dumps({"44": {"pane_id": alpha, "ts": time.time()}}), encoding="utf-8")
        listener, _client = self._listener(self.make_daemon(), MessagePaneMap(map_path))

        listener.process_update(self._reply_update("legacy-ok-3e5", 44))

        self.assertIn("legacy-ok-3e5", self.capture(alpha))

    def test_reply_map_entry_past_ttl_is_not_used(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        pane_map = MessagePaneMap(self.root / "map.json")
        pane_map.remember(message_id=45, pane_id=alpha, pane_pid=self.pane_pid(alpha))
        stale = time.time() - MessagePaneMap.TTL_SECONDS - 60
        payload = json.loads((self.root / "map.json").read_text(encoding="utf-8"))
        payload["45"]["ts"] = stale
        (self.root / "map.json").write_text(json.dumps(payload), encoding="utf-8")

        self.assertIsNone(pane_map.lookup_target(45))

    # ---- 規則 5：/status 與啟動 -------------------------------------------------------
    def test_status_lists_agents_with_attach_marker_and_no_full_paths(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        beta = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        daemon.handle_command(f"/agent attach {beta}")

        text = daemon.handle_command("/status")["panes"]

        self.assertIn(f"claude｜repo-alpha｜main:0.0（{alpha}）", text)
        self.assertIn(f"claude｜repo-beta｜main:1.0（{beta}）  ← attach", text)
        self.assertNotIn(str(self.work), text)
        self.assertNotIn(str(self.root), text)

    def test_start_without_state_file_and_with_corrupt_state_file(self) -> None:
        self.start_agent_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()
        self.assertIsNone(daemon._attached)  # noqa: SLF001 - 沒有 state 檔可正常啟動
        self.assertEqual(daemon.handle_command("/agent status")["state"], "running")

        agent_attach.attach_state_path().parent.mkdir(parents=True, exist_ok=True)
        agent_attach.attach_state_path().write_text("{not-json", encoding="utf-8")
        self.assertIsNone(self.make_daemon()._attached)  # noqa: SLF001 - 壞掉的 state 檔視為沒有 attach

    def test_pane_map_records_pid_and_reads_back_target(self) -> None:
        pane_map = MessagePaneMap(self.root / "map.json")
        pane_map.remember(message_id=7, pane_id="%7", pane_pid=4321)

        target = pane_map.lookup_target(7)

        self.assertEqual((target.pane_id, target.pane_pid), ("%7", 4321))
        self.assertEqual(pane_map.lookup_pane_id(7), "%7")

    def test_attach_state_file_has_no_token_or_full_path(self) -> None:
        alpha = self.start_agent_pane("main", self.work / "repo-alpha")
        self.make_daemon().handle_command(f"/agent attach {alpha}")

        raw = agent_attach.attach_state_path().read_text(encoding="utf-8")

        self.assertEqual(json.loads(raw)["pane_id"], alpha)
        self.assertNotIn(str(self.root), raw)
        self.assertNotIn("TOKEN", raw.upper())


class AgentCandidateTests(IsolatedTmuxTestCase):
    """#410 follow-up：候選清單、自動選取、/agent stop/status 與送字前檢查共用同一份 agent 清單。

    Claude 與 Codex 兩者都以 `make_agent` 模擬，名稱決定 `pane_current_command`，
    與正式環境相同走 cockpit 前景辨識；配置的啟動指令只會認得其中一個（或都不認得）。
    """

    def _codex_pane(self, session: str, cwd: Path, *, window: bool = False) -> str:
        codex_bin = self.bin_dir / "codex"
        if not codex_bin.exists():
            self.make_agent(codex_bin)
        pane = self.new_pane(session, cwd, window=window)
        self.run_agent(pane, codex_bin)
        return pane

    def _notifier(self, daemon: PaulShiaBroDaemon) -> tuple[bro_queue_alert.StaleQueueNotifier, mock.Mock]:
        sender = mock.Mock()
        bindings = mock.Mock()
        bindings.lookup_chat_id.return_value = 555
        notifier = bro_queue_alert.StaleQueueNotifier(
            sender=sender,
            bindings=bindings,
            allowed_user_ids=[USER_ID],
            purge=daemon.purge_stale_queues,
        )
        return notifier, sender

    def _no_pane_pid_is_sent(self, pane: str) -> None:
        self.assertNotIn("stale-", self.capture(pane))

    def test_codex_started_by_node_uses_codex_delivery_and_hides_unknown_pid(self) -> None:
        node = self.bin_dir / "node"
        self.make_agent(node)
        entry = self.bin_dir / "codex"
        entry.write_text(AGENT_SCRIPT, encoding="utf-8")
        pane = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(pane, node, str(entry))
        daemon = self.make_daemon()  # 啟動指令不符，只有 cockpit 認得出來

        with mock.patch("paulshaclaw.core.codex_delivery.deliver", return_value=True) as deliver:
            self.assertEqual(self.route(daemon, "hello"), "…")
        self.assertIn("hello", deliver.call_args.args[1]["message"])
        self.assertNotIn("hello", self.capture(pane))
        status = daemon.handle_command("/agent status")
        self.assertEqual(status["pane_id"], pane)
        self.assertNotIn("pid", status)  # 不以 pane 的 shell PID 冒充 agent 的 PID

    def test_queue_of_a_closed_pane_is_removed_and_reported_once(self) -> None:
        kept = self.start_agent_pane("main", self.work / "repo-alpha")
        gone = self.start_agent_pane("main", self.work / "repo-beta", window=True)
        for pane in (kept, gone):
            bro_queue.enqueue(pane, "stale-secret", pane_pid=self.pane_pid(pane))
        self.tmux("kill-pane", "-t", gone)
        daemon = self.make_daemon()
        notifier, sender = self._notifier(daemon)

        with mock.patch.object(daemon, "_live_pane_pids", return_value=None):
            notifier.check_and_notify()  # tmux 查詢失敗時無從判斷，全部保留
        self.assertEqual(sorted(bro_queue.queued_panes()), sorted([kept, gone]))
        sender.send_message.assert_not_called()

        notifier.check_and_notify()
        notifier.check_and_notify()
        self.assertEqual(bro_queue.queued_panes(), [kept])
        sender.send_message.assert_called_once()
        self.assertIn("1 則", sender.send_message.call_args.kwargs["text"])
        self.assertNotIn("stale-secret", sender.send_message.call_args.kwargs["text"])

    # ---- 規則 1 / 2：同一份清單，兩個以上且未 attach 時一律不選 ----------------------
    def test_claude_and_codex_coexist_only_claude_matches_launch_command_nothing_is_auto_selected(self) -> None:
        claude_pane = self.start_agent_pane("main", self.work / "repo-alpha")
        codex_pane = self._codex_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()  # PSC_AGENT_COMMAND 只認得 claude

        for phase in ("before-swap", "after-swap"):
            if phase == "after-swap":
                self.tmux("swap-pane", "-s", claude_pane, "-t", codex_pane)
            marker = f"ambiguous-{phase}"
            route = self.route(daemon, marker)
            stop = daemon.handle_command("/agent stop")
            status = daemon.handle_command("/agent status")

            self.assertIn(claude_pane, route, phase)
            self.assertIn(codex_pane, route, phase)
            self.assertIn("訊息未送出", route, phase)
            self.assertTrue(stop["stop_skipped"], phase)
            self.assertEqual(status["state"], "ambiguous", phase)
            listed = {c["pane_id"] for c in status["candidates"]}
            self.assertEqual(listed, {claude_pane, codex_pane}, phase)
            self.assertNotIn(marker, self.capture(claude_pane), phase)
            self.assertNotIn(marker, self.capture(codex_pane), phase)
            self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(claude_pane)), [], phase)
            self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(codex_pane)), [], phase)

        # 兩個都還在跑：stop 沒有動任何一個。
        self.assertEqual(self.tmux("display-message", "-p", "-t", claude_pane, "#{pane_current_command}"), "claude")
        self.assertEqual(self.tmux("display-message", "-p", "-t", codex_pane, "#{pane_current_command}"), "codex")

    def test_default_launch_command_lists_both_claude_and_codex(self) -> None:
        claude_pane = self.start_agent_pane("main", self.work / "repo-alpha")
        codex_pane = self._codex_pane("main", self.work / "repo-beta", window=True)
        with mock.patch.dict(os.environ):
            os.environ.pop("PSC_AGENT_COMMAND", None)  # 使用預設啟動指令（repo 內 wrapper）
            daemon = self.make_daemon()

            route = self.route(daemon, "default-launch-2c9")
            status_text = daemon.handle_command("/status")["panes"]

        self.assertIn(claude_pane, route)
        self.assertIn(codex_pane, route)
        self.assertNotIn("default-launch-2c9", self.capture(claude_pane))
        self.assertNotIn("default-launch-2c9", self.capture(codex_pane))
        self.assertIn(f"（{claude_pane}）", status_text)
        self.assertIn(f"（{codex_pane}）", status_text)

    def test_single_codex_agent_is_used_automatically(self) -> None:
        codex_pane = self._codex_pane("main", self.work / "repo-alpha")
        daemon = self.make_daemon()

        result = self.route(daemon, "single-codex-5b1")

        # Codex 走 codex_delivery（以提交紀錄驗收），不是 send-keys：回覆為「已排入佇列」。
        self.assertIn(codex_pane, result)
        self.assertIn("已排入佇列", result)
        entries = bro_queue._read_entries(bro_queue.queue_file(codex_pane))
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["codex"])
        self.assertEqual(entries[0]["pane_pid"], self.pane_pid(codex_pane))
        self.assertIn("single-codex-5b1", entries[0]["message"])

    # ---- 規則 3：/agent start 後該 pane 已 attach ---------------------------------
    def test_started_pane_is_attached_even_with_another_agent_and_survives_restart(self) -> None:
        target = self.new_pane("main", self.work / "repo-alpha")
        other = self._codex_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": f"{self.claude_bin} 600"}):
            started = daemon.handle_command(f"/agent start {target}")
            self.wait_for_command(target, {"claude"})

            route = self.route(daemon, "started-attach-7d2")
            restarted = self.make_daemon()  # 模擬 listener 重啟
            route_after_restart = self.route(restarted, "started-restart-0e4")

        self.assertTrue(started["started"])
        self.assertEqual(route, "…")
        self.assertIn("started-attach-7d2", self.capture(target))
        self.assertNotIn("started-attach-7d2", self.capture(other))
        self.assertEqual(route_after_restart, "…")
        self.assertIn("started-restart-0e4", self.capture(target))
        self.assertNotIn("started-restart-0e4", self.capture(other))
        self.assertEqual(agent_attach.load_attachment().pane_id, target)

    def test_started_pane_is_not_invalidated_while_agent_is_still_launching(self) -> None:
        """啟動指令送出後、agent 尚未被辨認（pane 仍是 idle shell）時，attach 不得失效。

        清理迴圈與一般訊息都不能把 attach 標成 lost；訊息暫不送出也不排隊，stop 不得把 exit 打進 shell。
        agent 出現後照常送往該 pane。
        """
        target = self.new_pane("main", self.work / "repo-alpha")
        other = self._codex_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": f"{self.claude_bin} 600"}):
            started = daemon.handle_command(f"/agent start {target}")
            self.wait_for_command(target, {"claude"})
            # 模擬啟動寬限內 agent 尚未就緒：退回 shell，但 attach 仍在寬限期限內。
            self.interrupt(target)
            self.assertTrue(started["started"])

            with mock.patch.object(daemon.tmate_manager, "cleanup_idle"):
                daemon.cleanup_idle_resources()
            self.assertIsNone(agent_attach.load_attachment().lost)
            self.assertIsNone(daemon._attached.lost)

            held = self.route(daemon, "launch-window-1c8")
            status = daemon.handle_command("/agent status")
            stop = daemon.handle_command("/agent stop")
            self.assertIsNone(daemon._attached.lost)
            self.assertIn("尚在啟動中", held)
            self.assertTrue(status.get("attach_starting"))
            self.assertTrue(stop.get("attach_starting"))
            self.assertNotIn("launch-window-1c8", self.capture(target))
            self.assertNotIn("launch-window-1c8", self.capture(other))
            self.assertEqual(self.tmux("display-message", "-p", "-t", target, "#{pane_id}"), target)

            self.run_agent(target, self.claude_bin)
            ready = self.route(daemon, "launch-ready-5a9")

        self.assertEqual(ready, "…")
        self.assertIn("launch-ready-5a9", self.capture(target))
        self.assertNotIn("launch-ready-5a9", self.capture(other))
        persisted = agent_attach.load_attachment()
        self.assertIsNone(persisted.lost)
        self.assertIsNone(persisted.launch_deadline)

    def test_started_pane_without_agent_after_launch_window_is_invalidated(self) -> None:
        target = self.new_pane("main", self.work / "repo-alpha")
        other = self._codex_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": f"{self.claude_bin} 600"}):
            daemon.handle_command(f"/agent start {target}")
            self.wait_for_command(target, {"claude"})
            self.interrupt(target)
            # 寬限期限已過且仍沒有 agent：應標記失效，不退回自動偵測。
            agent_attach.save_attachment(
                dataclasses.replace(agent_attach.load_attachment(), launch_deadline=time.time() - 1)
            )
            restarted = self.make_daemon()
            held = self.route(restarted, "launch-expired-3f1")

        self.assertIn("attach 已失效", held)
        self.assertIsNotNone(agent_attach.load_attachment().lost)
        self.assertNotIn("launch-expired-3f1", self.capture(target))
        self.assertNotIn("launch-expired-3f1", self.capture(other))

    def test_start_on_already_running_pane_attaches_it_even_with_another_agent(self) -> None:
        target = self.start_agent_pane("main", self.work / "repo-alpha")
        other = self._codex_pane("main", self.work / "repo-beta", window=True)
        daemon = self.make_daemon()
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": f"{self.claude_bin} 600"}):
            started = daemon.handle_command(f"/agent start {target}")

            route = self.route(daemon, "already-running-attach-3c8")
            restarted = self.make_daemon()  # 模擬 listener 重啟
            route_after_restart = self.route(restarted, "already-running-restart-9a1")

        self.assertTrue(started["already_running"])
        self.assertEqual(agent_attach.load_attachment().pane_id, target)
        self.assertEqual(route, "…")
        self.assertIn("already-running-attach-3c8", self.capture(target))
        self.assertNotIn("already-running-attach-3c8", self.capture(other))
        self.assertEqual(route_after_restart, "…")
        self.assertIn("already-running-restart-9a1", self.capture(target))
        self.assertNotIn("already-running-restart-9a1", self.capture(other))

    # ---- 規則 0：只有一個時自動使用 ----------------------------------------------
    def test_single_agent_is_auto_stopped_without_attach(self) -> None:
        pane = self.new_pane("main", self.work / "repo-alpha")
        self.run_agent(pane, self.stopper_bin, "until-line")
        with mock.patch.dict(os.environ, {"PSC_AGENT_COMMAND": str(self.stopper_bin)}):
            daemon = self.make_daemon()
            result = daemon.handle_command("/agent stop")

        self.assertTrue(result["stopped"])
        self.assertEqual(result["pane_id"], pane)

    # ---- 規則 4：佇列記 PID，送字前比對 -----------------------------------------
    def test_queued_codex_message_is_not_sent_after_pid_change_and_reattach_then_reported_once(self) -> None:
        codex_pane = self._codex_pane("main", self.work / "repo-beta")
        daemon = self.make_daemon()
        daemon.tmate_manager = mock.Mock()
        # Codex 未就緒時留下的訊息，記的是舊的 pane PID（pane ID 之後被重用，PID 已不同）。
        stale_pid = self.pane_pid(codex_pane) + 100000
        bro_queue.enqueue(codex_pane, "stale-codex-91a", codex=True, pane_pid=stale_pid)
        daemon.handle_command(f"/agent attach {codex_pane}")  # 使用者重新 attach，記的是新 PID

        with mock.patch("paulshaclaw.core.codex_delivery.deliver", return_value=True) as deliver:
            daemon.cleanup_idle_resources()
            notifier, sender = self._notifier(daemon)
            notifier.check_and_notify()
            notifier.check_and_notify()  # 第二輪不再告知

        deliver.assert_not_called()
        self._no_pane_pid_is_sent(codex_pane)
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(codex_pane)), [])
        sender.send_message.assert_called_once()
        text = sender.send_message.call_args.kwargs["text"]
        self.assertIn("已移除 1 則", text)
        self.assertNotIn("stale-codex-91a", text)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("TOKEN", text.upper())

    def test_queued_codex_message_is_delivered_when_pid_still_matches(self) -> None:
        codex_pane = self._codex_pane("main", self.work / "repo-beta")
        daemon = self.make_daemon()
        daemon.tmate_manager = mock.Mock()
        daemon.handle_command(f"/agent attach {codex_pane}")
        bro_queue.enqueue(codex_pane, "same-pid-3f8", codex=True, pane_pid=self.pane_pid(codex_pane))

        with mock.patch("paulshaclaw.core.codex_delivery.deliver", return_value=True) as deliver:
            daemon.cleanup_idle_resources()

        deliver.assert_called_once()
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(codex_pane)), [])

    def test_legacy_queue_entry_without_pid_is_not_sent_and_does_not_raise(self) -> None:
        pane = self.start_agent_pane("main", self.work / "repo-alpha")
        path = bro_queue.queue_file(pane)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 舊格式：沒有 pane_pid 欄位。
        path.write_text(json.dumps({"message": "legacy-noid-6b0", "queued_at": 1.0}) + "\n", encoding="utf-8")

        result = bro_queue.flush(pane, send=lambda *_: self.fail("legacy entry must not be sent"), capture=lambda _p: "")

        self.assertEqual(result.delivered, 0)
        self.assertEqual(result.remaining, 1)
        self.assertTrue(result.pane_mismatch)
        self.assertNotIn("legacy-noid-6b0", self.capture(pane))
        notifier, sender = self._notifier(self.make_daemon())
        notifier.check_and_notify()
        self.assertIn("已移除 1 則", sender.send_message.call_args.kwargs["text"])
        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(pane)), [])

    def test_stop_hook_leaves_mismatched_message_and_listener_removes_it_once(self) -> None:
        import importlib.util

        pane = self.start_agent_pane("main", self.work / "repo-alpha")
        bro_queue.enqueue(pane, "hook-stale-2d7", pane_pid=self.pane_pid(pane) + 100000)
        hook_path = Path(__file__).resolve().parents[1] / "scripts" / "gemma4-hooks" / "bro_out.py"
        spec = importlib.util.spec_from_file_location("bro_out_under_test", hook_path)
        assert spec is not None and spec.loader is not None
        bro_out = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bro_out)

        with mock.patch.dict(os.environ, {"TMUX_PANE": pane}):
            bro_out._flush_pane_queue()  # Stop hook：只停下，不移除、不送

        self._no_pane_pid_is_sent(pane)
        self.assertEqual(len(bro_queue._read_entries(bro_queue.queue_file(pane))), 1)

        notifier, sender = self._notifier(self.make_daemon())
        notifier.check_and_notify()
        notifier.check_and_notify()

        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(pane)), [])
        sender.send_message.assert_called_once()
        self.assertNotIn("hook-stale-2d7", sender.send_message.call_args.kwargs["text"])

    def test_queue_read_error_keeps_other_pane_counts_and_hides_path(self) -> None:
        panes = [
            self.new_pane("main", self.work / "repo-alpha"),
            self.new_pane("main", self.work / "repo-beta", window=True),
        ]
        for pane in panes:
            bro_queue.enqueue(pane, "stale", pane_pid=self.pane_pid(pane) + 100000)
        first, second = sorted(map(bro_queue.queue_file, panes))
        broken = second.with_suffix(".lock")
        broken.unlink()
        broken.mkdir()  # 模擬第二個 pane 的鎖檔無法開啟，不受測試帳號權限影響。
        notifier, sender = self._notifier(self.make_daemon())
        with self.assertLogs("paulshaclaw", level="ERROR") as logs:
            notifier.check_and_notify()
        self.assertIn("IsADirectoryError", logs.output[0])
        self.assertNotIn(str(broken), "".join(logs.output))
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        notice = bro_queue_alert.format_stale_notice(1)
        sender.send_message.assert_called_once_with(chat_id=555, text=notice)
        broken.rmdir()
        notifier.check_and_notify()
        self.assertFalse(second.exists())
        self.assertEqual(sender.send_message.call_args_list, [mock.call(chat_id=555, text=notice)] * 2)

    def test_queue_notice_failures_log_only_error_type(self) -> None:
        notifier, sender = self._notifier(self.make_daemon())
        error = OSError("/tmp/fixture-only/private-text")
        with mock.patch.object(bro_queue, "queued_panes", side_effect=error), self.assertLogs(
            bro_queue_alert.logger, level="ERROR"
        ) as purge:
            notifier.check_and_notify()
        pane = self.new_pane("main", self.work / "repo-alpha")
        bro_queue.enqueue(pane, "stale")
        sender.send_message.side_effect = error
        with self.assertLogs(bro_queue_alert.logger, level="ERROR") as send:
            notifier.check_and_notify()
        for line in purge.output + send.output:
            self.assertIn("OSError", line)
            self.assertNotIn(str(error), line)

    def test_listener_stale_queue_hook_runs_the_same_purge(self) -> None:
        pane = self.start_agent_pane("main", self.work / "repo-alpha")
        bro_queue.enqueue(pane, "listener-stale-0a9", pane_pid=self.pane_pid(pane) + 100000)
        daemon = self.make_daemon()
        notifier, sender = self._notifier(daemon)
        client = mock.Mock()
        client.get_updates.return_value = []
        backlog = bro_queue_alert.BroQueueAlerter(
            sender=sender, bindings=notifier.bindings, allowed_user_ids=[USER_ID],
            threshold_seconds=600, now=lambda: time.time() + 3600,
        )
        listener = TelegramListener(
            client=client,
            router=TelegramCommandRouter(daemon=daemon),
            queue_alert=backlog.check_and_alert,
            stale_queue=notifier.check_and_notify,
        )

        listener.run_once()  # 超過積壓門檻，但已移除的訊息不應再報積壓。

        self.assertEqual(bro_queue._read_entries(bro_queue.queue_file(pane)), [])
        sender.send_message.assert_called_once()


if __name__ == "__main__":
    unittest.main()
