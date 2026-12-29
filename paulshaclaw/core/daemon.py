from __future__ import annotations

import argparse
import os
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Mapping

from paulshaclaw.core.config import AppConfig, load_config
from paulshaclaw.core.command_dispatcher import CommandDispatcher
from paulshaclaw.core.command_registry import CommandRegistry, CommandSpec, load_default_command_registry
from paulshaclaw.core import bro_queue
from paulshaclaw.core.tmate import TmateManager
from paulshaclaw.thala.monitor import ThalaMonitorClient
from paulshaclaw.thala.poller import query_jobs_view
from paulshaclaw.thala.view import format_status_text


# Foreground commands that mark a tmux pane as an idle shell `/agent start` may
# reuse. Anything else (claude, minicom, vim, …) means the pane is occupied.
_IDLE_SHELL_COMMANDS = frozenset(
    {"bash", "sh", "zsh", "fish", "dash", "ash", "ksh", "tcsh", "csh", "login"}
)


#: M6 WP-C8：舊的寫入入口一律停用，只回明確訊息，不建立請求、不觸發舊服務。
DISPATCH_DISABLED_MESSAGE = (
    "/dispatch <task_id> 已停用（Thala M6）：paulshaclaw 不再建立派工請求，"
    "也不觸發任何舊編排服務。送件與派工請由主 agent 直接操作 Thala；"
    "`/dispatch %<pane> <訊息>` 仍可把文字送到 tmux pane。"
)
MANAGER_TICK_DISABLED_MESSAGE = (
    "/manager tick 已停用（Thala M6）：paulshaclaw 只經唯讀 consumer 入口查詢 Thala，"
    "不送出 tick 或任何寫入請求。狀態請用 /manager status。"
)


#: bot `/manager status` 的整體期限（秒）；listener 迴圈同步處理指令，期限保護 Telegram 輪詢。
STATUS_DEADLINE_ENV = "PSC_THALA_STATUS_DEADLINE_SECONDS"
DEFAULT_STATUS_DEADLINE_SECONDS = 3.0
MAX_STATUS_DEADLINE_SECONDS = 30.0


