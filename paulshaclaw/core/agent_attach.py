"""`/agent attach` 的持久化狀態與 pane 辨認資訊（paulshaclaw#410）。

狀態檔 `agent-attach.json` 只記 pane ID、pane PID、agent 指令名與時間戳：

- pane ID 是 tmux 給的代號，pane 結束後可能被重用，所以另記 pane PID（pane 的
  根行程）。`swap-pane` 會保留 pane ID 與 PID，屬於同一個 pane 時兩者都不變。
- 不存 token，也不存完整路徑。

寫法比照 `MessagePaneMap`：同目錄暫存檔 + `os.replace`，權限沿用預設（與同目錄
其他 state 檔一致）。讀檔時缺檔、壞掉或欄位不合法一律視為「沒有 attach」，不拋出。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from paulshaclaw.config import paths

ATTACH_STATE_FILE = "agent-attach.json"


@dataclass(frozen=True)
class AttachedAgent:
    pane_id: str
    pane_pid: int
    agent: str
    attached_at: float
    #: 失效原因。失效後不退回自動偵測，必須由使用者重新 attach 或 detach 才會清除。
    lost: str | None = None
    #: `/agent start` 送出啟動指令後的寬限期限（epoch 秒）。期限內 pane 仍是 shell、尚未出現
    #: agent 不算失效；期限後仍沒有 agent 才標記 lost。agent 出現後清為 None。
    launch_deadline: float | None = None


def attach_state_path() -> Path:
    return paths.state_path(ATTACH_STATE_FILE)


def load_attachment(path: str | Path | None = None) -> AttachedAgent | None:
    target = Path(path) if path is not None else attach_state_path()
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    pane_id = payload.get("pane_id")
    pane_pid = payload.get("pane_pid")
    if not isinstance(pane_id, str) or not pane_id.startswith("%"):
        return None
    if not isinstance(pane_pid, int) or isinstance(pane_pid, bool) or pane_pid <= 0:
        # 沒有 PID 就無法辨認是不是同一個 pane，不能沿用。
        return None
    agent = payload.get("agent")
    attached_at = payload.get("attached_at")
    lost = payload.get("lost")
    launch_deadline = payload.get("launch_deadline")
    return AttachedAgent(
        pane_id=pane_id,
        pane_pid=pane_pid,
        agent=agent if isinstance(agent, str) and agent else "agent",
        attached_at=float(attached_at) if isinstance(attached_at, (int, float)) else 0.0,
        lost=lost if isinstance(lost, str) and lost else None,
        launch_deadline=float(launch_deadline)
        if isinstance(launch_deadline, (int, float)) and not isinstance(launch_deadline, bool)
        else None,
    )


def save_attachment(attachment: AttachedAgent, path: str | Path | None = None) -> None:
    target = Path(path) if path is not None else attach_state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pane_id": attachment.pane_id,
        "pane_pid": attachment.pane_pid,
        "agent": attachment.agent,
        "attached_at": attachment.attached_at,
        "lost": attachment.lost,
        "launch_deadline": attachment.launch_deadline,
    }
    tmp_path = target.with_name(target.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp_path, target)


def clear_attachment(path: str | Path | None = None) -> None:
    target = Path(path) if path is not None else attach_state_path()
    target.unlink(missing_ok=True)


def new_attachment(
    pane_id: str,
    pane_pid: int,
    agent: str,
    *,
    launch_grace_seconds: float | None = None,
) -> AttachedAgent:
    now = time.time()
    deadline = now + launch_grace_seconds if launch_grace_seconds else None
    return AttachedAgent(
        pane_id=pane_id,
        pane_pid=pane_pid,
        agent=agent or "agent",
        attached_at=now,
        launch_deadline=deadline,
    )


def pane_pid_of(pane_id: str) -> int | None:
    """tmux pane 的根行程 PID；pane 不存在或 tmux 不可用時回傳 None。"""
    try:
        result = subprocess.run(
            ["tmux", "display-message", "-p", "-t", pane_id, "#{pane_pid}"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    raw = result.stdout.strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None
