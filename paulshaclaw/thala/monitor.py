"""Thala monitor 協定 3 的唯讀 consumer client。

傳輸與框架取自 paulsha-thala（01cb9e28）：

- ``crates/thala-daemon/src/monitor/client.rs``：每個請求是一行 JSON
  ``{"protocol":3,"query":{...}}``，回覆也是一行 JSON；單行上限 4 MiB；
  client 逾時 5 秒。
- ``crates/thala-daemon/src/monitor/server.rs``：同一條連線可依序送多個請求；
  協定不符回 ``{"error":{"protocol_mismatch":{"supported":3}}}`` 後繼續讀下一行。
- ``crates/thala-daemon/src/monitor/unix.rs``（``serve_consumer``）：consumer
  入口是 0660、群組授權的 unix socket，與主 monitor 共用同一組唯讀查詢。
- ``crates/thala-domain/src/projection.rs``：``MonitorQuery``（以 ``query``
  為 tag 的 snake_case）、``MonitorReply``／``MonitorError``（外部 tag）。

consumer 只送查詢（status、decision_queue、next_step、inspect、events、
recent_closures、runtime_status、doctor、tables、table_rows），本模組沒有任何寫入請求。回覆一律寬鬆
解析：未知欄位與未知 enum 變體保留原值、不視為錯誤（M6 §5.3、paulshaclaw#393）。
"""
from __future__ import annotations

import json
import os
import socket
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterator, Mapping, Sequence

#: client 送出的最高協定版本（thala 要求完全相等；M6 以 3 為準）。
PROTOCOL = 3
#: client 認得的協定版本範圍；收到 ProtocolMismatch 時只在範圍內重送一次。
SUPPORTED_PROTOCOLS: tuple[int, ...] = (3,)
#: 單行 JSON 上限（client.rs／server.rs 的 MAX_JSON_LINE）。
MAX_JSON_LINE = 4 * 1024 * 1024
#: 回覆單行（含換行）超過上限。server.rs 的 write_reply 對 ``len + 1 > MAX_JSON_LINE``
#: 的回覆會改送 Malformed 並關閉連線，所以合法回覆含換行最多正好 MAX_JSON_LINE 位元組。
REPLY_TOO_LARGE = "thala monitor 回覆過大（超過 4 MiB 單行上限）"
#: 單一請求逾時秒數（client.rs 的 CLIENT_REQUEST_TIMEOUT）。
DEFAULT_TIMEOUT_SECONDS = 5.0
#: 一次送出的查詢數與總長度上限。全部送完才開始收：總長度要遠小於 socket 緩衝區（Linux 預設約 208 KiB），
#: 否則 thala 卡在寫回覆、不再讀請求時，這邊也會卡在寫入。
MAX_PIPELINE = 100
MAX_PIPELINE_BYTES = 64 * 1024
#: ``table_rows`` 每頁筆數，也是 thala 的上限。
ROWS_PER_PAGE = 100

#: consumer socket 路徑的設定（docs/runbook/monitor-consumer.md 的「consumer 使用的端點」）。
SOCKET_ENV = "PSC_THALA_CONSUMER_SOCKET"
#: 容器部署：host 端使用 ``${THALA_HOST_ROOT}/monitor-consumer/sock/monitor.sock``。
HOST_ROOT_ENV = "THALA_HOST_ROOT"
CONTAINER_CONSUMER_SOCKET = ("monitor-consumer", "sock", "monitor.sock")
#: 同 UID 直接部署的標準位置：``$XDG_RUNTIME_DIR/thala-default/consumer/monitor.sock``。
RUNTIME_DIR_ENV = "XDG_RUNTIME_DIR"
DIRECT_CONSUMER_SOCKET = ("thala-default", "consumer", "monitor.sock")


def _is_own_socket(path: str) -> bool:
    """path 本身（不跟隨 symlink）是 socket，且擁有者是目前的有效 UID。"""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISSOCK(info.st_mode) and info.st_uid == os.geteuid()


