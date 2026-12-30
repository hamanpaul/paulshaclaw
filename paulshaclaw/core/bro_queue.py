"""Telegram → agent pane 的送出序列化與到達驗證（#88）。

`daemon._send_to_pane()` 原本是無條件 `tmux send-keys`：pane busy 時字元會插進
agent 現有輸入中間，daemon 也無從得知有沒有真的送達，agent 卡死/OOM 時訊息就
無聲蒸發。這裡改成單一序列化出口：每則訊息先落地成 per-pane JSONL 佇列，
`flush()` 永遠只嘗試佇列最前面那一筆，send-keys 之後短暫輪詢 `capture-pane`
確認文字真的出現在畫面上；沒確認到就整批留在佇列裡（保序、不越級），交給下一次
呼叫（下一則使用者訊息，或 agent Stop hook 結束當下）重試。

busy-idle 偵測本身刻意不做：對現場 tmux pane 實測過，claude/gemma4 這類 TUI
（非 shell）畫面最後一行恆是自己的 footer／輸入框，不會以 `$`/`>` 結尾；輸入框
內文字（idle 佔位、或使用者已輸入但尚未送出的暫存訊息）與「正在產生輸出」在單張
截圖上經常無法可靠分辨。把這種猜測包裝成「偵測到 busy」只會製造假安全感，比不做
還糟——因此改用「送出後驗證有沒有出現」取代「送出前猜測忙不忙」。

Codex 另走 codex_delivery，以 history 新增的提交紀錄驗收，未決時只查紀錄。

目標 pane 身分（#410 follow-up）：每筆訊息入列時記下 pane 根行程 PID。所有投遞路徑在
實際送字（含 Codex 貼上）前都比對目前 PID；不符或沒有紀錄（舊格式）的訊息停下、不送、
不移除。移除只經 `purge_mismatched`，由 daemon 與 listener 呼叫並告知筆數。

其他 pane 驗證機制的邊界（實測結論，別誤讀成「保證恰好一次」）：

- shell pane 送出後文字會 echo，**忙碌中送出也驗得到**，且忙完真的只執行一次
  （實測：`sleep` 執行中 send-keys → `delivered=1`，sleep 結束後訊息被執行一次）。
- pane 不存在時 send 硬失敗，佇列原樣保留，不會遺失。
- 但目標程式若**不原樣回顯**收到的文字，就會驗不到而保守失敗：實測 `less` 會把
  輸入當自己的命令吃掉、畫面只剩殘句，於是訊息其實已經送達卻仍留在佇列，下次
  flush 會**重送一次**。也就是說重送的觸發條件不只「render 慢於確認視窗」，
  而是「畫面上找不到原字串」的所有情形。這個取捨是刻意的：寧可偶爾重複，也不要
  像改版前那樣有時完全遺失且零痕跡。
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from paulshaclaw.config import paths
from paulshaclaw.core import codex_delivery
from paulshaclaw.core.agent_attach import pane_pid_of


def queue_file(pane_id: str) -> Path:
    """單一 pane 的送出佇列檔路徑——JSONL，一行一則待送訊息。"""
    safe_name = pane_id.lstrip("%") or "unknown"
    return paths.state_path("bro-queue", f"{safe_name}.jsonl")


@contextlib.contextmanager
def _locked(pane_id: str) -> Iterator[None]:
    """跨程序鎖：daemon（route_to_agent）與 Stop hook 都可能同時碰同一個佇列檔。"""
    lock_path = queue_file(pane_id).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _read_entries(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    entries: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except (json.JSONDecodeError, ValueError):
            continue  # 壞掉的單行不拖垮整個佇列
    return entries


def _write_entries(path: Path, entries: list[dict[str, object]]) -> None:
    if not entries:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries) + "\n",
        encoding="utf-8",
    )


def _entry_pid(entry: dict[str, object]) -> int | None:
    """入列時記下的 pane PID；缺項或型別不對（舊格式）一律回傳 None。"""
    pid = entry.get("pane_pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
        return pid
    return None


def _matches_live(entry: dict[str, object], live_pid: int | None) -> bool:
    """訊息是否仍屬於目前這個 pane：必須有入列 PID 且與現在的 pane PID 相同。

    現在的 PID 讀不到（pane 已不存在）時一律視為不符，不送、不猜。
    """
    return live_pid is not None and _entry_pid(entry) == live_pid


def enqueue(pane_id: str, message: str, *, codex: bool = False, pane_pid: int | None = None) -> Path:
    """把訊息接到 pane 佇列尾端；回傳佇列檔路徑供呼叫端記錄／除錯。

    `pane_pid` 是入列當下 pane 的根行程 PID。之後任何投遞路徑送字前都要比對它；
    沒有記錄的訊息不會被送出。
    """
    with _locked(pane_id):
        path = queue_file(pane_id)
        entries = _read_entries(path)
        entry: dict[str, object] = {"message": message, "queued_at": time.time()}
        if pane_pid is not None:
            entry["pane_pid"] = pane_pid
        if codex:
            entry["codex"] = True
        entries.append(entry)
        _write_entries(path, entries)
    return path


def discard_last(pane_id: str, message: str) -> bool:
    """移除佇列中最後一筆與 `message` 相同的項目；送出前就被擋下的訊息用它撤回入列。

    只在剛呼叫 `enqueue` 後、且 `flush` 因目標 pane 失效而拒絕送出時使用，
    不影響佇列中其他項目的順序。回傳是否真的移除了一筆。
    """
    with _locked(pane_id):
        path = queue_file(pane_id)
        entries = _read_entries(path)
        for index in range(len(entries) - 1, -1, -1):
            if entries[index].get("message") == message:
                del entries[index]
                _write_entries(path, entries)
                return True
    return False


def _default_send(pane_id: str, message: str) -> bool:
    try:
        subprocess.run(
            ["tmux", "send-keys", "-t", pane_id, "-l", message],
            check=True, capture_output=True,
        )
        subprocess.run(
            ["tmux", "send-keys", "-t", pane_id, "Enter"],
            check=True, capture_output=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False
    return True


def _default_capture(pane_id: str, *, lines: int = 200) -> str:
    try:
        result = subprocess.run(
            # -J：把因 pane 寬度造成的軟斷行重新接回同一邏輯行（保留斷行處的空白），
            # 避免長訊息單純因為剛好卡在換行位置就被誤判成沒送達。
            ["tmux", "capture-pane", "-p", "-J", "-t", pane_id, "-S", f"-{lines}"],
            check=True, capture_output=True, text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""
    return result.stdout


def _normalize(text: str) -> str:
    # tmux 依 pane 寬度換行，長訊息可能被截成兩個畫面行；比對前先攤平，
    # 避免單純因為斷行位置就誤判成「沒送達」。
    return text.replace("\r", "").replace("\n", "")


@dataclass(frozen=True)
class FlushResult:
    delivered: int
    remaining: int
    pending_seconds: float | None  # 佇列最前面那筆已經等了多久
    #: 最前面那筆的入列 PID 與目前 pane 不符（或沒有記錄）而停下。停下時不移除，
    #: 移除與告知由 `purge_mismatched` 統一處理。
    pane_mismatch: bool = False


def _live_pane_pid(pane_id: str) -> int | None:
    """目前 pane 的根行程 PID；未指定 `resolve_pid` 時的預設來源（Stop hook 走這裡）。"""
    return pane_pid_of(pane_id)


def flush(
    pane_id: str,
    *,
    max_attempts: int = 1,
    codex_only: bool = False,
    send: Callable[[str, str], bool] = _default_send,
    capture: Callable[[str], str] = _default_capture,
    confirm_timeout: float = 0.25,
    confirm_interval: float = 0.05,
    sleep: Callable[[float], None] = time.sleep,
    resolve_pid: Callable[[str], int | None] | None = None,
) -> FlushResult:
    """嘗試把佇列最前面的訊息送出並驗證；一次呼叫最多處理 `max_attempts` 筆。

    `send` 失敗（例外或回傳 False）與驗證逾時都會讓迴圈在該筆停下並保留佇列——
    刻意不嘗試佇列裡更後面的項目，避免跳號造成訊息倒序抵達。

    每一筆在實際送字（含 Codex 貼上）前，都會以 `resolve_pid` 取得 pane 目前的
    PID 比對入列紀錄；不符或沒有紀錄就停下、不送、不移除（`pane_mismatch=True`）。
    """
    resolve = resolve_pid or _live_pane_pid
    with _locked(pane_id):
        path = queue_file(pane_id)
        entries = _read_entries(path)
        delivered = 0
        pane_mismatch = False

        def same_pane() -> bool:
            nonlocal pane_mismatch
            pane_mismatch = not _matches_live(entries[0], resolve(pane_id))
            return not pane_mismatch

        try:
            for _ in range(max_attempts):
                if not entries:
                    break
                head = entries[0]
                if not same_pane():
                    break
                if head.get("codex"):
                    if not codex_delivery.deliver(
                        pane_id, head, lambda: _write_entries(path, entries), same_pane
                    ):
                        break
                    entries.pop(0)
                    delivered += 1
                    continue
                if codex_only:
                    # 舊版已嘗試投遞的訊息可能仍在草稿，不得改走 send-keys 重送。
                    break
                message = str(head.get("message", ""))
                if not send(pane_id, message):
                    break
                deadline = time.monotonic() + confirm_timeout
                confirmed = False
                while True:
                    if _normalize(message) in _normalize(capture(pane_id)):
                        confirmed = True
                        break
                    if time.monotonic() >= deadline:
                        break
                    sleep(confirm_interval)
                if not confirmed:
                    break
                entries.pop(0)
                delivered += 1
        finally:
            # `send` 若是會 raise 的實作（daemon 對硬性 tmux 失敗維持既有語意），
            # 例外會從這裡繼續往外炸；但無論如何，這個 finally 先把目前為止已經
            # 確認送達的項目寫回磁碟，不讓多筆 attempts 裡的部份進度因為後面
            # 那筆的例外而遺失、造成下次重複重送。
            _write_entries(path, entries)
        pending_seconds = None
        if entries:
            queued_at = entries[0].get("queued_at")
            if isinstance(queued_at, (int, float)):
                pending_seconds = max(0.0, time.time() - queued_at)
    return FlushResult(
        delivered=delivered,
        remaining=len(entries),
        pending_seconds=pending_seconds,
        pane_mismatch=pane_mismatch,
    )


def purge_mismatched(pane_id: str, live_pid: int | None) -> int:
    """移除這個 pane 佇列中與目前 PID 不符（或沒有入列 PID）的訊息，回傳移除筆數。

    這是佇列中唯一會因 PID 不符而移除訊息的地方；daemon 與 listener 都呼叫它，
    呼叫端再依回傳筆數告知。`live_pid` 為 None 表示讀不到、無從判斷，不移除並回傳 0。
    為 0 表示確定 pane 已不存在，全部移除。
    移除的訊息內容不會被回傳或記錄。
    """
    if live_pid is None:
        return 0
    with _locked(pane_id):
        path = queue_file(pane_id)
        entries = _read_entries(path)
        kept = [entry for entry in entries if _matches_live(entry, live_pid)]
        removed = len(entries) - len(kept)
        if removed:
            _write_entries(path, kept)
    return removed


def queued_panes() -> list[str]:
    """目前有佇列檔的 pane ID 清單（唯讀，不取鎖）。"""
    root = paths.state_path("bro-queue")
    if not root.exists():
        return []
    return [
        _pane_id_from_queue_file(entry)
        for entry in sorted(root.iterdir())
        if entry.is_file() and entry.suffix == ".jsonl" and _pane_id_from_queue_file(entry) != "unknown"
    ]


@dataclass(frozen=True)
class PaneBacklog:
    """單一 pane 佇列的唯讀積壓摘要（#275 告警用，不改動佇列檔）。"""

    pane_id: str
    remaining: int
    head_queued_at: float | None  # 佇列最前筆的 enqueue 時間戳；佇列空時為 None
    head_message: str | None
    pending_seconds: float | None  # 最前筆已等待秒數；無 queued_at 時為 None


