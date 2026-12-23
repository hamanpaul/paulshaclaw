"""M6 §5.3 consumer 狀態恢復契約。

查詢是 authority，事件只是提示：consumer 的正確性不依賴事件不遺失。
（paulsha-thala ``docs/m6-spec.md`` §5.3、``docs/monitor-consumer.md``）

| 情境 | 行為 |
|---|---|
| 重啟或查詢中斷、cursor 仍有效 | ``events(after=cursor)`` 重播；同一事件重複收到結果不變 |
| ``CursorExpired`` | 丟棄 cursor，重查 status 與 decision queue，再從 ``oldest - 1`` 接續 |
| DB 或 runtime 身分改變 | 視同 cursor 失效（同上）；絕不拿舊 DB 的 cursor 查新 DB |
| 處理事件後、保存 cursor 前當掉 | 重啟後重播同一批，結果與只處理一次相同 |

每次 ``sync`` 先查 ``runtime_status`` 比對 ``db_identity`` 與
``runtime_instance_id``，再決定能不能用保存的 cursor；身分缺失時無法確認
相同，保守地重新取得狀態。cursor 只在一頁事件處理完之後才保存。

**resync 的接續點（與規格「從目前的序號接續」的差異）**：monitor 協定 3 沒有
「取目前通知序號」的查詢——``status``／``runtime_status`` 都不帶通知序號，
``events`` 的 ``next`` 只回到這一頁的最後一筆。因此 resync 從 ``CursorExpired``
的 ``oldest - 1``（沒有收到 CursorExpired 時，以 ``events(after=0, limit=0)`` 只驗
retention 取得同一個接續點）接續，並重播保留期內的事件；其中有些早於剛重查的
snapshot、已反映在 authority 裡。這樣做結果仍正確：事件只是提示，handler 必須冪等
（cockpit 的 handler 只標記哪些 claim 需要重查），重播只是多做一次已做過的標記；
代價是 resync 後一次性的重播量（單輪最多 ``max_pages × page_limit`` 筆，其餘下一輪
接續）。反過來，若改成「跳過保留期、從最新序號接續」，在沒有序號查詢的前提下只能
靠猜，可能漏掉 snapshot 之後的事件，所以不採用。身分缺失時每一輪都必定 resync，
這時只保存接續點、不重播，避免每輪重播整段保留期。
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from paulshaclaw.thala.monitor import (
    CursorExpired,
    DecisionItem,
    MonitorSession,
    Notification,
    RuntimeIdentity,
    StatusSnapshot,
)

logger = logging.getLogger(__name__)

#: 每頁事件數（server 上限 1000，且整行受 4 MiB 限制）。
DEFAULT_PAGE_LIMIT = 200
#: 單次 sync 最多重播幾頁；剩下的留給下一輪，避免一次卡太久。
DEFAULT_MAX_PAGES = 20


@dataclass(frozen=True)
class CursorState:
    cursor: int
    db_identity: str | None
    runtime_instance_id: str | None

    @property
    def identity(self) -> RuntimeIdentity:
        return RuntimeIdentity(db_identity=self.db_identity, runtime_instance_id=self.runtime_instance_id)


class CursorStore:
    """以 JSON 檔保存「已處理完成」的 cursor 與兩個身分（原子寫入）。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> CursorState | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        cursor = data.get("cursor")
        if isinstance(cursor, bool) or not isinstance(cursor, int):
            return None
        db_identity = data.get("db_identity")
        runtime_id = data.get("runtime_instance_id")
        return CursorState(
            cursor=cursor,
            db_identity=db_identity if isinstance(db_identity, str) and db_identity else None,
            runtime_instance_id=runtime_id if isinstance(runtime_id, str) and runtime_id else None,
        )

    def save(self, state: CursorState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {
                "cursor": state.cursor,
                "db_identity": state.db_identity,
                "runtime_instance_id": state.runtime_instance_id,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        fd, tmp = tempfile.mkstemp(prefix=".cursor-", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class MemoryCursorStore:
    """測試與不需持久化的呼叫端用；語意同 CursorStore。"""

    def __init__(self, state: CursorState | None = None) -> None:
        self.state = state

    def load(self) -> CursorState | None:
        return self.state

    def save(self, state: CursorState) -> None:
        self.state = state

    def clear(self) -> None:
        self.state = None


class CursorStoreLike(Protocol):
    def load(self) -> CursorState | None: ...

    def save(self, state: CursorState) -> None: ...

    def clear(self) -> None: ...


class ConsumerHandler(Protocol):
    """事件與 authority 的處理端；``apply_event`` 必須冪等（同一事件可能重播）。"""

    def apply_snapshot(self, status: StatusSnapshot, queue: tuple[DecisionItem, ...]) -> None: ...

    def apply_event(self, event: Notification) -> None: ...


@dataclass(frozen=True)
class SyncResult:
    #: ``replay``：沿用保存的 cursor；``resync``：丟棄 cursor、重查 authority。
    mode: str
    #: ``ok``、``no_cursor``、``identity_missing``、``identity_changed``、``cursor_expired``。
    reason: str
    cursor: int
    events: int
    identity: RuntimeIdentity
    snapshot: StatusSnapshot | None = None
    queue: tuple[DecisionItem, ...] | None = None
    #: cursor 讀寫失敗之類不影響顯示的警告（不阻擋這一輪的結果）。
    warnings: tuple[str, ...] = ()


#: cursor 檔讀寫失敗只降級成警告：最壞情況是下一輪重播（handler 冪等）或重查 authority。
_STORE_ERRORS = (OSError, ValueError)


def invalid_cursor_reason(saved: CursorState | None, identity: RuntimeIdentity) -> str | None:
    """保存的 cursor 不能用的原因；可用時回 None。"""
    if saved is None:
        return "no_cursor"
    if not identity.complete or not saved.identity.complete:
        return "identity_missing"
    if saved.identity != identity:
        return "identity_changed"
    return None


class ThalaConsumer:
    def __init__(
        self,
        store: CursorStoreLike,
        handler: ConsumerHandler,
        *,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        max_pages: int = DEFAULT_MAX_PAGES,
    ) -> None:
        self.store = store
        self.handler = handler
        self.page_limit = max(1, min(int(page_limit), 1000))
        self.max_pages = max(1, int(max_pages))
        self._warnings: list[str] = []

    def sync(self, session: MonitorSession) -> SyncResult:
        self._warnings = []
        identity = session.runtime_status().identity
        saved = self._load()
        reason = invalid_cursor_reason(saved, identity)
        if reason is None and saved is not None:
            try:
                cursor, count = self._replay(session, saved.cursor, identity)
            except CursorExpired as expired:
                result = self._resync(session, identity, "cursor_expired", oldest=expired.oldest)
            else:
                result = SyncResult(mode="replay", reason="ok", cursor=cursor, events=count, identity=identity)
        else:
            result = self._resync(session, identity, reason or "no_cursor")
        return replace(result, warnings=tuple(dict.fromkeys(self._warnings)))

    # -- cursor 檔：失敗只記警告 -----------------------------------------------

    def _store_warning(self, action: str, exc: BaseException) -> None:
        message = f"cursor 無法{action}（{exc.__class__.__name__}）"
        logger.warning("thala consumer %s：%s", message, exc)
        self._warnings.append(message)

    def _load(self) -> CursorState | None:
        try:
            return self.store.load()
        except _STORE_ERRORS as exc:
            # 讀不到就當沒有 cursor：保守地重查 authority。
            self._store_warning("讀取", exc)
            return None

    def _save(self, state: CursorState) -> None:
        try:
            self.store.save(state)
        except _STORE_ERRORS as exc:
            # 沒存到：下一輪從舊 cursor 重播（冪等）或依身分重查，不影響這一輪顯示。
            self._store_warning("保存", exc)

    def _clear(self) -> None:
        try:
            self.store.clear()
        except _STORE_ERRORS as exc:
            # 舊 cursor 仍帶舊身分；下一輪比對身分不符會再重查，不會拿它查新 DB。
            self._store_warning("清除", exc)

    # -- 內部 -----------------------------------------------------------------

    def _resync(
        self,
        session: MonitorSession,
        identity: RuntimeIdentity,
        reason: str,
        *,
        oldest: int | None = None,
    ) -> SyncResult:
        # 先丟棄舊 cursor：之後無論哪一步失敗，下次都不會再拿它去查（新 DB）。
        self._clear()
        start = self._resume_point(session, oldest)
        snapshot = session.status()
        queue = session.decision_queue()
        self.handler.apply_snapshot(snapshot, queue)
        self._save(CursorState(start, identity.db_identity, identity.runtime_instance_id))
        if not identity.complete:
            # 身分缺失：下一輪無法確認是同一個 DB，必定再重查 authority；事件只是提示，
            # 不在每輪重播整段保留期的事件。
            return SyncResult(
                mode="resync",
                reason=reason,
                cursor=start,
                events=0,
                identity=identity,
                snapshot=snapshot,
                queue=queue,
            )
        try:
            cursor, count = self._replay(session, start, identity)
        except CursorExpired as expired:
            # 重查與重播之間 retention 剛好清掉：authority 已到手，從新的 oldest 接續。
            start = max(expired.oldest - 1, 0)
            self._save(CursorState(start, identity.db_identity, identity.runtime_instance_id))
            cursor, count = start, 0
        return SyncResult(
            mode="resync",
            reason=reason,
            cursor=cursor,
            events=count,
            identity=identity,
            snapshot=snapshot,
            queue=queue,
        )

    def _resume_point(self, session: MonitorSession, oldest: int | None) -> int:
        """從哪個 cursor 接續：``CursorExpired.oldest - 1``；沒有就以 ``events(0, 0)``
        驗證 retention 取得（limit 0 只檢查保留期，不取事件）。"""
        if oldest is not None:
            return max(oldest - 1, 0)
        try:
            session.events(after=0, limit=0)
        except CursorExpired as expired:
            return max(expired.oldest - 1, 0)
        return 0

    def _replay(self, session: MonitorSession, cursor: int, identity: RuntimeIdentity) -> tuple[int, int]:
        count = 0
        for _ in range(self.max_pages):
            page = session.events(after=cursor, limit=self.page_limit)
            if not page.events:
                break
            for event in page.events:
                if event.cursor <= cursor:
                    continue  # 不是嚴格遞增的重複項：冪等略過。
                self.handler.apply_event(event)
                count += 1
            cursor = max(page.next, cursor)
            # 一頁處理完才保存；在這之前當掉會重播同一頁（handler 冪等）。
            self._save(CursorState(cursor, identity.db_identity, identity.runtime_instance_id))
            if len(page.events) < self.page_limit:
                break
        return cursor, count