def resolve_socket_path(env: Mapping[str, str] | None = None) -> str | None:
    """consumer socket 路徑：``PSC_THALA_CONSUMER_SOCKET`` 優先，其次容器部署的
    ``${THALA_HOST_ROOT}/monitor-consumer/sock/monitor.sock``；都沒設時，用同 UID 直接部署
    的標準位置（該 socket 存在且屬於目前帳號才算），否則回 None（未設定）。

    其他直接部署（UID 模式 ``/run/thala-<instance>/consumer/monitor.sock``、自訂的 instance 或
    暫存根目錄）一律以 ``PSC_THALA_CONSUMER_SOCKET`` 明確指定，不猜。
    """
    source = os.environ if env is None else env
    explicit = (source.get(SOCKET_ENV) or "").strip()
    if explicit:
        return explicit
    host_root = (source.get(HOST_ROOT_ENV) or "").strip()
    if host_root:
        return os.path.join(host_root, *CONTAINER_CONSUMER_SOCKET)
    runtime_dir = (source.get(RUNTIME_DIR_ENV) or "").strip()
    if runtime_dir:
        standard = os.path.join(runtime_dir, *DIRECT_CONSUMER_SOCKET)
        if _is_own_socket(standard):
            return standard
    return None


# ---------------------------------------------------------------------------
# 錯誤
# ---------------------------------------------------------------------------


class ThalaMonitorError(Exception):
    """consumer client 的所有錯誤的基底。訊息不含任何憑證或 payload。"""


class ThalaUnavailable(ThalaMonitorError):
    """連不上、逾時、EOF、回覆超長或不是 JSON：面板顯示 degraded。"""


class ThalaNotConfigured(ThalaUnavailable):
    """沒有設定 consumer socket 路徑。"""


class IncompatibleProtocol(ThalaMonitorError):
    """thala 回報的協定版本不在 client 支援範圍內（或重送一次後仍不符）。"""

    def __init__(self, supported: int | None, attempted: int) -> None:
        self.supported = supported
        self.attempted = attempted
        super().__init__(
            f"thala monitor 協定不相容：client 送 {attempted}、thala 支援 {supported if supported is not None else '--'}"
        )


class UnexpectedReply(ThalaMonitorError):
    """回覆是合法 JSON，但種類不是本查詢預期的那一種。"""


class MonitorReplyError(ThalaMonitorError):
    """thala 回覆 ``{"error": ...}``；``code`` 是 MonitorError 的 snake_case 變體名。"""

    def __init__(self, code: str, payload: object = None) -> None:
        self.code = code
        self.payload = payload
        super().__init__(f"thala monitor error: {code}")


class CursorExpired(MonitorReplyError):
    def __init__(self, oldest: int, payload: object = None) -> None:
        self.oldest = oldest
        super().__init__("cursor_expired", payload)


class ProtocolMismatch(MonitorReplyError):
    def __init__(self, supported: int | None, payload: object = None) -> None:
        self.supported = supported
        super().__init__("protocol_mismatch", payload)


class NotFound(MonitorReplyError):
    def __init__(self, payload: object = None) -> None:
        super().__init__("not_found", payload)


class Malformed(MonitorReplyError):
    def __init__(self, payload: object = None) -> None:
        super().__init__("malformed", payload)


class TableQueryFailed(Malformed):
    """``tables``／``table_rows`` 回 ``malformed``：舊版 thala 不認得這兩個查詢，新版則是讀取失敗；回覆分不出來。"""


class ViewUnavailable(MonitorReplyError):
    def __init__(self, claim: str, reason: str, payload: object = None) -> None:
        self.claim = claim
        self.reason = reason
        super().__init__("view_unavailable", payload)


def _decode_error(payload: object) -> MonitorReplyError:
    variant, body = _variant(payload)
    if variant == "cursor_expired":
        oldest = _int(body.get("oldest") if isinstance(body, Mapping) else body)
        return CursorExpired(oldest if oldest is not None else 0, payload)
    if variant == "protocol_mismatch":
        supported = _int(body.get("supported") if isinstance(body, Mapping) else body)
        return ProtocolMismatch(supported, payload)
    if variant == "not_found":
        return NotFound(payload)
    if variant == "malformed":
        return Malformed(payload)
    if variant == "view_unavailable":
        body = body if isinstance(body, Mapping) else {}
        return ViewUnavailable(_str(body.get("claim")), _str(body.get("reason")), payload)
    # 未知錯誤變體：保留名稱，不當成協定錯誤。
    return MonitorReplyError(variant or "unknown", payload)