def _pane_id_from_queue_file(path: Path) -> str:
    """由佇列檔名反推 pane_id（`queue_file` 把 leading `%` 剝掉，這裡補回）。

    tmux pane_id 恆以 `%` 開頭，故非 `unknown` 的檔名一律補回 `%`；`unknown`
    為 `queue_file` 對空 pane_id 的 fallback，保持原樣。
    """
    stem = path.stem  # 去掉 .jsonl
    if stem == "unknown":
        return "unknown"
    return f"%{stem}"


def list_backlogs(*, now: Callable[[], float] = time.time) -> list[PaneBacklog]:
    """唯讀列出各 pane 佇列的積壓狀況，供告警模組輪詢（#275）。

    不呼叫 `flush()`、不改動任何佇列檔；逐一對每個佇列檔取跨程序鎖後讀內容。
    空佇列檔（已消化）不列入回傳值——沒積壓就不需要告警。
    """
    root = paths.state_path("bro-queue")
    if not root.exists():
        return []
    # 只取一次時間：逐 pane 各自呼叫 now() 會讓同一輪的 pending_seconds 互相漂移。
    now_value = now()
    results: list[PaneBacklog] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_file() or entry.suffix != ".jsonl":
            continue
        pane_id = _pane_id_from_queue_file(entry)
        with _locked(pane_id):
            entries = _read_entries(entry)
        if not entries:
            continue
        head = entries[0]
        raw_queued_at = head.get("queued_at")
        head_queued_at = raw_queued_at if isinstance(raw_queued_at, (int, float)) else None
        head_message = str(head.get("message", "")) if "message" in head else None
        pending_seconds = None
        if head_queued_at is not None:
            pending_seconds = max(0.0, now_value - head_queued_at)
        results.append(
            PaneBacklog(
                pane_id=pane_id,
                remaining=len(entries),
                head_queued_at=head_queued_at,
                head_message=head_message,
                pending_seconds=pending_seconds,
            )
        )
    return results
