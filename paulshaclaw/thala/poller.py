"""背景輪詢 thala monitor，產出 ``JobsView``；UI 只讀最新結果，永不阻塞。

每輪開一條 consumer 連線：先依 §5.3 同步（``ThalaConsumer.sync``），再查 status
與 decision queue（authority），最後對有 job 的 claim 以 ``inspect`` 補上 stage、
persona、agent_model（依 JobRef 快取；事件提到的 claim 會讓快取失效）。
任何失敗都轉成 degraded／未設定／不相容的 ``JobsView``，不拋出到 UI。
"""
from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Mapping

from paulshaclaw.thala.consumer import CursorStore, CursorStoreLike, ThalaConsumer
from paulshaclaw.thala.monitor import (
    DecisionItem,
    IncompatibleProtocol,
    JobDetail,
    Malformed,
    JobRef,
    MonitorReplyError,
    MonitorSession,
    Notification,
    StatusSnapshot,
    ThalaMonitorClient,
    ThalaMonitorError,
    ThalaNotConfigured,
    ThalaUnavailable,
)
from paulshaclaw.thala.view import (
    STATE_DEGRADED,
    STATE_INCOMPATIBLE,
    STATE_NOT_CONFIGURED,
    STATE_PENDING,
    STATE_UNAVAILABLE,
    JobsView,
    build_jobs_view,
    unavailable_view,
)

#: 輪詢間隔（秒）。#393：只做唯讀查詢、間隔至少 30 秒。
DEFAULT_INTERVAL_SECONDS = 30.0
MIN_INTERVAL_SECONDS = 30.0
INTERVAL_ENV = "PSC_THALA_POLL_SECONDS"
CURSOR_PATH_ENV = "PSC_THALA_CURSOR_PATH"
#: 每輪最多補查幾個 job 的 inspect，限制單輪延遲。
DEFAULT_MAX_INSPECTS = 24
JOB_CACHE_LIMIT = 512


def interval_from_env(env: Mapping[str, str] | None = None) -> float:
    source = os.environ if env is None else env
    raw = (source.get(INTERVAL_ENV) or "").strip()
    try:
        value = float(raw) if raw else DEFAULT_INTERVAL_SECONDS
    except ValueError:
        value = DEFAULT_INTERVAL_SECONDS
    return max(value, MIN_INTERVAL_SECONDS)


def default_cursor_path(env: Mapping[str, str] | None = None) -> Path:
    source = os.environ if env is None else env
    explicit = (source.get(CURSOR_PATH_ENV) or "").strip()
    if explicit:
        return Path(explicit)
    from paulshaclaw.config import paths

    return paths.state_path("thala-consumer", "cockpit-cursor.json")


class _Stopped(Exception):
    """poller 收到 stop：放棄這一輪剩下的查詢，不發布結果。"""


def view_for_error(exc: BaseException) -> JobsView:
    """把查詢失敗轉成面板可顯示的狀態（不含任何憑證或 payload）。"""
    if isinstance(exc, ThalaNotConfigured):
        return unavailable_view(STATE_NOT_CONFIGURED, str(exc))
    if isinstance(exc, IncompatibleProtocol):
        return unavailable_view(STATE_INCOMPATIBLE, str(exc), supported_protocol=exc.supported)
    if isinstance(exc, ThalaUnavailable):
        return unavailable_view(STATE_UNAVAILABLE, str(exc))
    if isinstance(exc, Malformed):
        # Thala 的回覆超過 4 MiB 單行上限時改回 Malformed（status 含已結案 claim、會成長）；
        # 協定問題另案處理，這裡只把可能原因寫明，方便辨識。
        return unavailable_view(
            STATE_DEGRADED, "thala monitor error: malformed（可能是回覆過大：超過 4 MiB 單行上限時 Thala 改回 Malformed）"
        )
    if isinstance(exc, MonitorReplyError):
        return unavailable_view(STATE_DEGRADED, f"thala monitor error: {exc.code}")
    if isinstance(exc, ThalaMonitorError):
        return unavailable_view(STATE_DEGRADED, str(exc))
    return unavailable_view(STATE_DEGRADED, f"內部錯誤：{exc.__class__.__name__}")


