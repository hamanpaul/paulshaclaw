"""Codex TUI 收件確認。只接受這次提交後的 history，不以畫面回顯出佇列。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Callable

from paulshaclaw.config import paths


def _tmux(*args: str, data: str | None = None) -> str:
    return subprocess.run(
        ["tmux", *args], input=data, text=True, capture_output=True, check=True, timeout=2,
    ).stdout


def _screen(pane: str) -> str:
    state = _tmux("display-message", "-p", "-t", pane,
                  "#{pane_current_command}:#{pane_in_mode}").strip()
    if state != "codex:0":
        return ""
    return _tmux("capture-pane", "-p", "-e", "-t", pane)


def _plain(screen: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", screen)


def _ready(pane: str) -> bool:
    screen = _screen(pane)
    tail = [line.strip() for line in _plain(screen).splitlines()[-16:]]
    is_recap = any(re.fullmatch(r"Your [0-9]{4} Codex Recap", line) for line in tail)
    if is_recap and "› Watch now" in tail and any("esc dismiss" in s for s in tail):
        _tmux("send-keys", "-t", pane, "Escape")
        time.sleep(0.15)
        screen = _screen(pane)
    footer = "\n".join(_plain(screen).splitlines()[-12:]).lower()
    if "esc dismiss" in footer or "esc to interrupt" in footer:
        return False
    # 只接受最後一個輸入列的淡色 placeholder。空白、其他選單及未送草稿皆保留。
    prompt = screen.rpartition("›")[2].splitlines()
    return bool("›" in screen and prompt and " \x1b[2m" in prompt[0]
                and len(prompt) > 1 and not _plain(prompt[1]).strip())


def _submitted(history: Path, offset: int, prompt: str) -> bool:
    if not history.exists():
        return False
    with history.open("rb") as stream:
        stream.seek(offset)
        for line in stream:
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(record, dict) and record.get("text") == prompt:
                return True
    return False


def deliver(
    pane: str,
    entry: dict[str, object],
    checkpoint: Callable[[], None],
    same_pane: Callable[[], bool],
) -> bool:
    """Enter 前持久化起點，逾時後僅再查提交紀錄，絕不重貼未決訊息。"""
    history = Path(os.environ.get("CODEX_HOME") or paths.codex_root()) / "history.jsonl"
    prompt = str(entry["message"])
    try:
        offset = entry.get("history_offset")
        if isinstance(offset, int):
            return _submitted(history, offset, prompt)
        if not _ready(pane) or "\x1b" in prompt:
            return False
        name = "psc-" + uuid.uuid4().hex
        _tmux("load-buffer", "-b", name, "-", data=prompt)
        if not same_pane():
            _tmux("delete-buffer", "-b", name)
            return False
        try:
            _tmux("paste-buffer", "-p", "-r", "-d", "-b", name, "-t", pane)
        except (OSError, subprocess.SubprocessError):
            _tmux("delete-buffer", "-b", name)
            raise
        # 等 TUI 完成 bracketed paste，僅在本次草稿出現後按 Enter。
        deadline = time.monotonic() + 1
        while True:
            screen = _plain(_screen(pane))
            draft = screen.rpartition("› ")[2]
            if "esc dismiss" in "\n".join(screen.splitlines()[-12:]).lower():
                return False
            if draft.startswith(prompt.replace("\n", "\n  ") + "\n"):
                break
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        offset = history.stat().st_size if history.exists() else 0
        entry["history_offset"] = offset
        checkpoint()
        if not same_pane():
            # 尚未按 Enter。flush 會把保留的訊息寫回，之後不可誤當成已提交。
            del entry["history_offset"]
            return False
        _tmux("send-keys", "-t", pane, "Enter")
        deadline = time.monotonic() + 2
        while not _submitted(history, offset, prompt):
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        return True
    except (OSError, subprocess.SubprocessError):
        return False
