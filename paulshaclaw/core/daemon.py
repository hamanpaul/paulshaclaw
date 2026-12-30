from __future__ import annotations

import argparse
import logging
import os
import json
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Iterator, Mapping

from paulshaclaw.cockpit.tmux import agent_name_for, foreground_agents_by_tty
from paulshaclaw.core.agent_attach import (
    AttachedAgent,
    clear_attachment,
    load_attachment,
    new_attachment,
    pane_pid_of,
    save_attachment,
)
from paulshaclaw.core.config import AppConfig, load_config
from paulshaclaw.core.command_dispatcher import CommandDispatcher
from paulshaclaw.core.command_registry import CommandRegistry, CommandSpec, load_default_command_registry
from paulshaclaw.core import bro_queue
from paulshaclaw.core.bro_queue_alert import format_stale_notice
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


@dataclass(frozen=True)
class AgentCandidate:
    """一個正在跑 agent 的 pane（自動偵測或 `/agent status` 清單用）。"""

    pane_id: str
    pane_pid: int
    agent: str  # 顯示名稱，沿用 cockpit 前景 agent 辨識；認不出時為 "agent"
    location: str  # session:window.pane，例如 main:1.0
    dir_name: str  # 工作目錄的最後一段（不含完整路徑）


def _candidate_dict(candidate: AgentCandidate) -> dict[str, object]:
    return {
        "pane_id": candidate.pane_id,
        "agent": candidate.agent,
        "location": candidate.location,
        "dir_name": candidate.dir_name,
    }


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
    #: `/agent start` 送出啟動指令後的寬限秒數：期間 pane 仍是 idle shell 或 agent 尚未被辨認，
    #: attach 只標示「啟動中」、不送字、不標記 lost；期限後仍沒有 agent 才失效。
    ATTACH_START_GRACE_SECONDS = 60.0
    #: `/agent stop` 送出 exit 後最多等多久確認已結束；agent 收尾常需要一兩秒。
    STOP_CONFIRM_SECONDS = 3.0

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
        # `/agent attach %N` 固定的控制 agent pane。持久化在 agent-attach.json（記 pane ID
        # 與 pane PID），重啟後沿用；對不上或 agent 已結束就失效並清除，不退回自動偵測。
        self._attached: AttachedAgent | None = load_attachment()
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

    def _send_to_pane_confirmed(self, pane_id: str, message: str, *, pane_pid: int | None = None) -> bool:
        """`bro_queue.flush()` 用的 send 介面。

        送出前再確認一次目標仍是同一個 pane 且有 agent 在跑：不符就回傳 False、不送字，
        訊息留在該 pane 的佇列（不會進到已退回 shell 的 pane）。tmux 硬失敗沿用
        `_send_to_pane` 既有語意（raise ValueError）；「pane 忙碌、驗不到送達」的軟失敗
        （回傳 False／逾時）則交由 bro_queue 留在佇列重試，兩者刻意分開處理。
        """
        if self._verify_pane(pane_id, pane_pid) is not None:
            return False
        self._send_to_pane(pane_id, message)
        return True

    def _pane_pid(self, pane_id: str) -> int | None:
        return pane_pid_of(pane_id)

    def _agent_for_pane(
        self,
        pane_id: str,
        pane_pid: int,
        command: str,
        tty: str,
        agent_by_tty: Mapping[str, str],
    ) -> str | None:
        """唯一的 agent 判斷：自動選取、候選清單、/agent stop／status、attach 與送字前檢查都走這裡。

        回傳顯示名稱；不是 agent pane 回傳 None。規則：
        - cockpit 自己的 pane 永不算 agent；
        - idle shell 不算（否則 shell 背景行程的 agent 會讓字打進 shell）；
        - cockpit 前景 agent 辨識認得出來，或 pane 行程樹內有設定的啟動指令。
        """
        if pane_id == self._cockpit_pane_id:
            return None
        if command.lstrip("-").lower() in _IDLE_SHELL_COMMANDS:
            return None
        name = agent_name_for(command, tty, agent_by_tty)
        if name is not None:
            return name
        return "agent" if self._find_process_in_tree(pane_pid) is not None else None

    def _verify_pane(self, pane_id: str, pane_pid: int | None = None) -> str | None:
        """送字前的目標檢查。回傳 None 表示目標仍是同一個 pane 且有 agent 在執行；
        否則回傳不能送的原因（不含路徑、不含 token）。

        `pane_pid` 有給時必須與目前 pane 的根行程 PID 相同，用來擋掉 pane ID 被重用的情況。
        判斷本身與候選清單共用 `_agent_for_pane`。
        """
        command = self._pane_current_command(pane_id)
        if command is None:
            return "不存在或無法存取"
        current_pid = self._pane_pid(pane_id)
        if pane_pid is not None and current_pid != pane_pid:
            return "已不是原本的 pane（pane ID 可能已被重用）"
        if current_pid is None:
            return f"目前沒有 agent 在跑（{command}）"
        tty = self._pane_tty(pane_id) or ""
        if self._agent_for_pane(pane_id, current_pid, command, tty, foreground_agents_by_tty()) is None:
            return f"目前沒有 agent 在跑（{command}）"
        return None

    def _is_codex_pane(self, pane_id: str) -> bool:
        """投遞方式與候選清單用同一套辨識。由 node 等啟動器執行的 Codex 也要走 codex_delivery。"""
        command = self._pane_current_command(pane_id) or ""
        return agent_name_for(command, self._pane_tty(pane_id) or "", foreground_agents_by_tty()) == "codex"

    def _pane_tty(self, pane_id: str) -> str | None:
        try:
            result = subprocess.run(
                ["tmux", "display-message", "-p", "-t", pane_id, "#{pane_tty}"],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None
        return result.stdout.strip() or None

    def _drop_attachment(self) -> None:
        self._attached = None
        clear_attachment()

    def _check_attachment(self) -> str | None:
        """attach 還有效回傳 None；失效（pane 消失、被重用、agent 已結束）回傳原因。

        失效後標記為 lost 並保存，不清除、也不退回自動偵測；使用者重新 attach 或 detach 才會清除。
        """
        attached = self._attached
        if attached is None:
            return None
        if attached.lost is not None:
            return attached.lost
        problem = self._verify_pane(attached.pane_id, attached.pane_pid)
        if problem is None:
            if attached.launch_deadline is not None:
                # agent 已出現：結束啟動寬限。
                self._attached = replace(attached, launch_deadline=None)
                try:
                    save_attachment(self._attached)
                except OSError:
                    pass
            return None
        if self._attach_starting():
            # 啟動中且仍是同一個 pane：只回報暫時不可送，不標記 lost。
            return problem
        self._attached = replace(attached, lost=problem)
        try:
            save_attachment(self._attached)
        except OSError:
            pass  # 記憶體中已標記失效；寫檔失敗只代表重啟後需重選
        return problem

    def _attach_starting(self) -> bool:
        """attach 仍在 `/agent start` 的啟動寬限內、尚未被判定失效（pane 仍是同一個）。

        只看 attach 狀態；是否真的可送由 `_check_attachment` 的回傳值決定。
        """
        attached = self._attached
        if attached is None or attached.lost is not None or attached.launch_deadline is None:
            return False
        if time.time() >= attached.launch_deadline:
            return False
        return self._pane_pid(attached.pane_id) == attached.pane_pid

    @property
    def _attached_pane_id(self) -> str | None:
        return self._attached.pane_id if self._attached is not None else None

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

    def _attached_status_payload(self) -> dict[str, object]:
        attached = self._attached
        if attached is None:
            return self._agent_status_payload()
        problem = self._check_attachment()
        if problem is not None and self._attach_starting():
            payload = self._agent_status_payload(pane_id=attached.pane_id)
            payload.update({"attached": True, "attach_starting": True, "attach_problem": problem})
            return payload
        if problem is not None:
            # attach 失效：已清除，不退回自動偵測；請使用者重選。
            payload = self._agent_status_payload()
            payload.update(
                {
                    "pane_id": attached.pane_id,
                    "attach_invalid": True,
                    "attach_problem": problem,
                    "already_stopped": True,
                }
            )
            return payload
        payload = self._agent_status_payload(pane_id=attached.pane_id)
        payload["attached"] = True
        return payload

    def _describe_agent_panes(self, found: list[tuple[str, int, int]]) -> list[AgentCandidate]:
        """為偵測到的 agent pane 補上名稱、位置與目錄名稱（只用 tmux 與 cockpit 既有辨識）。"""
        details: dict[str, tuple[str, str, str, str]] = {}
        try:
            result = subprocess.run(
                [
                    "tmux", "list-panes", "-a", "-F",
                    "#{pane_id}\t#{session_name}:#{window_index}.#{pane_index}\t"
                    "#{pane_current_command}\t#{pane_tty}\t#{pane_current_path}",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            for line in result.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) == 5:
                    details[parts[0]] = (parts[1], parts[2], parts[3], parts[4])
        except (subprocess.CalledProcessError, FileNotFoundError):
            details = {}
        by_tty = foreground_agents_by_tty() if found else {}
        candidates: list[AgentCandidate] = []
        for pane_id, pane_pid, _agent_pid in found:
            location, command, tty, path = details.get(pane_id, ("", "", "", ""))
            candidates.append(
                AgentCandidate(
                    pane_id=pane_id,
                    pane_pid=pane_pid,
                    agent=agent_name_for(command, tty, by_tty) or "agent",
                    location=location or "?",
                    dir_name=(Path(path).name or "/") if path else "?",
                )
            )
        return candidates

    def _ambiguous_text(self, candidates: list[AgentCandidate], outcome: str) -> str:
        lines = [f"偵測到 {len(candidates)} 個 agent，尚未指定目標，{outcome}。請先 attach 其中一個："]
        for candidate in candidates:
            lines.append(f"- {candidate.pane_id} {candidate.agent}｜{candidate.dir_name}｜{candidate.location}")
            lines.append(f"  /agent attach {candidate.pane_id}")
        return "\n".join(lines)

    def _ambiguous_payload(self, candidates: list[AgentCandidate], **extra: object) -> dict[str, object]:
        payload: dict[str, object] = {
            "ok": True,
            "kind": "agent",
            "state": "ambiguous",
            "running": True,
            "candidates": [_candidate_dict(candidate) for candidate in candidates],
        }
        payload.update(extra)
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
                ["ps", "-ww", "-p", str(pid), "-o", "args="],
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

    def _iter_agent_panes(self) -> Iterator[tuple[str, int, int | None]]:
        """逐一 yield (pane_id, pane_pid, agent_pid)，與 `_agent_for_pane` 同一份判斷。

        agent_pid 是符合啟動指令的行程。只由 cockpit 辨識出來的 agent 沒有這個 PID，回傳 None，
        不以 pane 的根行程代替。"""
        try:
            result = subprocess.run(
                [
                    "tmux", "list-panes", "-a", "-F",
                    "#{pane_id}\t#{pane_pid}\t#{pane_current_command}\t#{pane_tty}",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return

        agent_by_tty = foreground_agents_by_tty()
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) != 4:
                continue
            pane_id, pane_pid_text, command, tty = parts
            try:
                pane_pid = int(pane_pid_text)
            except ValueError:
                continue

            if self._agent_for_pane(pane_id, pane_pid, command, tty, agent_by_tty) is not None:
                yield pane_id, pane_pid, self._find_process_in_tree(pane_pid)

    def _detect_agent_panes(self) -> list[tuple[str, int, int | None]]:
        """所有 agent pane 的清單：(pane_id, pane_pid, agent_pid)。自動選取、/status、/agent 都用它。"""
        return list(self._iter_agent_panes())

    def _detect_agent_process(self, pane_id: str | None = None) -> tuple[str, int | None] | None:
        """`/agent start` 的「已在跑」檢查，同樣以候選清單為準。

        有指定 pane：只看該 pane 是不是候選。沒指定：只有清單恰好一個時才回傳它；
        多個時不替使用者選。
        """
        candidates = self._detect_agent_panes()
        if pane_id is not None:
            for candidate_pane, _pane_pid, agent_pid in candidates:
                if candidate_pane == pane_id:
                    return candidate_pane, agent_pid
            return None
        if len(candidates) == 1:
            candidate_pane, _pane_pid, agent_pid = candidates[0]
            return candidate_pane, agent_pid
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

    def route_to_agent(
        self,
        *,
        user_id: int,
        text: str,
        pane_id: str | None = None,
        pane_pid: int | None = None,
    ) -> str:
        """決定目標 pane 後送出一般訊息。三種來源都必須通過 `_verify_pane`，否則不送、不排隊。

        - pane_id 顯式指定（reply-to 對應表）：只送到該 pane，且必須仍是同一個 pane（pane_pid）
          且有 agent 在跑；失效就回報，不退回自動偵測。
        - 有 attach：只送到 attach 的 pane；失效就清除 attach 並請使用者重選，不自動偵測。
        - 無 attach：偵測到唯一 agent 才自動使用；多個時回覆候選清單與 attach 指令，不選、不送。
        """
        if pane_id is not None:
            problem = self._verify_pane(pane_id, pane_pid)
            if problem is not None:
                return f"回覆對應的 pane {pane_id} {problem}，訊息未送出，也未排入佇列"
            target, target_pid = pane_id, pane_pid
        elif self._attached is not None:
            attached = self._attached
            problem = self._check_attachment()
            if problem is not None and self._attach_starting():
                return (
                    f"已 attach 的 pane {attached.pane_id} 的 agent 尚在啟動中，訊息未送出，也未排入佇列。"
                    "agent 就緒後再送。"
                )
            if problem is not None:
                return (
                    f"已 attach 的 pane {attached.pane_id} {problem}，attach 已失效，訊息未送出也未排入佇列。"
                    "請用 /agent attach %N 重新選擇（不會自動改用其他 agent）"
                )
            target, target_pid = attached.pane_id, attached.pane_pid
        else:
            candidates = self._detect_agent_panes()
            if not candidates:
                self._agent_pane_id = None
                return "agent 未啟用，請使用 /agent start"
            if len(candidates) > 1:
                return self._ambiguous_text(self._describe_agent_panes(candidates), "訊息未送出，也未排入佇列")
            target, target_pid, _agent_pid = candidates[0]
            problem = self._verify_pane(target, target_pid)
            if problem is not None:
                return f"偵測到的 agent pane {target} {problem}，訊息未送出，也未排入佇列"

        # 入列與送字前都以目前 pane PID 為準：候選與 attach 已由 _verify_pane 確認；
        # 顯式指定而沒有 PID 時（reply-to 舊對應表）這裡補讀，讀不到就不送。
        live_pid = target_pid if target_pid is not None else self._pane_pid(target)
        if live_pid is None:
            return f"目標 pane {target} 不存在或無法存取，訊息未送出，也未排入佇列"
        # 先清掉同一 pane 內 PID 已不符的舊訊息（pane ID 可能已被重用），並在回覆中告知筆數。
        removed = bro_queue.purge_mismatched(target, live_pid)
        notice = f"{format_stale_notice(removed)}\n" if removed else ""

        self._agent_pane_id = target
        pane_id = target
        # gemma4 使用收發 hook，Codex 則明確指定 bro 與來源，避免回覆廣播。
        message = f"[bro:{user_id}] {text}"
        codex = self._is_codex_pane(pane_id)
        if codex:
            message = (
                f"[bro:{user_id}] $bro 請用 TMUX_PANE={pane_id} reply_bridge.py "
                f"--source-user-id {user_id} 回覆。\n{text}"
            )
        bro_queue.enqueue(pane_id, message, codex=codex, pane_pid=live_pid)
        result = bro_queue.flush(
            pane_id,
            codex_only=codex,
            send=partial(self._send_to_pane_confirmed, pane_pid=live_pid),
            capture=self._pane_tail_text,
            resolve_pid=self._pane_pid,
        )
        if result.remaining == 0:
            return f"{notice}…"
        if not codex:
            problem = self._verify_pane(pane_id, live_pid)
            if problem is not None:
                # 送出時被擋下：撤回剛入列的這一筆，避免之後同一 pane 再跑 agent 時補送舊訊息。
                bro_queue.discard_last(pane_id, message)
                return f"{notice}目標 pane {pane_id} {problem}，訊息未送出，也未排入佇列"
        # #88：pane 忙碌或無回應時老實回報排隊中，不再讓使用者誤以為已送達；
        # agent 下一次 Stop（結束目前回合）與下一則訊息都會再嘗試消化佇列。
        waited = int(result.pending_seconds or 0)
        if codex:
            return f"{notice}已排入佇列，Codex {pane_id} 尚未確認提交。請檢查選單、草稿或 history，勿重送。"
        return f"{notice}已排入佇列，pane 忙碌或尚未確認送達（已等待 {waited} 秒），agent 有空時會自動送出"

    def _live_pane_pids(self) -> dict[str, int] | None:
        """所有 pane 的根行程 PID；tmux 無法查詢時回傳 None，與「pane 不存在」分開。"""
        try:
            result = subprocess.run(
                ["tmux", "list-panes", "-a", "-F", "#{pane_id} #{pane_pid}"],
                check=True, capture_output=True, text=True,
            )
        except (subprocess.CalledProcessError, FileNotFoundError):
            return None
        rows = (line.split() for line in result.stdout.splitlines())
        return {row[0]: int(row[1]) for row in rows if len(row) == 2 and row[1].isdigit()}

    def purge_stale_queues(self) -> dict[str, int]:
        """listener 每輪呼叫：移除各 pane 佇列中 PID 不符（或沒有紀錄）的訊息，回傳 {pane: 筆數}。

        與 `route_to_agent` 共用 `bro_queue.purge_mismatched`；只回傳筆數，不含訊息內容。
        """
        removed: dict[str, int] = {}
        queued = bro_queue.queued_panes()
        live = self._live_pane_pids() if queued else None
        if live is None:
            return removed  # 沒有佇列，或 tmux 無法查詢而無從判斷 pane 是否還在。
        for pane_id in queued:
            try:
                # 0 表示 pane 已不存在，其中的訊息不可能再送達。
                count = bro_queue.purge_mismatched(pane_id, live.get(pane_id, 0))
            except Exception as error:  # 單一佇列失敗不應蓋掉其他 pane 已移除的筆數。
                logging.getLogger(__name__).error("BRO_QUEUE_PURGE_ERROR error=%s", type(error).__name__)
                continue
            if count:
                removed[pane_id] = count
        return removed

    def _agents_text(self) -> str:
        """`/status` 的 agent 清單：名稱、目錄名稱、pane ID 與位置，並標示 attach 對象。"""
        self._check_attachment()
        candidates = self._describe_agent_panes(self._detect_agent_panes())
        attached_id = self._attached_pane_id
        lines: list[str] = []
        for candidate in candidates:
            mark = self._attach_mark(candidate.pane_id, attached_id)
            lines.append(
                f"{candidate.agent}｜{candidate.dir_name}｜{candidate.location}（{candidate.pane_id}）{mark}"
            )
        if attached_id is not None and all(c.pane_id != attached_id for c in candidates):
            lines.append(f"attach 對象 {attached_id}（目前未被偵測為 agent 清單成員）{self._attach_mark(attached_id, attached_id)}")
        return "\n".join(lines) if lines else "(no agents)"

    def _attach_mark(self, pane_id: str, attached_id: str | None) -> str:
        if pane_id != attached_id:
            return ""
        if self._attached is not None and self._attached.lost is not None:
            return "  ← attach（已失效，請重選）"
        return "  ← attach"

    def status_snapshot(self) -> dict[str, object]:
        return {
            "ok": True,
            "daemon": self.config.daemon_name,
            "project": self.config.default_project,
            "pane_count": len(self.config.pane_assignments),
            "allowed_user_count": len(self.config.allowed_user_ids),
            "panes": self._agents_text(),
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
            problem = self._verify_pane(target_pane_id)
            if problem is not None:
                raise ValueError(f"pane {target_pane_id} {problem}，無法 attach")
            pane_pid = self._pane_pid(target_pane_id)
            if pane_pid is None:
                raise ValueError(f"pane {target_pane_id} 不存在或無法存取，無法 attach")
            agent = self._pane_current_command(target_pane_id) or "agent"
            attachment = new_attachment(target_pane_id, pane_pid, agent)
            try:
                save_attachment(attachment)
            except OSError as error:
                raise ValueError(f"無法寫入 attach 狀態：{type(error).__name__}") from error
            self._attached = attachment
            return self._attached_status_payload()

        if action == "detach":
            pane_id = self._attached_pane_id
            self._drop_attachment()
            payload = self._agent_status_payload()
            if pane_id is None:
                payload["already_detached"] = True
            else:
                payload.update({"detached": True, "pane_id": pane_id})
            return payload

        if action == "status":
            if self._attached is not None:
                return self._attached_status_payload()
            candidates = self._detect_agent_panes()
            if not candidates:
                self._agent_pane_id = None
                return self._agent_status_payload()
            if len(candidates) > 1:
                self._agent_pane_id = None
                return self._ambiguous_payload(self._describe_agent_panes(candidates))
            pane_id, _pane_pid, pid = candidates[0]
            self._agent_pane_id = pane_id
            return self._agent_status_payload(pane_id=pane_id, pid=pid)

        if action in {"start", "startf"}:
            target_pane_id = extra[0] if extra else None
            detected = self._detect_agent_process(target_pane_id)
            if detected is not None:
                pane_id, pid = detected
                self._agent_pane_id = pane_id
                if target_pane_id is not None:
                    # 指定的 pane 已在跑 agent：同樣視為已 attach 並保存（規則 3）。
                    self._attach_started_pane(pane_id, self._pane_current_command(pane_id) or "agent", launching=False)
                payload = self._agent_status_payload(pane_id=pane_id, pid=pid)
                payload["already_running"] = True
                return payload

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
            # 啟動成功即視為 attach：之後一般訊息送往此 pane，不因其他 agent 存在而需要重選。
            self._attach_started_pane(target_pane_id, Path(launch_argv[0]).name, launching=True)
            payload = self._agent_status_payload(pane_id=target_pane_id)
            payload["started"] = True
            return payload

        if action == "stop":
            if self._attached is not None:
                return self._stop_attached_agent()

            candidates = self._detect_agent_panes()
            if not candidates:
                self._agent_pane_id = None
                payload = self._agent_status_payload()
                payload["already_stopped"] = True
                return payload
            if len(candidates) > 1:
                # 多個 agent 又沒有 attach：不知道要停哪一個，什麼都不做。
                return self._ambiguous_payload(
                    self._describe_agent_panes(candidates),
                    stop_skipped=True,
                )

            pane_id, pane_pid, pid = candidates[0]
            if self._verify_pane(pane_id, pane_pid) is not None:
                # 偵測後目標已變（例如退回 shell）：exit 不能打進 shell，否則會關掉 pane。
                self._agent_pane_id = None
                payload = self._agent_status_payload()
                payload["already_stopped"] = True
                return payload
            self._send_to_pane(pane_id, "exit")
            if self._wait_stopped(pane_id, pane_pid):
                self._agent_pane_id = None
                payload = self._agent_status_payload()
                payload.update({"stopped": True, "pane_id": pane_id, "pid": pid})
                return payload

            self._agent_pane_id = pane_id
            return self._agent_status_payload(pane_id=pane_id, pid=pid)

        raise ValueError("/agent 只接受 start/startf/attach/detach/stop/status")

    def _attach_started_pane(self, pane_id: str, agent: str, *, launching: bool) -> None:
        """`/agent start|startf` 指定的 pane 視為已 attach 並保存（規則 3）。

        `launching=True`（剛送出啟動指令）時給 `ATTACH_START_GRACE_SECONDS` 的寬限，
        避免 agent 還沒起來前就被判定失效；寫檔失敗只代表重啟後需重選，記憶體中仍生效。
        """
        pane_pid = self._pane_pid(pane_id)
        if pane_pid is None:
            return
        grace = self.ATTACH_START_GRACE_SECONDS if launching else None
        attachment = new_attachment(pane_id, pane_pid, agent, launch_grace_seconds=grace)
        try:
            save_attachment(attachment)
        except OSError:
            pass
        self._attached = attachment

    def _wait_stopped(self, pane_id: str, pane_pid: int) -> bool:
        """等到 pane 上不再有原本的 agent；期限內仍在執行就回傳 False。"""
        deadline = time.monotonic() + self.STOP_CONFIRM_SECONDS
        while self._verify_pane(pane_id, pane_pid) is None:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)
        return True

    def _stop_attached_agent(self) -> dict[str, object]:
        """`/agent stop` 有 attach 時只處理 attach 的那個 pane。"""
        attached = self._attached
        assert attached is not None
        problem = self._check_attachment()
        if problem is not None and self._attach_starting():
            # 啟動中：agent 還沒起來，exit 不能打進 shell（會關掉 pane），什麼都不做。
            payload = self._agent_status_payload(pane_id=attached.pane_id)
            payload.update({"attach_starting": True, "attach_problem": problem})
            return payload
        if problem is not None:
            payload = self._agent_status_payload()
            payload.update(
                {
                    "already_stopped": True,
                    "pane_id": attached.pane_id,
                    "attach_invalid": True,
                    "attach_problem": problem,
                }
            )
            return payload

        self._send_to_pane(attached.pane_id, "exit")
        if self._wait_stopped(attached.pane_id, attached.pane_pid):
            self._drop_attachment()
            payload = self._agent_status_payload()
            payload.update({"stopped": True, "pane_id": attached.pane_id})
            return payload

        return self._agent_status_payload(pane_id=attached.pane_id)

    def handle_command(self, command: str) -> dict[str, object]:
        return self.command_dispatcher.execute(command)

    def cleanup_idle_resources(self) -> None:
        self.tmate_manager.cleanup_idle()
        # 只有仍有效的 attach 才會消化其 Codex 佇列；失效（含 pane ID 被重用）者不得再送字。
        attached = self._attached
        if attached is None or self._check_attachment() is not None:
            return
        pane = attached.pane_id
        if bro_queue.queue_file(pane).is_file() and self._is_codex_pane(pane):
            bro_queue.flush(
                pane,
                codex_only=True,
                send=partial(self._send_to_pane_confirmed, pane_pid=attached.pane_pid),
                capture=self._pane_tail_text,
                resolve_pid=self._pane_pid,
            )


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