def status_deadline_seconds(env: Mapping[str, str] | None = None) -> float:
    """讀 ``PSC_THALA_STATUS_DEADLINE_SECONDS``；沒設、不是正數或無法解析時用預設 3 秒，上限 30 秒。"""
    source = os.environ if env is None else env
    raw = (source.get(STATUS_DEADLINE_ENV) or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_STATUS_DEADLINE_SECONDS
    except ValueError:
        return DEFAULT_STATUS_DEADLINE_SECONDS
    if not value > 0:  # 也擋掉 nan
        return DEFAULT_STATUS_DEADLINE_SECONDS
    return min(value, MAX_STATUS_DEADLINE_SECONDS)


def disabled_entrypoint(entrypoint: str, text: str, **extra: object) -> dict[str, object]:
    """停用入口的統一回覆（Telegram 與 CLI 都直接顯示 text）。"""
    payload: dict[str, object] = {
        "ok": False,
        "kind": "disabled",
        "entrypoint": entrypoint,
        "text": text,
    }
    payload.update(extra)
    return payload


class PaulShiaBroDaemon:
    #: bot 狀態查詢在 listener 的輪詢迴圈裡同步執行：整體期限預設 3 秒（含連線與所有請求，
    #: 可用 PSC_THALA_STATUS_DEADLINE_SECONDS 調整），最多補查 5 個 job 的 inspect
    #: （stage／persona／agent_model），逾時回部分結果或降級訊息並註明實際期限。
    STATUS_DEADLINE_SECONDS = DEFAULT_STATUS_DEADLINE_SECONDS
    STATUS_MAX_INSPECTS = 5

    def __init__(
        self,
        config: AppConfig,
        command_registry: CommandRegistry | None = None,
        tmate_manager: TmateManager | None = None,
        thala_client: ThalaMonitorClient | None = None,
    ) -> None:
        self.config = config
        self.command_registry = command_registry or load_default_command_registry()
        tmate_timeout = self.command_registry.get("/tmate").func_call.timeout_seconds or 3600
        self.tmate_manager = tmate_manager or TmateManager(timeout_seconds=tmate_timeout)
        # WP-C7：狀態查詢只經 thala 的唯讀 consumer 入口（PSC_THALA_CONSUMER_SOCKET）。
        self.thala_client = thala_client or ThalaMonitorClient.from_env()
        self._cockpit_pane_id = next((pane.pane_id for pane in self.config.pane_assignments if pane.title == "cockpit"), None)
        self._agent_pane_id: str | None = None
        # `/agent attach %N` 固定的控制 agent pane；優先於自動偵測，只存記憶體，
        # listener 重啟後需重新 attach。
        self._attached_pane_id: str | None = None
        self.command_dispatcher = CommandDispatcher(
            registry=self.command_registry,
            python_handlers={
                "help": self._handle_help_command,
                "status": self._handle_status_command,
                "dispatch": self._handle_dispatch_command,
                "tmate": self._handle_tmate_command,
                "manager": self._handle_manager_command,
                "agent": self._handle_agent_command,
            },
        )

    def _list_panes_text(self) -> str:
        try:
            result = subprocess.run(
                ["tmux", "list-panes", "-a", "-F",
                 "#{session_name}:#{window_index} #{pane_id} #{pane_title}"],
                check=True, capture_output=True, text=True,
            )
            return result.stdout.strip() or "(no panes)"
        except (subprocess.CalledProcessError, FileNotFoundError):
            return "(tmux unavailable)"

    def _send_to_pane(self, pane_id: str, message: str) -> dict[str, object]:
        try:
            subprocess.run(
                ["tmux", "send-keys", "-t", pane_id, "-l", message],
                check=True, capture_output=True,
            )
            subprocess.run(
                ["tmux", "send-keys", "-t", pane_id, "Enter"],
                check=True, capture_output=True,
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"tmux send-keys failed: {exc.stderr.decode().strip()}") from exc
        except FileNotFoundError as exc:
            raise ValueError("tmux not found") from exc
        return {"ok": True, "pane_id": pane_id, "sent": message}

    def _pane_tail_text(self, pane_id: str, *, lines: int = 200) -> str:
        """讀 pane 最近畫面內容，僅供 `bro_queue.flush()` 驗證送達用。

        刻意不在這裡判斷 idle/busy（實測 claude/gemma4 這類 TUI 畫面尾行恆是
        自己的 footer，非 `$`/`>`，無法可靠分辨）——這裡只回傳原始文字，交給
        `bro_queue` 做「訊息文字有沒有出現」的機械式比對。獨立成 daemon 自己的
        方法（而非直接把 `bro_queue._default_capture` 傳出去）是為了跟
        `_pane_current_command` 等既有 tmux 包裝方法保持同一種可測試的形狀。
        """
        return bro_queue._default_capture(pane_id, lines=lines)

    def _send_to_pane_confirmed(self, pane_id: str, message: str) -> bool:
        """`bro_queue.flush()` 用的 send 介面。

        沿用 `_send_to_pane` 既有的硬失敗語意：tmux/pane 不存在時直接 raise
        ValueError，讓 route_to_agent 一如既往地把環境層級的錯誤往外炸；這與
        「pane 忙碌、驗不到送達」的軟失敗（回傳 False／逾時，交由 bro_queue
        留在佇列重試）是兩回事，刻意分開處理。
        """
        self._send_to_pane(pane_id, message)
        return True

    def _pane_current_command(self, pane_id: str) -> str | None:
        try:
            result = subprocess.run(
                ["tmux", "display-message", "-p", "-t", pane_id, "#{pane_current_command}"],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None
        return result.stdout.strip() or None

    def _assert_pane_is_idle_shell(self, pane_id: str) -> None:
        """Reject a target pane that is missing or busy with a non-shell program.

        Guards `/agent start` so it never types the launch command into a pane
        already running claude, minicom, an editor, …—where it would either be
        swallowed or clobber the running program.
        """
        command = self._pane_current_command(pane_id)
        if command is None:
            raise ValueError(f"pane {pane_id} 不存在或無法存取，請確認 agent_pane_id")
        if command.lstrip("-").lower() not in _IDLE_SHELL_COMMANDS:
            raise ValueError(
                f"pane {pane_id} 正在執行 {command}（非 idle shell），請先釋放或改用其他 pane"
            )

    def _attached_pane_problem(self, pane_id: str) -> str | None:
        """回傳 attach pane 不能收訊息的原因；pane 上仍有非 shell 程式時回傳 None。"""
        command = self._pane_current_command(pane_id)
        if command is None:
            return "不存在或無法存取"
        if command.lstrip("-").lower() in _IDLE_SHELL_COMMANDS:
            return f"目前沒有 agent 在跑（{command}）"
        return None

    def _attached_status_payload(self, pane_id: str) -> dict[str, object]:
        payload = self._agent_status_payload(pane_id=pane_id)
        if self._attached_pane_problem(pane_id) is not None:
            payload.update({"state": "stopped", "running": False})
        payload["attached"] = True
        return payload

    def _is_agent_command(self, command: str) -> bool:
        if not command:
            return False
        try:
            argv = shlex.split(command)
        except ValueError:
            argv = command.split()

        basenames = [Path(token).name for token in argv]
        if "claude-gemma4-proxy" in basenames:
            return False

        use_legacy_wrapper_detection = True
        try:
            configured_launch = self._agent_launch_argv()
        except ValueError:
            configured_launch = []
        else:
            use_legacy_wrapper_detection = (
                bool(configured_launch)
                and Path(configured_launch[0]).name == "claude-gemma4"
            )
        if configured_launch:
            if argv[: len(configured_launch)] == configured_launch:
                return True
            if argv[: len(configured_launch) + 1] == [*configured_launch, "-f"]:
                return True
        if use_legacy_wrapper_detection and "claude-gemma4" in basenames:
            return True
        return (
            use_legacy_wrapper_detection
            and basenames[:1] in (["claude"], ["claude.exe"])
            and ".claude-gemma4/settings.json" in command
        )

    def _command_for_pid(self, pid: int) -> str | None:
        try:
            result = subprocess.run(
                ["ps", "-p", str(pid), "-o", "args="],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None
        return result.stdout.strip() or None

    def _find_process_in_tree(self, root_pid: int) -> int | None:
        pending = [root_pid]
        visited: set[int] = set()

        while pending:
            parent_pid = pending.pop()
            if parent_pid in visited:
                continue
            visited.add(parent_pid)

            if self._is_agent_command(self._command_for_pid(parent_pid) or ""):
                return parent_pid

            try:
                result = subprocess.run(
                    ["pgrep", "-P", str(parent_pid), "-a"],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            except FileNotFoundError:
                return None
            except subprocess.CalledProcessError as exc:
                if exc.returncode == 1:
                    continue
                return None

            for line in result.stdout.splitlines():
                parts = line.strip().split(maxsplit=1)
                if not parts:
                    continue
                try:
                    child_pid = int(parts[0])
                except ValueError:
                    continue
                command = parts[1] if len(parts) > 1 else ""
                if self._is_agent_command(command):
                    return child_pid
                pending.append(child_pid)

        return None

    def _detect_agent_process(self) -> tuple[str, int] | None:
        try:
            result = subprocess.run(
                ["tmux", "list-panes", "-a", "-F", "#{pane_id} #{pane_pid}"],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None

        for line in result.stdout.splitlines():
            parts = line.strip().split(maxsplit=1)
            if len(parts) != 2:
                continue
            pane_id, pane_pid_text = parts
            try:
                pane_pid = int(pane_pid_text)
            except ValueError:
                continue

            agent_pid = self._find_process_in_tree(pane_pid)
            if agent_pid is not None:
                return pane_id, agent_pid

        return None

    def _agent_launch_argv(self) -> list[str]:
        """#125 解耦：daemon 自有 agent 命令來源，不再借 hippo（原 atomizer）config。

        優先序：PSC_AGENT_COMMAND env（shlex）> 預設 repo 內 wrapper 絕對路徑。
        安裝為套件後相對路徑會解析到 site-packages（#218 review F3 教訓），
        故一律絕對化；缺檔時明確報錯、不靜默 fallback（agent-command spec）。
        """
        import shlex

        from paulshaclaw.config import paths as _paths

        env_command = os.environ.get("PSC_AGENT_COMMAND", "").strip()
        if env_command:
            return shlex.split(env_command)
        wrapper = _paths.repo_root() / "scripts" / "claude-gemma4"
        if not wrapper.is_file():
            raise ValueError(
                "agent command unavailable: 預設 wrapper 不存在 "
                f"({wrapper})；請設 PSC_AGENT_COMMAND"
            )
        return [str(wrapper)]

    def _agent_status_payload(self, *, pane_id: str | None = None, pid: int | None = None) -> dict[str, object]:
        payload: dict[str, object] = {
            "ok": True,
            "kind": "agent",
            "state": "running" if pane_id is not None else "stopped",
            "running": pane_id is not None,
        }
        if pane_id is not None:
            payload["pane_id"] = pane_id
        if pid is not None:
            payload["pid"] = pid
        return payload

    def route_to_agent(self, *, user_id: int, text: str, pane_id: str | None = None) -> str:
        # pane_id 顯式指定時信任呼叫端、略過自動偵測（#34 多 pane 路由的落點）；
        # 未給時先看 `/agent attach` 固定的 pane，沒有 attach 才自動偵測。
        if pane_id is None and self._attached_pane_id is not None:
            problem = self._attached_pane_problem(self._attached_pane_id)
            if problem is not None:
                # agent 結束後 pane 會退回 shell，這時送字會被當 shell 指令執行。
                return (
                    f"已 attach 的 pane {self._attached_pane_id} {problem}，"
                    "請 /agent attach 其他 pane 或 /agent detach"
                )
            pane_id = self._attached_pane_id
        if pane_id is None:
            detected = self._detect_agent_process()
            if detected is None:
                self._agent_pane_id = None
                return "agent 未啟用，請使用 /agent start"
            pane_id, _pid = detected

        self._agent_pane_id = pane_id
        # gemma4 使用收發 hook，Codex 則明確指定 bro 與來源，避免回覆廣播。
        message = f"[bro:{user_id}] {text}"
        codex = self._pane_current_command(pane_id) == "codex"
        if codex:
            message = (
                f"[bro:{user_id}] $bro 請用 TMUX_PANE={pane_id} reply_bridge.py "
                f"--source-user-id {user_id} 回覆。\n{text}"
            )
        bro_queue.enqueue(pane_id, message, codex=codex)
        result = bro_queue.flush(
            pane_id,
            codex_only=codex,
            send=self._send_to_pane_confirmed,
            capture=self._pane_tail_text,
        )
        if result.remaining == 0:
            return "…"
        # #88：pane 忙碌或無回應時老實回報排隊中，不再讓使用者誤以為已送達；
        # agent 下一次 Stop（結束目前回合）與下一則訊息都會再嘗試消化佇列。
        waited = int(result.pending_seconds or 0)
        if codex:
            return f"已排入佇列，Codex {pane_id} 尚未確認提交。請檢查選單、草稿或 history，勿重送。"
        return f"已排入佇列，pane 忙碌或尚未確認送達（已等待 {waited} 秒），agent 有空時會自動送出"
    def status_snapshot(self) -> dict[str, object]:
        return {
            "ok": True,
            "daemon": self.config.daemon_name,
            "project": self.config.default_project,
            "pane_count": len(self.config.pane_assignments),
            "allowed_user_count": len(self.config.allowed_user_ids),
            "panes": self._list_panes_text(),
        }

    def dispatch(self, task_id: str) -> dict[str, object]:
        """WP-C8：派工入口已停用；不建立任何請求、不呼叫任何編排後端。"""
        return disabled_entrypoint("dispatch", DISPATCH_DISABLED_MESSAGE, task_id=task_id)

    def _handle_help_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        if len(args) > 1:
            raise ValueError("/help 最多接受一個 command")
        text = self.command_registry.render_help(args[0] if args else None)
        return {"ok": True, "kind": "help", "text": text}

    def _handle_status_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        if args:
            raise ValueError("/status 不接受參數")
        return self.status_snapshot()

    def _handle_dispatch_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        if not args:
            raise ValueError("/dispatch 需要 task_id")
        pane_idx = next((i for i, token in enumerate(args) if token.startswith("%")), None)
        if pane_idx is not None:
            pane_id = args[pane_idx]
            message = " ".join(args[pane_idx + 1:]).strip()
            if not message:
                raise ValueError(f"/dispatch {pane_id} 需要訊息內容")
            return self._send_to_pane(pane_id, message)
        return self.dispatch(" ".join(args))

    def _handle_tmate_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        if len(args) > 1:
            raise ValueError("/tmate 只接受 status/start/stop")

        action = args[0] if args else "status"
        if action == "status":
            return self.tmate_manager.status()
        if action == "start":
            return self.tmate_manager.start()
        if action == "stop":
            return self.tmate_manager.stop()
        raise ValueError("/tmate 只接受 status/start/stop")

    def _handle_manager_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        if len(args) > 1:
            raise ValueError("/manager 只接受 status/tick")

        action = args[0] if args else "status"
        if action == "status":
            view = query_jobs_view(
                self.thala_client,
                max_inspects=self.STATUS_MAX_INSPECTS,
                deadline_seconds=status_deadline_seconds(),
            )
            return {
                "ok": True,
                "kind": "manager",
                "action": "status",
                "source": "thala",
                "state": view.state,
                "text": format_status_text(view),
            }
        if action == "tick":
            # WP-C8：不送 tick、不等任何回覆。
            return disabled_entrypoint("manager_tick", MANAGER_TICK_DISABLED_MESSAGE)
        raise ValueError("/manager 只接受 status/tick")

    def _handle_agent_command(self, args: list[str], command: CommandSpec) -> dict[str, object]:
        action = args[0] if args else "status"
        extra = args[1:]
        if action in {"status", "stop", "detach"} and extra:
            raise ValueError(f"/agent {action} 不接受參數")
        if action in {"start", "startf"} and len(extra) > 1:
            raise ValueError("/agent start 只接受一個 pane id（例如 /agent start %7）")
        if action == "attach":
            if len(extra) > 1:
                raise ValueError("/agent attach 只接受一個 pane id（例如 /agent attach %7）")
            target_pane_id = extra[0] if extra else None
            if not target_pane_id:
                raise ValueError("請指定要 attach 的 pane id，例如 /agent attach %7")
            if not target_pane_id.startswith("%"):
                raise ValueError(f"pane id 需以 % 開頭（例如 %7），收到：{target_pane_id}")
            problem = self._attached_pane_problem(target_pane_id)
            if problem is not None:
                raise ValueError(f"pane {target_pane_id} {problem}，無法 attach")
            self._attached_pane_id = target_pane_id
            return self._attached_status_payload(target_pane_id)

        if action == "detach":
            pane_id = self._attached_pane_id
            self._attached_pane_id = None
            payload = self._agent_status_payload()
            if pane_id is None:
                payload["already_detached"] = True
            else:
                payload.update({"detached": True, "pane_id": pane_id})
            return payload

        if action == "status":
            if self._attached_pane_id is not None:
                return self._attached_status_payload(self._attached_pane_id)
            detected = self._detect_agent_process()
            if detected is None:
                self._agent_pane_id = None
                return self._agent_status_payload()
            pane_id, pid = detected
            self._agent_pane_id = pane_id
            return self._agent_status_payload(pane_id=pane_id, pid=pid)

        if action in {"start", "startf"}:
            detected = self._detect_agent_process()
            if detected is not None:
                pane_id, pid = detected
                self._agent_pane_id = pane_id
                payload = self._agent_status_payload(pane_id=pane_id, pid=pid)
                payload["already_running"] = True
                return payload

            target_pane_id = extra[0] if extra else None
            if not target_pane_id:
                raise ValueError("請指定要啟動 agent 的 pane id，例如 /agent start %7")
            if not target_pane_id.startswith("%"):
                raise ValueError(f"pane id 需以 % 開頭（例如 %7），收到：{target_pane_id}")

            # Run the agent in the caller-specified, already-existing pane instead
            # of splitting a fresh one. Verify it is an idle shell first so we
            # never clobber a running program (claude/minicom/…).
            self._assert_pane_is_idle_shell(target_pane_id)

            launch_argv = self._agent_launch_argv()
            if action == "startf":
                launch_argv.append("-f")

            self._send_to_pane(target_pane_id, shlex.join(launch_argv))
            self._agent_pane_id = target_pane_id
            payload = self._agent_status_payload(pane_id=target_pane_id)
            payload["started"] = True
            return payload

        if action == "stop":
            detected = self._detect_agent_process()
            if detected is None:
                self._agent_pane_id = None
                payload = self._agent_status_payload()
                payload["already_stopped"] = True
                return payload

            pane_id, pid = detected
            self._send_to_pane(pane_id, "exit")
            recheck_attempts = 2
            for attempt in range(recheck_attempts):
                if attempt:
                    time.sleep(0.1)
                rechecked = self._detect_agent_process()
                if rechecked is None:
                    self._agent_pane_id = None
                    payload = self._agent_status_payload()
                    payload.update({"stopped": True, "pane_id": pane_id, "pid": pid})
                    return payload

            rechecked_pane_id, rechecked_pid = rechecked
            self._agent_pane_id = rechecked_pane_id
            return self._agent_status_payload(pane_id=rechecked_pane_id, pid=rechecked_pid)

        raise ValueError("/agent 只接受 start/startf/attach/detach/stop/status")

    def handle_command(self, command: str) -> dict[str, object]:
        return self.command_dispatcher.execute(command)

    def cleanup_idle_resources(self) -> None:
        self.tmate_manager.cleanup_idle()
        pane = self._attached_pane_id
        if pane and bro_queue.queue_file(pane).is_file() and self._pane_current_command(pane) == "codex":
            bro_queue.flush(pane, codex_only=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PaulShiaBro Stage 1 daemon entry")
    parser.add_argument("--config", help="Stage 1 JSON 設定檔路徑")
    parser.add_argument("--command", required=True, help="要執行的最小指令")
    args = parser.parse_args(argv)

    try:
        daemon = PaulShiaBroDaemon(config=load_config(config_path=args.config))
        result = daemon.handle_command(args.command)
    except (ValueError, FileNotFoundError, KeyError) as error:
        print(f"錯誤: {error}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False))
    # 停用的寫入入口（WP-C8）：照樣印出訊息，但以非零結束碼讓腳本看得出沒有執行。
    return 1 if result.get("kind") == "disabled" else 0


if __name__ == "__main__":
    raise SystemExit(main())
