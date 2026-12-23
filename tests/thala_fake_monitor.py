"""測試用假 thala consumer socket（monitor 協定 3）。

只模擬 paulsha-thala ``monitor/server.rs`` 的線上行為：一行 JSON 請求、一行
JSON 回覆、同一條連線可連續查詢、協定不符回 ``protocol_mismatch`` 後繼續。
``events`` 的 retention 判斷照 ``thala-store/src/facts.rs::events_after``。
所有識別碼都是合成值（#393：fixture 不放真實 claim／job／runtime 識別碼）。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable


def claim_status(claim: str, **overrides: Any) -> dict[str, Any]:
    """ClaimStatusView 的最小合成值。"""
    base: dict[str, Any] = {
        "claim": claim,
        "closed": False,
        "rendered": {"actions": [], "action_attempts": []},
        "facts_seq": 10,
        "view_stale": False,
        "derived_unix": 1_000,
        "running_jobs": [],
        "pending_launch": [],
        "launch_refusals": [],
        "pending_answers": 0,
        "recent_answer_outcomes": [],
    }
    base.update(overrides)
    return base


def runtime_view(
    *,
    runtime_instance_id: str | None = "rt-a",
    db_identity: str | None = "db-a",
    open_claims: int | None = None,
    tick_unix: int | None = None,
) -> dict[str, Any]:
    """``open_claims`` 有值才帶 tick；``tick_unix`` 預設為現在（Core 正常運作）。"""
    view: dict[str, Any] = {
        "runtime_instance_id": runtime_instance_id,
        "isolation": None,
        "agents": [],
        "skills": None,
        "tick": None,
    }
    if db_identity is not None:
        view["db_identity"] = db_identity
    if open_claims is not None:
        view["tick"] = {
            "last_tick_ms": 1,
            "slowest_claim_ms": 1,
            "open_claims": open_claims,
            "live_jobs": 0,
            "live_worktrees": 0,
            "tick_unix": int(time.time()) if tick_unix is None else tick_unix,
        }
    return view


def doctor_view(**overrides: Any) -> dict[str, Any]:
    """DoctorView 的最小合成值；前兩項在 monitor 的回覆裡固定是 0（只有 Thala 的 CLI 會計算）。"""
    base: dict[str, Any] = {
        "orphan_worktrees": 0,
        "residual_local_branches": 0,
        "temporary_refs": 0,
        "candidate_refs": 0,
        "entries": [],
    }
    base.update(overrides)
    return base


def closure_view(claim: str, seq: int, **overrides: Any) -> dict[str, Any]:
    """``recent_closures`` 一筆（ClosureView）的合成值；預設為 done。"""
    base: dict[str, Any] = {
        "claim": claim,
        "closure": {
            "done": {
                "ship_candidate": f"ship-{seq}",
                "merge_operation": f"op-{seq}",
                "merge_commit": f"{seq:040x}",
                "closing_operations": [],
            }
        },
        "closure_unix": 1_700_000_000 + seq,
        "closure_seq": seq,
        "repo": "owner/repo-a",
        "target_branch": "main",
        "issue": None,
        "parent": None,
        "root": claim,
    }
    base.update(overrides)
    return base


def notification(cursor: int, kind: str = "next_step_changed", claim: str | None = "claim-a") -> dict[str, Any]:
    return {
        "cursor": cursor,
        "event_id": f"evt-{cursor:04d}",
        "claim": claim,
        "kind": kind,
        "facts_seq": cursor,
        "created_at_core": 1_000 + cursor,
    }


#: 有值但 ``table_rows`` 不傳回的儲存格（BLOB、過大的文字、不公開的欄位）。
OMITTED = object()


def table(columns: str, *rows: tuple[Any, ...]) -> dict[str, Any]:
    """一張合成的資料表：欄名以空白分隔；列由舊到新，rowid 從 1 起。"""
    return {"columns": columns.split(), "rows": list(rows)}


@dataclass
class FakeMonitorState:
    protocol: int = 3
    runtime: dict[str, Any] = field(default_factory=runtime_view)
    claims: list[dict[str, Any]] = field(default_factory=list)
    queue: list[list[Any]] = field(default_factory=list)
    #: notification_seq → record；sqlite_sequence 高水位另記（刪除不會降）。
    notifications: dict[int, dict[str, Any]] = field(default_factory=dict)
    high_water: int = 0
    jobs: dict[tuple[str, str, int], dict[str, Any]] = field(default_factory=dict)
    #: ClosureView 清單（順序不拘；回覆時照 server 的規則排序與分頁）。
    closures: list[dict[str, Any]] = field(default_factory=list)
    #: claim → 該 claim 的 view 裡的詢問與進度（``next_step``）；詢問沒指定時取自 ``queue``。
    #: 真實的 view 在結案後仍留著舊詢問，decision queue 則不列。
    questions: dict[str, list[Any]] = field(default_factory=dict)
    progress: dict[str, Any] = field(default_factory=dict)
    doctor: dict[str, Any] = field(default_factory=doctor_view)
    degraded: bool = False
    #: 表名 → ``table(...)``；None 表示還不認得 ``tables``／``table_rows`` 的 Thala。
    tables: dict[str, dict[str, Any]] | None = None

    def add_notification(self, kind: str = "next_step_changed", claim: str | None = "claim-a") -> int:
        self.high_water += 1
        self.notifications[self.high_water] = notification(self.high_water, kind, claim)
        return self.high_water

    def prune_before(self, seq: int) -> None:
        for key in [key for key in self.notifications if key < seq]:
            del self.notifications[key]

    def events_after(self, after: int, limit: int) -> dict[str, Any]:
        oldest = min(self.notifications) if self.notifications else None
        if after > self.high_water:
            return {"error": {"cursor_expired": {"oldest": oldest if oldest is not None else self.high_water + 1}}}
        if oldest is not None:
            if after < oldest - 1:
                return {"error": {"cursor_expired": {"oldest": oldest}}}
        elif after < self.high_water:
            return {"error": {"cursor_expired": {"oldest": self.high_water + 1}}}
        events = [self.notifications[key] for key in sorted(self.notifications) if key > after][: max(limit, 0)]
        return {"events": {"events": events, "next": events[-1]["cursor"] if events else after}}

    def recent_closures(self, limit: int, before: dict[str, int] | None) -> dict[str, Any]:
        """照 server.rs 的 ``bounded_recent_closures``：新到舊、每頁最多 100 筆，還有下一頁才帶 ``next``。"""

        def position(row: dict[str, Any]) -> tuple[int, int]:
            return (row["closure_unix"] or 0, row["closure_seq"])

        rows = sorted(self.closures, key=position, reverse=True)
        if before is not None:
            rows = [row for row in rows if position(row) < (before["closure_unix"], before["closure_seq"])]
        page = rows[: min(limit, 100)]
        body: dict[str, Any] = {"closures": page}
        if page and len(rows) > len(page):
            body["next"] = dict(zip(("closure_unix", "closure_seq"), position(page[-1])))
        return {"recent_closures": body}

    def table_rows(self, query: dict[str, Any]) -> dict[str, Any]:
        """照 server 的 ``table_rows.rs``：rowid 由大到小、每頁最多 100 列，還有更舊的才帶 ``next``。"""
        found = (self.tables or {}).get(query["table"])
        condition, before = query.get("filter") or {}, query.get("before")
        if found is None or not set(condition) <= set(found["columns"]):
            return {"error": "not_found"}
        if not {type(value) for value in condition.values()} <= {str, int, type(None)}:
            return {"error": "malformed"}
        rows = []
        for rowid, values in reversed(list(enumerate(found["rows"], 1))):
            cells = dict(zip(found["columns"], values))
            if (before is None or rowid < before) and all(cells[key] == value for key, value in condition.items()):
                row: dict[str, Any] = {"rowid": rowid, "values": [None if cell is OMITTED else cell for cell in values]}
                omitted = [key for key, cell in cells.items() if cell is OMITTED]
                rows.append({**row, "omitted": omitted} if omitted else row)
        page = rows[: min(query["limit"], 100)]
        body = {"table": query["table"], "columns": found["columns"], "rows": page}
        if page and len(rows) > len(page):
            body["next"] = page[-1]["rowid"]
        return {"table_rows": body}

    def next_step(self, claim: str) -> dict[str, Any]:
        """DerivedViewRecord：與 status 同一份 view，另帶詢問與進度。"""
        shared = (
            "claim", "facts_seq", "rendered", "closed", "derived_unix",
            "repo", "workflow_identity", "workflow_kind", "target_branch", "issue", "parent", "root",
        )  # fmt: skip
        for status in self.claims:
            if status.get("claim") == claim:
                view = {key: status[key] for key in shared if key in status}
                asked = [question for asker, question in self.queue if asker == claim]
                view["questions"] = self.questions.get(claim, asked)
                view["progress"] = self.progress.get(claim, {"criteria": {"satisfied": 0, "total": 1}})
                return {"next_step": view}
        return {"error": "not_found"}


class FakeMonitorServer:
    """在暫存目錄的 unix socket 上服務；``requests`` 記錄收到的每個請求。"""

    def __init__(self, state: FakeMonitorState | None = None) -> None:
        self.state = state or FakeMonitorState()
        self.requests: list[dict[str, Any]] = []
        self.connections = 0
        #: 依查詢名稱覆寫回覆（回傳 dict＝回覆；回傳 "eof"＝不回覆直接斷線；"hang"＝不回覆）。
        self.overrides: dict[str, Callable[[dict[str, Any]], Any]] = {}
        #: 依序指定每個請求時 server 支援的協定版本（用完後沿用 state.protocol）。
        self.protocol_script: list[int] = []
        self._dir = tempfile.mkdtemp(prefix="thala-fake-")
        self.path = os.path.join(self._dir, "monitor.sock")
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(self.path)
        self._sock.listen(8)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> "FakeMonitorServer":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2)
        shutil.rmtree(self._dir, ignore_errors=True)

    def queries(self, name: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = [request.get("query", {}) for request in self.requests]
        return [query for query in items if name is None or query.get("query") == name]

    def _serve(self) -> None:
        self._sock.settimeout(0.05)
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except (socket.timeout, OSError):
                continue
            with self._lock:
                self.connections += 1
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5)
        buffer = b""
        try:
            while not self._stop.is_set():
                while b"\n" not in buffer:
                    chunk = conn.recv(65536)
                    if not chunk:
                        return
                    buffer += chunk
                line, _, buffer = buffer.partition(b"\n")
                try:
                    request = json.loads(line)
                except ValueError:
                    conn.sendall(b'{"error":"malformed"}\n')
                    continue
                with self._lock:
                    self.requests.append(request)
                    if self.protocol_script:
                        self.state.protocol = self.protocol_script.pop(0)
                if request.get("protocol") != self.state.protocol:
                    reply: Any = {"error": {"protocol_mismatch": {"supported": self.state.protocol}}}
                else:
                    reply = self._reply(request.get("query") or {})
                if reply == "eof":
                    return
                if reply == "hang":
                    self._stop.wait(10)
                    return
                if isinstance(reply, bytes):
                    conn.sendall(reply)
                    continue
                conn.sendall(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
        except OSError:
            return
        finally:
            conn.close()

    def _reply(self, query: dict[str, Any]) -> Any:
        name = query.get("query")
        override = self.overrides.get(str(name))
        if override is not None:
            return override(query)
        state = self.state
        if name == "runtime_status":
            return {"runtime_status": state.runtime}
        if name == "doctor":
            return {"doctor": state.doctor}
        if name == "status":
            claims = state.claims
            if query.get("claim"):
                claims = [claim for claim in claims if claim.get("claim") == query["claim"]]
                if not claims:
                    return {"error": "not_found"}
            return {"status": {"claims": claims, "runtime": state.runtime, "degraded": state.degraded}}
        if name == "decision_queue":
            return {"decision_queue": state.queue}
        if name == "events":
            return state.events_after(int(query.get("after", 0)), int(query.get("limit", 0)))
        if name == "inspect":
            target = (query.get("target") or {}).get("job") or {}
            key = (query.get("claim"), target.get("job"), target.get("attempt"))
            job = state.jobs.get(key)
            if job is None:
                return {"error": "not_found"}
            return {"inspect": {"job": job}}
        if name == "recent_closures":
            return state.recent_closures(int(query.get("limit", 0)), query.get("before"))
        if name == "next_step":
            return state.next_step(query.get("claim"))
        if name == "tables" and state.tables is not None:
            return {
                "tables": [
                    {"name": key, "rows": len(item["rows"]), "columns": item["columns"]}
                    for key, item in sorted(state.tables.items())
                ]
            }
        if name == "table_rows" and state.tables is not None:
            return state.table_rows(query)
        return {"error": "malformed"}


def job_inspect(claim: str, job: str, attempt: int, *, stage: str, persona: str, harness: str, model: str) -> dict[str, Any]:
    """InspectView::Job 的合成內容（含 thala 會帶、consumer 不用的欄位）。"""
    return {
        "job": {
            "ref": {"job": job, "attempt": attempt},
            "claim": claim,
            "stage": stage,
            "persona": persona,
            "agent_model": {"harness": harness, "model": model},
            "shell": "bash",
            "stage_contract_digest": "0" * 64,
            "input": {},
            "reservation": "res-x",
            "generation": 1,
            "state": {"launched": {"opaque": True}},
            "last_runtime_envelope": None,
            "current": True,
        },
        "runtime": None,
        "results": [],
    }


def jobs_view_from(
    claims: list[dict[str, Any]],
    queue: list[list[Any]] | None = None,
    *,
    details: dict | None = None,
    runtime: dict[str, Any] | None = None,
    now: float = 2_000,
):
    """以合成的 monitor 回覆建出 ``JobsView``（cockpit／bot 渲染測試用）。"""
    from paulshaclaw.thala.monitor import DecisionItem, StatusSnapshot
    from paulshaclaw.thala.view import build_jobs_view

    snapshot = StatusSnapshot.parse({"claims": claims, "runtime": runtime or runtime_view(), "degraded": False})
    items = tuple(item for item in map(DecisionItem.parse, queue or []) if item is not None)
    return build_jobs_view(snapshot, items, details or {}, now=now)


class StaticJobsPoller:
    """cockpit 測試用：固定回傳一個 ``JobsView``，不起執行緒、不連 socket。"""

    def __init__(self, view=None) -> None:
        from paulshaclaw.thala.monitor import ThalaMonitorClient
        from paulshaclaw.thala.view import STATE_NOT_CONFIGURED, JobsView

        #: Thala 瀏覽器（``m``）用的 client；需要查詢的測試換成接假 server 的。
        self.client = ThalaMonitorClient(None)
        self.view = view if view is not None else JobsView(state=STATE_NOT_CONFIGURED, reason="test")
        self.started = 0
        self.stopped = 0
        self.on_update = None

    def latest(self):
        return self.view

    def start(self, on_update=None) -> bool:
        self.started += 1
        self.on_update = on_update
        return False

    def stop(self, timeout: float = 0.2) -> bool:
        self.stopped += 1
        return True

    def publish(self, view) -> None:
        self.view = view
        if self.on_update is not None:
            self.on_update(view)