def inspect_jobs(
    session: MonitorSession,
    snapshot: StatusSnapshot,
    cache: "OrderedDict[JobRef, JobDetail] | dict[JobRef, JobDetail]",
    max_inspects: int,
    should_stop: Callable[[], bool] = lambda: False,
) -> dict[JobRef, str]:
    """對未結案 claim 的執行中／等待啟動 job 補查 inspect；回傳 job → claim 對照。

    ``should_stop`` 回 True 時停止補查（poller 關閉、或 bot 的整體期限快到）。
    """
    budget = max_inspects
    claim_of: dict[JobRef, str] = {}
    for claim in snapshot.claims:
        if claim.closure is not None:
            continue
        for ref in (*claim.running_jobs, *claim.pending_launch):
            claim_of[ref] = claim.claim
            if ref in cache or budget <= 0 or should_stop():
                continue
            budget -= 1
            try:
                cache[ref] = session.inspect_job(claim.claim, ref)
            except MonitorReplyError:
                continue  # NotFound／ViewUnavailable：該 job 顯示 "--"
    return claim_of


#: 整體期限快到時保留這麼多秒不再補查 inspect，讓已拿到的結果能及時回傳。
INSPECT_DEADLINE_MARGIN_SECONDS = 0.3


def query_jobs_view(
    client: ThalaMonitorClient,
    *,
    max_inspects: int = DEFAULT_MAX_INSPECTS,
    deadline_seconds: float | None = None,
    now: float | None = None,
) -> JobsView:
    """一次性查詢（bot 狀態查詢用）：status＋decision queue＋必要的 inspect。永不拋例外。

    ``deadline_seconds`` 是整體期限（連線＋所有請求）：status／decision queue 沒在期限內
    拿到就回降級訊息；之後的 inspect 只在期限內盡量補，逾時或碰到上限就回部分結果並註明。
    """
    if not client.configured:
        return unavailable_view(STATE_NOT_CONFIGURED, "PSC_THALA_CONSUMER_SOCKET")
    snapshot: StatusSnapshot | None = None
    queue: tuple[DecisionItem, ...] | None = None
    details: dict[JobRef, JobDetail] = {}
    warnings: list[str] = []
    try:
        with client.session(deadline_seconds=deadline_seconds) as session:
            snapshot = session.status()
            queue = session.decision_queue()

            def near_deadline() -> bool:
                remaining = session.remaining()
                return remaining is not None and remaining < INSPECT_DEADLINE_MARGIN_SECONDS

            try:
                inspect_jobs(session, snapshot, details, max_inspects, near_deadline)
            except ThalaUnavailable:
                warnings.append("補查 job 細節時逾時，只顯示部分結果")
    except Exception as exc:  # noqa: BLE001
        if snapshot is None or queue is None:
            return view_for_error(exc)
    wanted = {
        ref
        for claim in snapshot.claims
        if claim.closure is None
        for ref in (*claim.running_jobs, *claim.pending_launch)
    }
    missing = len(wanted - set(details))
    if missing and not warnings:
        warnings.append(f"{missing} 個 job 沒有細節（查無、期限或上限），顯示 --")
    return build_jobs_view(snapshot, queue, details, now=now, warnings=tuple(warnings))


class ClaimEventTracker:
    """consumer handler：事件只當提示，標記哪些 claim 需要重新查詢（冪等）。

    結案與否只看 status 的 ``closure``（thala docs/monitor-consumer.md：consumer 應以
    closure 有無判斷是否結案），所以 ``claim_closed`` 事件和其他事件一樣只讓該 claim
    的 job 細節快取失效，不另存「已結案」提示，避免出現與 authority 不一致的第二來源。
    """

    def __init__(self) -> None:
        self.dirty_claims: set[str] = set()
        self.full_refresh = False

    def apply_snapshot(self, status: StatusSnapshot, queue: tuple[DecisionItem, ...]) -> None:
        self.full_refresh = True
        self.dirty_claims.update(claim.claim for claim in status.claims)

    def apply_event(self, event: Notification) -> None:
        if event.claim:
            self.dirty_claims.add(event.claim)
        elif event.kind == "runtime_instance_changed":
            self.full_refresh = True

    def take(self) -> tuple[set[str], bool]:
        dirty, full = self.dirty_claims, self.full_refresh
        self.dirty_claims, self.full_refresh = set(), False
        return dirty, full


