"""以 claim 為中心的 JOBS 顯示模型（paulshaclaw#393；cockpit 與 bot 共用）。

只用 thala monitor 的結構化欄位決定標記；受阻與等待原因只原樣顯示 thala 給的
中文字串，不拿字串判斷狀態（字串可能為空）。thala 沒給的欄位顯示 ``--``。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Mapping

from paulshaclaw.thala.monitor import (
    ClaimStatus,
    DecisionItem,
    JobDetail,
    JobRef,
    RuntimeIdentity,
    StatusSnapshot,
)

MISSING = "--"

# 多標記：可同時成立、互不覆蓋（#393）。
MARK_AWAITING_ANSWER = "待主 agent 回答"
MARK_RUNNING = "執行中"
MARK_PENDING_LAUNCH = "等待啟動"
MARK_LAUNCH_REFUSED = "啟動受阻"
MARK_LAUNCH_REFUSED_HISTORY = "啟動受阻（歷史 attempt）"
MARK_ANSWER_PENDING = "回答待處理"
#: 重試已達上限：按 decide 解不開，需 cancel 或調整授權（#393；thala next_step.rs 的 RetryExhausted 註解）。
MARK_NEEDS_CANCEL = "需 cancel 或調整授權"
MARK_VIEW_STALE = "view 落後"
MARK_PROJECTION_ERROR = "投影錯誤"

#: 面板狀態。
STATE_OK = "ok"
STATE_PENDING = "pending"
STATE_NOT_CONFIGURED = "not_configured"
STATE_UNAVAILABLE = "unavailable"
STATE_INCOMPATIBLE = "incompatible"
STATE_DEGRADED = "degraded"


@dataclass(frozen=True)
class JobLine:
    ref: JobRef
    role: str  # "running" | "pending" | "refused"
    stage: str = MISSING
    persona: str = MISSING
    agent_model: str = MISSING
    refusals: tuple[str, ...] = ()
    current: bool = True

    @property
    def role_label(self) -> str:
        if self.role == "running":
            return MARK_RUNNING
        if self.role == "pending":
            return MARK_PENDING_LAUNCH
        return MARK_LAUNCH_REFUSED if self.current else MARK_LAUNCH_REFUSED_HISTORY


@dataclass(frozen=True)
class ClaimView:
    claim: str
    marks: tuple[str, ...]
    reasons: tuple[str, ...]
    questions: tuple[str, ...]
    jobs: tuple[JobLine, ...]
    repo: str
    target_branch: str
    issue: str
    workflow_kind: str
    closed: bool
    closure_label: str
    derived_unix: int | None
    age_seconds: int | None
    projection_errors: tuple[str, ...] = ()

    @property
    def needs_attention(self) -> bool:
        if self.closed:
            return False
        return MARK_AWAITING_ANSWER in self.marks or MARK_NEEDS_CANCEL in self.marks

    @property
    def is_running(self) -> bool:
        return MARK_RUNNING in self.marks

    @property
    def freshness(self) -> str:
        if self.age_seconds is None:
            return f"推導 {MISSING}"
        return f"推導 {format_age(self.age_seconds)}前"

    @property
    def project(self) -> str:
        """``owner/name`` → ``name``；缺值 ``--``。"""
        if self.repo == MISSING:
            return MISSING
        return self.repo.rpartition("/")[2] or self.repo


@dataclass(frozen=True)
class JobsView:
    state: str
    reason: str = ""
    claims: tuple[ClaimView, ...] = ()
    open_count: int | None = None
    open_count_source: str = ""
    decision_count: int = 0
    identity: RuntimeIdentity | None = None
    fetched_unix: float | None = None
    sync_note: str = ""
    supported_protocol: int | None = None
    thala_degraded: bool = False
    #: 不阻擋顯示的警告（例如 cursor 無法保存、只拿到部分 job 細節）。
    warnings: tuple[str, ...] = ()
    extra: Mapping[str, object] = field(default_factory=dict, compare=False, repr=False)

    @property
    def available(self) -> bool:
        return self.state == STATE_OK

    @property
    def open_claims(self) -> tuple[ClaimView, ...]:
        return tuple(claim for claim in self.claims if not claim.closed)

    @property
    def closed_claims(self) -> tuple[ClaimView, ...]:
        return tuple(claim for claim in self.claims if claim.closed)

    @property
    def running_count(self) -> int:
        return sum(1 for claim in self.claims if claim.is_running)

    @property
    def attention_count(self) -> int:
        return sum(1 for claim in self.claims if claim.needs_attention)


def format_age(seconds: int) -> str:
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def _closure_label(status: ClaimStatus) -> str:
    closure = status.closure
    if closure is None:
        return ""
    if closure.is_cancel:
        return "已結案（cancel）"
    if closure.kind == "done":
        return "已結案（done）"
    if closure.kind == "reject":
        return "已結案（reject）"
    return f"已結案（{closure.kind}）"


def _job_lines(status: ClaimStatus, details: Mapping[JobRef, JobDetail]) -> tuple[JobLine, ...]:
    def line(ref: JobRef, role: str, refusals: tuple[str, ...] = (), current: bool = True) -> JobLine:
        detail = details.get(ref)
        return JobLine(
            ref=ref,
            role=role,
            stage=(detail.stage if detail and detail.stage else MISSING),
            persona=(detail.persona if detail and detail.persona else MISSING),
            agent_model=(detail.agent_model if detail and detail.agent_model else MISSING),
            refusals=refusals,
            current=current,
        )

    lines: list[JobLine] = [line(ref, "running") for ref in status.running_jobs]
    lines.extend(line(ref, "pending") for ref in status.pending_launch)
    live = set(status.running_jobs) | set(status.pending_launch)
    for refusal in status.launch_refusals:
        lines.append(line(refusal.job, "refused", refusal.reasons, current=refusal.job in live))
    return tuple(lines)


def build_claim_view(
    status: ClaimStatus,
    questions: tuple[DecisionItem, ...],
    details: Mapping[JobRef, JobDetail],
    now: float,
) -> ClaimView:
    marks: list[str] = []
    if questions:
        marks.append(MARK_AWAITING_ANSWER)
    retry_exhausted = any(item.retry_exhausted for item in questions) or any(
        reason.kind == "retry_exhausted" for reason in status.blocked_reasons
    )
    if retry_exhausted:
        marks.append(MARK_NEEDS_CANCEL)
    if status.running_jobs:
        marks.append(MARK_RUNNING)
    if status.pending_launch:
        marks.append(MARK_PENDING_LAUNCH)
    live = set(status.running_jobs) | set(status.pending_launch)
    if any(refusal.job in live for refusal in status.launch_refusals):
        marks.append(MARK_LAUNCH_REFUSED)
    if any(refusal.job not in live for refusal in status.launch_refusals):
        marks.append(MARK_LAUNCH_REFUSED_HISTORY)
    if status.pending_answers > 0:
        marks.append(MARK_ANSWER_PENDING)
    if status.view_stale:
        marks.append(MARK_VIEW_STALE)
    if status.projection_errors:
        marks.append(MARK_PROJECTION_ERROR)
    closure_label = _closure_label(status)
    age = None
    if status.derived_unix is not None:
        age = max(int(now) - status.derived_unix, 0)
    return ClaimView(
        claim=status.claim,
        marks=tuple(marks),
        reasons=tuple(action for action in status.actions if action.strip()),
        questions=tuple(item.kind for item in questions),
        jobs=_job_lines(status, details),
        repo=status.repo or MISSING,
        target_branch=status.target_branch or MISSING,
        issue=status.issue or MISSING,
        workflow_kind=status.workflow_kind or MISSING,
        closed=status.closure is not None,
        closure_label=closure_label,
        derived_unix=status.derived_unix,
        age_seconds=age,
        projection_errors=tuple(
            f"{error.code}" + (f"/{error.cause_code}" if error.cause_code else "")
            for error in status.projection_errors
        ),
    )


def _rank(view: ClaimView) -> tuple[int, int, int, int]:
    return (
        1 if view.closed else 0,
        0 if view.needs_attention else 1,
        0 if view.is_running else 1,
        0 if view.jobs else 1,
    )


def build_jobs_view(
    snapshot: StatusSnapshot,
    queue: tuple[DecisionItem, ...],
    details: Mapping[JobRef, JobDetail] | None = None,
    *,
    now: float | None = None,
    sync_note: str = "",
    warnings: tuple[str, ...] = (),
) -> JobsView:
    current = time.time() if now is None else now
    details = details or {}
    # thala 的 decision queue 會留著已撤回 claim 結案前的詢問；已結案的不算待回答。
    closed = {status.claim for status in snapshot.claims if status.closure is not None}
    queue = tuple(item for item in queue if item.claim not in closed)
    by_claim: dict[str, list[DecisionItem]] = {}
    for item in queue:
        by_claim.setdefault(item.claim, []).append(item)
    claims = [
        build_claim_view(status, tuple(by_claim.get(status.claim, ())), details, current)
        for status in snapshot.claims
    ]
    ordered = tuple(sorted(claims, key=_rank))  # sorted 穩定：同級沿用 thala 的順序
    # open 數量以 thala 的 open claim 計數為準（#393）；拿不到才退回本頁未結案數。
    if snapshot.runtime.open_claims is not None:
        open_count, source = snapshot.runtime.open_claims, "thala"
    else:
        open_count, source = sum(1 for claim in ordered if not claim.closed), "status"
    return JobsView(
        state=STATE_OK,
        claims=ordered,
        open_count=open_count,
        open_count_source=source,
        decision_count=len(queue),
        identity=snapshot.runtime.identity,
        fetched_unix=current,
        sync_note=sync_note,
        thala_degraded=snapshot.degraded,
        warnings=tuple(warnings),
    )


def unavailable_view(state: str, reason: str, *, supported_protocol: int | None = None) -> JobsView:
    return JobsView(state=state, reason=reason, supported_protocol=supported_protocol, fetched_unix=time.time())


def describe_state(view: JobsView) -> str:
    """面板 degraded／未設定／不相容時的一行說明。"""
    if view.state == STATE_PENDING:
        return "thala 查詢中…"
    if view.state == STATE_NOT_CONFIGURED:
        return f"thala consumer socket 未設定：{view.reason or '--'}"
    if view.state == STATE_INCOMPATIBLE:
        return f"thala monitor 協定不相容：{view.reason or '--'}"
    if view.state == STATE_UNAVAILABLE:
        return f"degraded：thala 不可用（{view.reason or '--'}）"
    if view.state == STATE_DEGRADED:
        return f"degraded：{view.reason or '--'}"
    return ""


def format_status_text(view: JobsView, *, max_claims: int = 20) -> str:
    """bot `/manager status` 與 cockpit manager 面板共用的純文字摘要。"""
    lines = ["thala status"]
    if not view.available:
        lines.append(describe_state(view))
        return "\n".join(lines)
    identity = view.identity or RuntimeIdentity(None, None)
    lines.append(
        f"open: {view.open_count if view.open_count is not None else MISSING}"
        f"（{'thala 計數' if view.open_count_source == 'thala' else '本頁未結案數'}）"
        f" · 待回答 {view.decision_count} · 執行中 {view.running_count}"
    )
    lines.append(
        f"runtime: {identity.runtime_instance_id or MISSING} · db: {identity.db_identity or MISSING}"
    )
    if view.thala_degraded:
        lines.append("thala 回報 degraded")
    for warning in view.warnings:
        lines.append(f"⚠ {warning}")
    shown = 0
    for claim in view.claims:
        if claim.closed:
            continue
        if shown >= max_claims:
            lines.append(f"…（其餘 {len(view.open_claims) - shown} 件略）")
            break
        shown += 1
        marks = "、".join(claim.marks) if claim.marks else MISSING
        lines.append(f"- {claim.claim} [{marks}] {claim.project} · {claim.freshness}")
        for job in claim.jobs:
            lines.append(
                f"    {job.role_label} {job.stage} · {job.persona} · {job.agent_model} ({job.ref.label})"
            )
        for reason in claim.reasons[:3]:
            lines.append(f"    ↳ {reason}")
    if shown == 0:
        lines.append("（沒有未結案的 claim）")
    closed = view.closed_claims
    if closed:
        lines.append(f"已結案（status 內）: {len(closed)}")
    return "\n".join(lines)