# ---------------------------------------------------------------------------
# 寬鬆解析的小工具
# ---------------------------------------------------------------------------


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _list(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _map(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _variant(value: object) -> tuple[str, Any]:
    """serde 外部 tag enum → (變體名, 內容)。unit 變體是字串；未知形狀回 ("", None)。"""
    if isinstance(value, str):
        return value, None
    if isinstance(value, Mapping) and len(value) == 1:
        key, body = next(iter(value.items()))
        if isinstance(key, str):
            return key, body
    return "", None


def _short(value: object, limit: int = 160) -> str:
    """把結構化值壓成一行短字串供顯示；不是判斷狀態的依據。"""
    if value is None:
        return ""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        except (TypeError, ValueError):
            text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# 回覆型別（只取 consumer 需要的欄位；raw 保留完整原文）
# ---------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class JobRef:
    job: str
    attempt: int

    @classmethod
    def parse(cls, value: object) -> "JobRef | None":
        data = _map(value)
        job = _opt_str(data.get("job"))
        attempt = _int(data.get("attempt"))
        if job is None or attempt is None:
            return None
        return cls(job=job, attempt=attempt)

    def to_wire(self) -> dict[str, object]:
        return {"job": self.job, "attempt": self.attempt}

    @property
    def label(self) -> str:
        return f"{self.job}#{self.attempt}"


@dataclass(frozen=True)
class RuntimeIdentity:
    """WP-C5：``db_identity``（同一個 DB 跨 daemon 重啟不變）與
    ``runtime_instance_id``（daemon 重啟或 boot epoch 改變時會變）。"""

    db_identity: str | None
    runtime_instance_id: str | None

    @property
    def complete(self) -> bool:
        return bool(self.db_identity) and bool(self.runtime_instance_id)


@dataclass(frozen=True)
class RuntimeSummary:
    identity: RuntimeIdentity
    open_claims: int | None
    live_jobs: int | None
    tick_unix: int | None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def parse(cls, value: object) -> "RuntimeSummary":
        data = _map(value)
        tick = _map(data.get("tick"))
        return cls(
            identity=RuntimeIdentity(
                db_identity=_opt_str(data.get("db_identity")),
                runtime_instance_id=_opt_str(data.get("runtime_instance_id")),
            ),
            open_claims=_int(tick.get("open_claims")),
            live_jobs=_int(tick.get("live_jobs")),
            tick_unix=_int(tick.get("tick_unix")),
            raw=data,
        )


@dataclass(frozen=True)
class ClosureInfo:
    """``closure``：``done``（含 DoneRecord）或 ``reject``（reason、decided_by）；
    未知變體保留名稱。CLI cancel 表示為 reject 且 decided_by 以 ``cancel-`` 開頭。"""

    kind: str
    reason: str = ""
    decided_by: str = ""
    merge_commit: str = ""

    @classmethod
    def parse(cls, value: object) -> "ClosureInfo | None":
        if value is None:
            return None
        variant, body = _variant(value)
        body = _map(body)
        return cls(
            kind=variant or "unknown",
            reason=_str(body.get("reason")),
            decided_by=_str(body.get("decided_by")),
            merge_commit=_str(body.get("merge_commit")),
        )

    @property
    def is_cancel(self) -> bool:
        return self.kind == "reject" and self.decided_by.startswith("cancel-")


@dataclass(frozen=True)
class ReasonTag:
    """結構化原因（BlockedReason／WaitingCondition）的變體名與內容。"""

    kind: str
    detail: str
    raw: object = field(default=None, compare=False, repr=False)

    @classmethod
    def parse(cls, value: object) -> "ReasonTag":
        variant, body = _variant(value)
        return cls(kind=variant or "unknown", detail=_short(body), raw=value)


@dataclass(frozen=True)
class ProjectionErrorInfo:
    code: str
    cause_code: str
    detail: str


@dataclass(frozen=True)
class LaunchRefusalInfo:
    job: JobRef
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class ClaimStatus:
    claim: str
    closed: bool
    view_stale: bool
    facts_seq: int | None
    derived_unix: int | None
    actions: tuple[str, ...]
    blocked_reasons: tuple[ReasonTag, ...]
    waiting_conditions: tuple[ReasonTag, ...]
    projection_errors: tuple[ProjectionErrorInfo, ...]
    running_jobs: tuple[JobRef, ...]
    pending_launch: tuple[JobRef, ...]
    launch_refusals: tuple[LaunchRefusalInfo, ...]
    pending_answers: int
    recent_answer_outcomes: tuple[str, ...]
    repo: str | None
    workflow_kind: str | None
    target_branch: str | None
    issue: str | None
    parent: str | None
    root: str | None
    lane: str | None
    closure: ClosureInfo | None
    closure_unix: int | None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def parse(cls, value: object) -> "ClaimStatus | None":
        data = _map(value)
        claim = _opt_str(data.get("claim"))
        if claim is None:
            return None
        rendered = _map(data.get("rendered"))
        refusals: list[LaunchRefusalInfo] = []
        for entry in _list(data.get("launch_refusals")):
            if not isinstance(entry, list) or len(entry) != 2:
                continue
            ref = JobRef.parse(entry[0])
            if ref is None:
                continue
            reasons = tuple(
                _variant(reason)[0] or "unknown" for reason in _list(entry[1])
            )
            refusals.append(LaunchRefusalInfo(job=ref, reasons=reasons))
        errors = tuple(
            ProjectionErrorInfo(
                code=_str(item.get("code")) or "unknown",
                cause_code=_str(item.get("cause_code")),
                detail=_str(item.get("detail")),
            )
            for item in (_map(entry) for entry in _list(rendered.get("projection_errors")))
        )
        return cls(
            claim=claim,
            closed=data.get("closed") is True,
            view_stale=data.get("view_stale") is True,
            facts_seq=_int(data.get("facts_seq")),
            derived_unix=_int(data.get("derived_unix")),
            actions=tuple(_str(action) for action in _list(rendered.get("actions"))),
            blocked_reasons=tuple(ReasonTag.parse(item) for item in _list(rendered.get("blocked_reasons"))),
            waiting_conditions=tuple(
                ReasonTag.parse(item) for item in _list(rendered.get("waiting_conditions"))
            ),
            projection_errors=errors,
            running_jobs=tuple(ref for ref in map(JobRef.parse, _list(data.get("running_jobs"))) if ref),
            pending_launch=tuple(ref for ref in map(JobRef.parse, _list(data.get("pending_launch"))) if ref),
            launch_refusals=tuple(refusals),
            pending_answers=max(_int(data.get("pending_answers")) or 0, 0),
            recent_answer_outcomes=tuple(_str(item) for item in _list(data.get("recent_answer_outcomes"))),
            repo=_opt_str(data.get("repo")),
            workflow_kind=_opt_str(data.get("workflow_kind")),
            target_branch=_opt_str(data.get("target_branch")),
            issue=_opt_str(data.get("issue")),
            parent=_opt_str(data.get("parent")),
            root=_opt_str(data.get("root")),
            lane=_opt_str(data.get("lane")),
            closure=ClosureInfo.parse(data.get("closure")),
            closure_unix=_int(data.get("closure_unix")),
            raw=data,
        )


@dataclass(frozen=True)
class StatusSnapshot:
    claims: tuple[ClaimStatus, ...]
    runtime: RuntimeSummary
    degraded: bool
    #: 收到這份回覆的時間（本機時鐘）；推導時間與 Core tick 的新舊以它計。
    received_unix: float | None = None

    @classmethod
    def parse(cls, value: object) -> "StatusSnapshot":
        data = _map(value)
        claims = tuple(
            claim for claim in map(ClaimStatus.parse, _list(data.get("claims"))) if claim is not None
        )
        return cls(
            claims=claims,
            runtime=RuntimeSummary.parse(data.get("runtime")),
            degraded=data.get("degraded") is True,
        )


@dataclass(frozen=True)
class DecisionItem:
    """decision queue 的一筆：``(ClaimId, Question)``。``kind`` 是 Question 變體名。"""

    claim: str
    kind: str
    detail: str
    raw: object = field(default=None, compare=False, repr=False)

    @classmethod
    def parse(cls, value: object) -> "DecisionItem | None":
        if not isinstance(value, list) or len(value) != 2:
            return None
        claim = _opt_str(value[0])
        if claim is None:
            return None
        variant, body = _variant(value[1])
        return cls(claim=claim, kind=variant or "unknown", detail=_short(body), raw=value[1])

    @property
    def blocked_reason(self) -> str:
        """``resolve_blocked`` 問題內含的 BlockedReason 變體名；其他問題回空字串。"""
        if self.kind != "resolve_blocked":
            return ""
        _, body = _variant(self.raw)
        return _variant(body)[0]

    @property
    def retry_exhausted(self) -> bool:
        return self.blocked_reason == "retry_exhausted"


@dataclass(frozen=True)
class Notification:
    cursor: int
    event_id: str
    claim: str | None
    kind: str
    facts_seq: int | None
    created_at_core: int | None
    job: JobRef | None

    @classmethod
    def parse(cls, value: object) -> "Notification | None":
        data = _map(value)
        cursor = _int(data.get("cursor"))
        if cursor is None:
            return None
        kind, _ = _variant(data.get("kind"))
        return cls(
            cursor=cursor,
            event_id=_str(data.get("event_id")),
            claim=_opt_str(data.get("claim")),
            kind=kind or "unknown",
            facts_seq=_int(data.get("facts_seq")),
            created_at_core=_int(data.get("created_at_core")),
            job=JobRef.parse(data.get("job")),
        )


@dataclass(frozen=True)
class EventsPage:
    events: tuple[Notification, ...]
    next: int


@dataclass(frozen=True)
class ClosureSummary:
    claim: str
    closure: ClosureInfo | None
    closure_unix: int | None
    closure_seq: int | None
    repo: str | None
    target_branch: str | None
    issue: str | None
    raw: Mapping[str, Any] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class ClosuresPage:
    closures: tuple[ClosureSummary, ...]
    next: tuple[int, int] | None


@dataclass(frozen=True)
class TableInfo:
    name: str
    rows: int
    columns: tuple[str, ...]


@dataclass(frozen=True)
class TableRow:
    rowid: int
    #: 欄名 → 值；NULL 與 ``omitted`` 的欄都是 None。
    values: Mapping[str, Any]
    #: 有值，但 thala 沒有傳回的欄。
    omitted: tuple[str, ...]


@dataclass(frozen=True)
class TablePage:
    rows: tuple[TableRow, ...]
    #: 還有更舊的列時，下一頁的 ``before``。
    next: int | None

    @classmethod
    def parse(cls, value: object) -> "TablePage":
        body = _map(value)
        columns = [_str(name) for name in _list(body.get("columns"))]
        rows = tuple(
            TableRow(
                rowid=row["rowid"],
                values=dict(zip(columns, _list(row.get("values")))),
                omitted=tuple(_str(name) for name in _list(row.get("omitted"))),
            )
            for row in map(_map, _list(body.get("rows")))
            if _int(row.get("rowid")) is not None
        )
        return cls(rows=rows, next=_int(body.get("next")))


@dataclass(frozen=True)
class JobDetail:
    ref: JobRef
    stage: str | None
    persona: str | None
    agent_model: str | None
    state: str | None
    current: bool | None
    terminal_unix: int | None

    @classmethod
    def parse(cls, ref: JobRef, value: object) -> "JobDetail":
        variant, body = _variant(value)
        body = _map(body) if variant == "job" else {}
        job = _map(body.get("job"))
        agent = _map(job.get("agent_model"))
        harness = _opt_str(agent.get("harness"))
        model = _opt_str(agent.get("model"))
        agent_model = "/".join(part for part in (harness, model) if part) or None
        persona, _ = _variant(job.get("persona"))
        state, _ = _variant(job.get("state"))
        current = job.get("current")
        return cls(
            ref=JobRef.parse(job.get("ref")) or ref,
            stage=_opt_str(job.get("stage")),
            persona=persona or None,
            agent_model=agent_model,
            state=state or None,
            current=current if isinstance(current, bool) else None,
            terminal_unix=_int(body.get("terminal_unix")),
        )


# ---------------------------------------------------------------------------
# 連線與 session
# ---------------------------------------------------------------------------


ConnectFn = Callable[[str, float], socket.socket]


def _connect_unix(path: str, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(max(timeout, 0.001))
    try:
        sock.connect(path)
    except BaseException:
        sock.close()
        raise
    return sock


class MonitorSession:
    """一條 consumer 連線上的一系列查詢（server 依序回覆，同一條連線可多次請求）。"""

    def __init__(
        self,
        sock: socket.socket,
        *,
        timeout: float,
        protocol: int,
        supported_protocols: tuple[int, ...],
        clock: Callable[[], float] = time.monotonic,
        deadline: float | None = None,
    ) -> None:
        self._sock = sock
        self._timeout = timeout
        #: 整個 session 的期限（clock 的絕對時間）；每個請求的期限不超過它。
        self.deadline = deadline
        self._buffer = bytearray()
        self._broken = False
        self._clock = clock
        self.protocol = protocol
        self.supported_protocols = supported_protocols
        self.requests_sent = 0

    # -- 低階框架 -------------------------------------------------------------

    def _send_line(self, payload: bytes, deadline: float) -> None:
        view = memoryview(payload)
        while view:
            self._sock.settimeout(self._remaining(deadline))
            sent = self._sock.send(view)
            if sent <= 0:
                raise ThalaUnavailable("thala monitor 連線寫入中斷")
            view = view[sent:]

    def _read_line(self, deadline: float) -> bytes:
        while True:
            newline = self._buffer.find(b"\n")
            if newline >= 0:
                line = bytes(self._buffer[: newline + 1])
                del self._buffer[: newline + 1]
                if len(line) > MAX_JSON_LINE:
                    raise ThalaUnavailable(REPLY_TOO_LARGE)
                return line
            if len(self._buffer) >= MAX_JSON_LINE:
                # 已收滿上限仍無換行：含換行必定超過上限，不必等到逾時。
                raise ThalaUnavailable(REPLY_TOO_LARGE)
            self._sock.settimeout(self._remaining(deadline))
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ThalaUnavailable(
                    "thala monitor 在回覆中途關閉連線" if self._buffer else "thala monitor 未回覆即關閉連線"
                )
            self._buffer.extend(chunk)

    def _remaining(self, deadline: float) -> float:
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise socket.timeout("thala monitor request deadline")
        return remaining

    def limit_remaining(self, seconds: float) -> None:
        """從現在起，這條連線之後的所有請求合計最多 ``seconds`` 秒。"""
        self.deadline = self._clock() + seconds

    def remaining(self) -> float | None:
        """距離 session 整體期限還有幾秒；沒有整體期限回 None。"""
        if self.deadline is None:
            return None
        return self.deadline - self._clock()

    @staticmethod
    def _encode(query: Mapping[str, object], protocol: int) -> bytes:
        request = {"protocol": protocol, "query": dict(query)}
        payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        if len(payload) > MAX_JSON_LINE:
            raise ThalaMonitorError("monitor request exceeds 4 MiB")
        return payload

    def _exchange(self, payloads: Sequence[bytes]) -> list[object]:
        deadline = self._clock() + self._timeout
        if self.deadline is not None:
            deadline = min(deadline, self.deadline)
        try:
            self._send_line(b"".join(payloads), deadline)
            self.requests_sent += len(payloads)
            lines = [self._read_line(deadline) for _ in payloads]
        except ThalaUnavailable:
            self._broken = True
            raise
        except socket.timeout as exc:
            self._broken = True
            raise ThalaUnavailable("thala monitor 查詢逾時") from exc
        except OSError as exc:
            self._broken = True
            raise ThalaUnavailable(f"thala monitor 連線錯誤：{exc.__class__.__name__}") from exc
        try:
            return [json.loads(line.decode("utf-8")) for line in lines]
        except (UnicodeDecodeError, ValueError) as exc:
            self._broken = True
            raise ThalaUnavailable("thala monitor 回覆不是 JSON") from exc

    def request(self, query: Mapping[str, object], expect: str) -> object:
        """送一個查詢，回傳 ``expect`` 變體的內容；``error`` 回覆轉成例外。

        協定協商（paulshaclaw#393）：thala 要求 protocol 完全相等。收到
        ``ProtocolMismatch{supported}`` 時，若 supported 在本 client 的支援範圍內
        且不同於這次送的版本，就以該版本重送一次；否則回報不相容。
        """
        if self._broken:
            raise ThalaUnavailable("thala monitor 連線已中斷")
        attempted = self.protocol
        (reply,) = self._exchange([self._encode(query, attempted)])
        kind, body = self._split(reply)
        if kind == "error":
            error = _decode_error(body)
            if isinstance(error, ProtocolMismatch):
                supported = error.supported
                if supported is None or supported not in self.supported_protocols or supported == attempted:
                    raise IncompatibleProtocol(supported, attempted)
                self.protocol = supported
                (reply,) = self._exchange([self._encode(query, supported)])
                kind, body = self._split(reply)
                if kind == "error":
                    retry_error = _decode_error(body)
                    if isinstance(retry_error, ProtocolMismatch):
                        raise IncompatibleProtocol(retry_error.supported, supported)
                    raise retry_error
            else:
                raise error
        if kind != expect:
            raise UnexpectedReply(f"thala monitor 回覆種類 {kind or '--'}，預期 {expect}")
        return body

    def request_all(self, queries: Sequence[Mapping[str, object]], expect: str) -> list[object]:
        """一次送出多個查詢，再依序收回覆；失敗的查詢以例外物件放在原位，不影響其他查詢。

        server 沒有待讀的請求時會睡 10 毫秒再看（server.rs 的 ``IO_POLL_INTERVAL``），所以逐一往返時每個
        查詢至少要 10 毫秒；事先送到的請求則會接著處理（實測 30 個查詢由 307 毫秒降為 5 毫秒）。
        """
        if self._broken:
            raise ThalaUnavailable("thala monitor 連線已中斷")
        batches: list[list[bytes]] = [[]]
        for payload in (self._encode(query, self.protocol) for query in queries):
            batch = batches[-1]
            if len(batch) == MAX_PIPELINE or (batch and sum(map(len, batch)) + len(payload) > MAX_PIPELINE_BYTES):
                batches.append(batch := [])
            batch.append(payload)
        results: list[object] = []
        for batch in filter(None, batches):
            for kind, body in map(self._split, self._exchange(batch)):
                if kind == "error":
                    results.append(_decode_error(body))
                elif kind != expect:
                    results.append(UnexpectedReply(f"thala monitor 回覆種類 {kind or '--'}，預期 {expect}"))
                else:
                    results.append(body)
        return results

    @staticmethod
    def _split(reply: object) -> tuple[str, object]:
        if isinstance(reply, Mapping):
            if "error" in reply:
                return "error", reply.get("error")
            if len(reply) == 1:
                key, body = next(iter(reply.items()))
                return (key if isinstance(key, str) else ""), body
            # 多個 key（未來 additive 包裝）：取第一個認得的回覆種類。
            for key in _REPLY_KINDS:
                if key in reply:
                    return key, reply[key]
        return "", None

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass

    # -- 唯讀查詢 -------------------------------------------------------------

    def runtime_status(self) -> RuntimeSummary:
        return RuntimeSummary.parse(self.request({"query": "runtime_status"}, "runtime_status"))

    def doctor(self) -> Mapping[str, Any]:
        """診斷原文。monitor 只查 DB 與 daemon 檔案，內容比 Thala 自己的 ``doctor`` 指令少。"""
        return _map(self.request({"query": "doctor"}, "doctor"))

    def status(self, claim: str | None = None) -> StatusSnapshot:
        snapshot = StatusSnapshot.parse(self.request({"query": "status", "claim": claim}, "status"))
        return replace(snapshot, received_unix=time.time())

    def decision_queue(self) -> tuple[DecisionItem, ...]:
        body = self.request({"query": "decision_queue"}, "decision_queue")
        return tuple(item for item in map(DecisionItem.parse, _list(body)) if item is not None)

    def next_step(self, claim: str) -> Mapping[str, Any]:
        return _map(self.request({"query": "next_step", "claim": claim}, "next_step"))

    def inspect(self, claim: str, job: JobRef) -> Mapping[str, Any]:
        """一個 job attempt 的完整原文 ``{"job": {...}}``；含輸出 payload，可能很大，不要快取。"""
        return _map(
            self.request({"query": "inspect", "claim": claim, "target": {"job": job.to_wire()}}, "inspect")
        )

    def inspect_job(self, claim: str, job: JobRef) -> JobDetail:
        return JobDetail.parse(job, self.inspect(claim, job))

    def events(self, after: int, limit: int) -> EventsPage:
        body = _map(self.request({"query": "events", "after": int(after), "limit": int(limit)}, "events"))
        events = tuple(
            event for event in map(Notification.parse, _list(body.get("events"))) if event is not None
        )
        next_cursor = _int(body.get("next"))
        if next_cursor is None:
            next_cursor = events[-1].cursor if events else int(after)
        return EventsPage(events=events, next=next_cursor)

    def recent_closures(self, limit: int, before: tuple[int, int] | None = None) -> ClosuresPage:
        query: dict[str, object] = {"query": "recent_closures", "limit": int(limit), "before": None}
        if before is not None:
            query["before"] = {"closure_unix": int(before[0]), "closure_seq": int(before[1])}
        body = _map(self.request(query, "recent_closures"))
        closures: list[ClosureSummary] = []
        for item in _list(body.get("closures")):
            data = _map(item)
            claim = _opt_str(data.get("claim"))
            if claim is None:
                continue
            closures.append(
                ClosureSummary(
                    claim=claim,
                    closure=ClosureInfo.parse(data.get("closure")),
                    closure_unix=_int(data.get("closure_unix")),
                    closure_seq=_int(data.get("closure_seq")),
                    repo=_opt_str(data.get("repo")),
                    target_branch=_opt_str(data.get("target_branch")),
                    issue=_opt_str(data.get("issue")),
                    raw=data,
                )
            )
        next_page = _map(body.get("next"))
        next_unix, next_seq = _int(next_page.get("closure_unix")), _int(next_page.get("closure_seq"))
        return ClosuresPage(
            closures=tuple(closures),
            next=(next_unix, next_seq) if next_unix is not None and next_seq is not None else None,
        )

    def tables(self) -> tuple[TableInfo, ...]:
        """所有資料表的欄名與筆數。表名與欄名是 thala 的內部 schema，會隨版本改變。"""
        try:
            body = self.request({"query": "tables"}, "tables")
        except Malformed as exc:
            raise TableQueryFailed(exc.payload) from exc
        return tuple(
            TableInfo(_str(item.get("name")), _int(item.get("rows")) or 0, tuple(map(_str, _list(item.get("columns")))))
            for item in map(_map, _list(body))
        )

    def table_rows(
        self, wanted: Sequence[tuple[str, Mapping[str, object]]], before: int | None = None, limit: int = ROWS_PER_PAGE
    ) -> list["TablePage | ThalaMonitorError"]:
        """每個 ``(表名, 條件)`` 一頁，新到舊；各欄條件要全部符合，None 比對 NULL。查詢失敗的以例外物件放在原位。"""
        queries = [
            {"query": "table_rows", "table": table, "filter": dict(condition), "before": before, "limit": limit}
            for table, condition in wanted
        ]
        return [
            TableQueryFailed(reply.payload)
            if isinstance(reply, Malformed)
            else reply
            if isinstance(reply, ThalaMonitorError)
            else TablePage.parse(reply)
            for reply in self.request_all(queries, "table_rows")
        ]


_REPLY_KINDS = (
    "status",
    "inspect",
    "next_step",
    "decision_queue",
    "workflow_progress",
    "events",
    "recent_closures",
    "event",
    "runtime_status",
    "doctor",
    "tables",
    "table_rows",
)


class ThalaMonitorClient:
    """consumer socket 的 client：每個 ``session()`` 開一條連線，可連續查詢。"""

    def __init__(
        self,
        socket_path: str | None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        supported_protocols: tuple[int, ...] = SUPPORTED_PROTOCOLS,
        connect: ConnectFn | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not supported_protocols:
            raise ValueError("supported_protocols 不可為空")
        self.socket_path = socket_path
        self.timeout = float(timeout)
        self.supported_protocols = tuple(sorted(set(supported_protocols)))
        # 用兩版都認得的查詢送出最高版本（#393）；協商結果在 client 內沿用。
        self.protocol = max(self.supported_protocols)
        self._connect = connect or _connect_unix
        self._clock = clock

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, **kwargs: Any) -> "ThalaMonitorClient":
        return cls(resolve_socket_path(env), **kwargs)

    @property
    def configured(self) -> bool:
        return bool(self.socket_path)

    @contextmanager
    def session(self, deadline_seconds: float | None = None) -> Iterator[MonitorSession]:
        """開一條連線；``deadline_seconds`` 限制整個 session（連線＋所有請求）的總時間。"""
        if not self.socket_path:
            raise ThalaNotConfigured(f"未設定 thala consumer socket（{SOCKET_ENV}）")
        deadline = None if deadline_seconds is None else self._clock() + max(float(deadline_seconds), 0.0)
        connect_timeout = self.timeout if deadline is None else min(self.timeout, max(deadline - self._clock(), 0.001))
        try:
            sock = self._connect(self.socket_path, connect_timeout)
        except socket.timeout as exc:
            raise ThalaUnavailable("連線 thala consumer socket 逾時") from exc
        except FileNotFoundError as exc:
            raise ThalaUnavailable("thala consumer socket 不存在") from exc
        except PermissionError as exc:
            raise ThalaUnavailable("沒有權限連線 thala consumer socket（確認 consumer 群組）") from exc
        except OSError as exc:
            raise ThalaUnavailable(f"無法連線 thala consumer socket：{exc.__class__.__name__}") from exc
        session = MonitorSession(
            sock,
            timeout=self.timeout,
            protocol=self.protocol,
            supported_protocols=self.supported_protocols,
            clock=self._clock,
            deadline=deadline,
        )
        try:
            yield session
        finally:
            self.protocol = session.protocol
            session.close()

    # 單次查詢的便利方法（各自一條連線）。
    def runtime_status(self) -> RuntimeSummary:
        with self.session() as session:
            return session.runtime_status()

    def status(self, claim: str | None = None) -> StatusSnapshot:
        with self.session() as session:
            return session.status(claim)

    def decision_queue(self) -> tuple[DecisionItem, ...]:
        with self.session() as session:
            return session.decision_queue()
