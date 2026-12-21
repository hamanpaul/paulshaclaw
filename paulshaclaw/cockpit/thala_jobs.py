"""JOBS 面板的 claim 中心渲染（paulshaclaw#393，M6 WP-C6）。

純函式：``JobsView`` → ``JobsNodeSpec``，不碰 widget、不查 thala。
- claim 為父節點；執行中／等待啟動／啟動受阻的 job 為子節點，顯示 stage、
  persona、agent_model（thala 沒給或 inspect 不到時顯示 ``--``）。
- 多標記同時成立、互不覆蓋；原因只原樣顯示 thala 的中文字串。
- 每個 claim 顯示推導時間（freshness）；已結案的 claim 沉底、預設收合。
"""
from __future__ import annotations

from paulshaclaw.thala.view import (
    MARK_ANSWER_PENDING,
    MARK_AWAITING_ANSWER,
    MARK_LAUNCH_REFUSED,
    MARK_LAUNCH_REFUSED_HISTORY,
    MARK_NEEDS_CANCEL,
    MARK_PENDING_LAUNCH,
    MARK_PROJECTION_ERROR,
    MARK_RUNNING,
    MARK_VIEW_STALE,
    MISSING,
    STATE_INCOMPATIBLE,
    STATE_NOT_CONFIGURED,
    STATE_PENDING,
    ClaimView,
    JobLine,
    JobsView,
    describe_state,
)

from .jobs_panel import (
    _BROKE,
    _FINISHED,
    _WAIT_CONFIRM,
    _WAIT_START,
    _WORKING,
    JobsNodeSpec,
    _display_width,
    _ellipsize_middle,
    _fit_trailer,
    _pad_display,
)

_AMBER = "#FBBF24"
_NEUTRAL = "#64748B"

_MARK_COLORS: dict[str, str] = {
    MARK_AWAITING_ANSWER: _WAIT_CONFIRM,
    MARK_NEEDS_CANCEL: _BROKE,
    MARK_RUNNING: _WORKING,
    MARK_PENDING_LAUNCH: _WAIT_START,
    MARK_LAUNCH_REFUSED: _BROKE,
    MARK_LAUNCH_REFUSED_HISTORY: _FINISHED,
    MARK_ANSWER_PENDING: _WAIT_CONFIRM,
    MARK_VIEW_STALE: _AMBER,
    MARK_PROJECTION_ERROR: _AMBER,
}

_CLAIM_COL_MIN = 12
_CLAIM_COL_MAX = 32


def claim_color(claim: ClaimView) -> str:
    """claim 主列 glyph 顏色：等人＞受阻＞執行中＞其他；已結案灰。"""
    if claim.closed:
        return _FINISHED
    if MARK_NEEDS_CANCEL in claim.marks or MARK_LAUNCH_REFUSED in claim.marks:
        return _BROKE
    if claim.needs_attention or MARK_ANSWER_PENDING in claim.marks:
        return _WAIT_CONFIRM
    if claim.is_running:
        return _WORKING
    return _WAIT_START


def _job_segments(job: JobLine) -> tuple[tuple[str, str], ...]:
    color = _MARK_COLORS.get(job.role_label, _NEUTRAL)
    text = f"{job.stage} · {job.persona} · {job.agent_model} · {job.ref.label}"
    if job.refusals:
        text += f" · {'、'.join(job.refusals)}"
    return ((f"• {job.role_label} ", color), (text, ""))


def _claim_children(claim: ClaimView) -> tuple[JobsNodeSpec, ...]:
    children: list[JobsNodeSpec] = [
        JobsNodeSpec(key=f"{claim.claim}/job/{job.role}/{job.ref.label}", segments=_job_segments(job))
        for job in claim.jobs
    ]
    for index, reason in enumerate(claim.reasons):
        children.append(JobsNodeSpec(key=f"{claim.claim}/reason/{index}", segments=((f"↳ {reason}", _AMBER),)))
    if claim.questions:
        children.append(
            JobsNodeSpec(
                key=f"{claim.claim}/questions",
                segments=((f"↳ 待回答：{'、'.join(claim.questions)}", _WAIT_CONFIRM),),
            )
        )
    if claim.projection_errors:
        children.append(
            JobsNodeSpec(
                key=f"{claim.claim}/projection-errors",
                segments=((f"↳ 投影錯誤：{'、'.join(claim.projection_errors)}", _AMBER),),
            )
        )
    return tuple(children)