class ThalaJobsPoller:
    def __init__(
        self,
        client: ThalaMonitorClient,
        *,
        store: CursorStoreLike | None = None,
        interval: float = DEFAULT_INTERVAL_SECONDS,
        max_inspects: int = DEFAULT_MAX_INSPECTS,
        clock: Callable[[], float] = time.time,
        thread_factory: Callable[..., threading.Thread] = threading.Thread,
    ) -> None:
        self.client = client
        self.interval = float(interval)
        self.max_inspects = max(0, int(max_inspects))
        self._clock = clock
        self._thread_factory = thread_factory
        self.tracker = ClaimEventTracker()
        self._store = store
        self._consumer: ThalaConsumer | None = None
        self._jobs: OrderedDict[JobRef, JobDetail] = OrderedDict()
        self._claim_of: dict[JobRef, str] = {}
        self._lock = threading.Lock()
        self._latest = JobsView(state=STATE_PENDING) if client.configured else unavailable_view(
            STATE_NOT_CONFIGURED, "PSC_THALA_CONSUMER_SOCKET"
        )
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_update: Callable[[JobsView], None] | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ThalaJobsPoller":
        return cls(ThalaMonitorClient.from_env(env), interval=interval_from_env(env))

    # -- 對 UI ---------------------------------------------------------------

    def latest(self) -> JobsView:
        with self._lock:
            return self._latest

    def start(self, on_update: Callable[[JobsView], None] | None = None) -> bool:
        """啟動背景執行緒；回傳是否有 poller 在跑。

        - 未設定 socket：不起執行緒，維持「未設定」。
        - 已有執行緒在跑：不起第二個。
        - 上一個執行緒已 stop 但還沒結束（卡在一次查詢的逾時內）：拒絕，避免兩個
          poller 並存；等它結束後再呼叫即可。
        """
        if not self.client.configured:
            return False
        thread = self._thread
        if thread is not None:
            if thread.is_alive():
                return not self._stop.is_set()
            self._thread = None
        self._on_update = on_update
        self._stop.clear()
        thread = self._thread_factory(target=self._run, name="thala-jobs-poller", daemon=True)
        self._thread = thread
        thread.start()
        return True

    def stop(self, timeout: float = 0.2) -> bool:
        """要求停止並最多等 ``timeout`` 秒（UI 執行緒呼叫時不長時間 join）；回傳執行緒是否已結束。

        停止後不再呼叫 on_update。執行緒還卡在查詢時保留 ``_thread``，它會在該次查詢
        逾時或回覆後自行結束；確認結束前 ``start()`` 不會再起第二個。
        """
        self._stop.set()
        self._on_update = None
        thread = self._thread
        if thread is None:
            return True
        if thread is not threading.current_thread():
            thread.join(max(timeout, 0.0))
        if thread.is_alive():
            return False
        self._thread = None
        return True

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            if self._stop.wait(self.interval):
                break

    # -- 輪詢 ----------------------------------------------------------------

    def _publish(self, view: JobsView) -> JobsView:
        with self._lock:
            self._latest = view
        callback = self._on_update
        if callback is not None and not self._stop.is_set():
            try:
                callback(view)
            except Exception:  # noqa: BLE001 - UI 通知失敗不影響輪詢
                pass
        return view

    def _ensure_consumer(self) -> ThalaConsumer:
        if self._consumer is None:
            store = self._store if self._store is not None else CursorStore(default_cursor_path())
            self._consumer = ThalaConsumer(store, self.tracker)
        return self._consumer

    def poll_once(self) -> JobsView:
        """同步跑一輪（背景執行緒與測試共用）；永不拋例外。"""
        if not self.client.configured:
            return self._publish(unavailable_view(STATE_NOT_CONFIGURED, "PSC_THALA_CONSUMER_SOCKET"))
        try:
            with self.client.session() as session:
                view = self._poll_session(session)
        except _Stopped:
            return self.latest()
        except Exception as exc:  # noqa: BLE001 - 背景執行緒不可死，也不可拖垮 UI
            if self._stop.is_set():
                return self.latest()
            view = view_for_error(exc)
        return self._publish(view)

    def _poll_session(self, session: MonitorSession) -> JobsView:
        result = self._ensure_consumer().sync(session)
        if self._stop.is_set():
            raise _Stopped()
        if result.snapshot is not None and result.queue is not None:
            snapshot, queue = result.snapshot, result.queue
        else:
            snapshot, queue = session.status(), session.decision_queue()
        dirty, full = self.tracker.take()
        self._invalidate(dirty, full)
        self._inspect_jobs(session, snapshot)
        note = f"{result.mode}:{result.reason}"
        return build_jobs_view(
            snapshot, queue, dict(self._jobs), now=self._clock(), sync_note=note, warnings=result.warnings
        )

    def _invalidate(self, dirty: set[str], full: bool) -> None:
        if full:
            # resync：stage／persona／agent_model 固定於 job attempt，但 state 可能變；
            # 保守地全部重查。
            self._jobs.clear()
            return
        if not dirty:
            return
        for ref in [ref for ref in self._jobs if self._claim_of.get(ref) in dirty]:
            self._jobs.pop(ref, None)

    def _inspect_jobs(self, session: MonitorSession, snapshot: StatusSnapshot) -> None:
        self._claim_of = inspect_jobs(session, snapshot, self._jobs, self.max_inspects, self._stop.is_set)
        if self._stop.is_set():
            raise _Stopped()
        while len(self._jobs) > JOB_CACHE_LIMIT:
            self._jobs.popitem(last=False)