def _claim_spec(claim: ClaimView, claim_col: int, trailer_budget: int) -> JobsNodeSpec:
    children = _claim_children(claim)
    marks = list(claim.marks)
    if claim.closed:
        marks.insert(0, claim.closure_label)
    mark_segments: list[tuple[str, str]] = []
    for mark in marks:
        mark_segments.append((f"[{mark}] ", _MARK_COLORS.get(mark, _FINISHED if claim.closed else _NEUTRAL)))
    trailer = _fit_trailer(
        (
            claim.project,
            claim.target_branch if claim.target_branch != MISSING else "",
            claim.issue if claim.issue != MISSING else "",
            claim.freshness,
        ),
        max(trailer_budget - sum(_display_width(text) for text, _ in mark_segments), 8),
    )
    align = "" if children else "  "
    segments = (
        (f"{align}• ", claim_color(claim)),
        (f"{_pad_display(_ellipsize_middle(claim.claim, claim_col), claim_col)} ", "bold" if claim.needs_attention else ""),
        *mark_segments,
        (trailer, ""),
    )
    return JobsNodeSpec(
        key=claim.claim,
        segments=tuple(segments),
        children=children,
        # 只有執行中的 claim 預設展開（讓執行中的 job 可見）；其餘（含待回答的原因行）
        # 預設收合，避免把 12 行的面板吃光（沿用 #322 的收合原則），enter/space 展開。
        expand=bool(children) and not claim.closed and claim.is_running,
    )


def build_claim_nodes(view: JobsView, width: int) -> tuple[JobsNodeSpec, ...]:
    """``JobsView`` → Tree 節點；未結案在前，已結案收成一個預設收合的群。"""
    claims = view.claims
    natural = max((_display_width(claim.claim) for claim in claims), default=_CLAIM_COL_MIN)
    claim_col = max(_CLAIM_COL_MIN, min(natural, _CLAIM_COL_MAX, max(width // 3, _CLAIM_COL_MIN)))
    trailer_budget = max(width - claim_col - 6, 16)
    specs = [_claim_spec(claim, claim_col, trailer_budget) for claim in view.open_claims]
    closed = view.closed_claims
    if closed:
        specs.append(
            JobsNodeSpec(
                key="__closed__",
                segments=((f"• 已結案（status 內）{len(closed)} 件", _FINISHED),),
                children=tuple(_claim_spec(claim, claim_col, trailer_budget) for claim in closed),
                expand=False,
            )
        )
    return tuple(specs)


def jobs_border(view: JobsView) -> tuple[str, str]:
    """(標題, 副標)。open 數以 thala 的 open claim 計數為準（#393）。"""
    if view.available:
        open_count = view.open_count if view.open_count is not None else MISSING
        parts = [f"{open_count} open"]
        if view.attention_count:
            parts.append(f"{view.attention_count} 待回答")
        if view.running_count:
            parts.append(f"{view.running_count} 執行中")
        subtitle = "thala" if view.open_count_source == "thala" else "thala · 本頁計數"
        if view.thala_degraded:
            subtitle += " · thala degraded"
        return f"JOBS · {' · '.join(parts)}", subtitle
    if view.state == STATE_PENDING:
        return "JOBS", "thala · 查詢中"
    if view.state == STATE_NOT_CONFIGURED:
        return "JOBS", "thala · 未設定"
    if view.state == STATE_INCOMPATIBLE:
        return "JOBS", "thala · 不相容"
    return "JOBS", "degraded"


def jobs_message(view: JobsView) -> tuple[str, str]:
    """面板無 claim 可畫時的一行訊息與顏色。"""
    if view.available:
        return "thala：沒有 claim", _NEUTRAL
    color = _BROKE if view.state == STATE_INCOMPATIBLE else (_NEUTRAL if view.state == STATE_PENDING else _AMBER)
    return describe_state(view), color
