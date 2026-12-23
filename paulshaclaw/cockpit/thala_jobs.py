"""JOBS 面板的 claim 中心渲染（paulshaclaw#393，M6 WP-C6）。

純函式：``JobsView`` → ``JobsNodeSpec``，不碰 widget、不查 thala。
- claim 為父節點；執行中／等待啟動／啟動受阻的 job 為子節點，顯示 stage、
  persona、agent_model（thala 沒給或 inspect 不到時顯示 ``--``）。
- 多標記同時成立、互不覆蓋；原因只原樣顯示 thala 的中文字串。
- 每個 claim 顯示推導時間（freshness）；已結案的 claim 沉底、預設收合。

主列寬度預算（不變式：主列含 Tree 展開箭頭不超過給定寬度）：
glyph → claim 欄（全批同寬以對齊；必要時縮短，讓需要處理的 claim 放得下第一個標記）→
freshness（優先保留）→ 標記（放不下的收成「+N」）→ project／branch／issue（從尾端丟）。
葉節點補兩格與展開箭頭同寬，所以有無子節點的主列 glyph 與 claim 欄都在同一欄起點。
"""
from __future__ import annotations

from paulshaclaw.thala.view import (
    MARK_ANSWER_PENDING,
    MARK_AWAITING_ANSWER,
    MARK_BLOCKED,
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
    MARK_BLOCKED: _BROKE,
    MARK_RUNNING: _WORKING,
    MARK_PENDING_LAUNCH: _WAIT_START,
    MARK_LAUNCH_REFUSED: _BROKE,
    MARK_LAUNCH_REFUSED_HISTORY: _FINISHED,
    MARK_ANSWER_PENDING: _WAIT_CONFIRM,
    MARK_VIEW_STALE: _AMBER,
    MARK_PROJECTION_ERROR: _AMBER,
}

_CLAIM_COL_MIN = 12
#: Tree 的展開箭頭（「▶ 」）佔兩欄；葉節點以同寬空白補齊（_ROW_ALIGN）。
_ARROW_WIDTH = 2
_ROW_ALIGN = " " * _ARROW_WIDTH
_GLYPH = "• "
#: 每深一層，Tree 的 guide 縮排兩欄（JobsPanel.guide_depth）。
_GUIDE_WIDTH = 2
_CLAIM_MIN_WHEN_TIGHT = 4
_SEPARATOR = " · "


def claim_color(claim: ClaimView) -> str:
    """claim 主列 glyph 顏色：需 cancel／啟動受阻＞等回答＞受阻＞執行中＞其他；已結案灰。"""
    if claim.closed:
        return _FINISHED
    if MARK_NEEDS_CANCEL in claim.marks or MARK_LAUNCH_REFUSED in claim.marks:
        return _BROKE
    if claim.awaiting_answer or MARK_ANSWER_PENDING in claim.marks:
        return _WAIT_CONFIRM
    if MARK_BLOCKED in claim.marks:
        return _BROKE
    if claim.is_running:
        return _WORKING
    return _WAIT_START


def _job_segments(job: JobLine, width: int) -> tuple[tuple[str, str], ...]:
    """job 子列：``• 角色 ref · stage · persona · agent_model · 拒絕原因``，不超過 ``width``。

    預算不夠時從尾端整項丟（ref 緊接在角色後，最後才丟），角色字太長才截短。
    """
    color = _MARK_COLORS.get(job.role_label, _NEUTRAL)
    head = _truncate(f"{_GLYPH}{job.role_label} ", width)
    parts = (job.ref.label, job.stage, job.persona, job.agent_model, "、".join(job.refusals))
    text = _fit_trailer(parts, width - _display_width(head))
    return ((head, color), (text, ""))


def _claim_children(claim: ClaimView, child_width: int) -> tuple[JobsNodeSpec, ...]:
    """子節點；job 列依 ``child_width``（扣掉 guide 縮排後的可寫寬度）排。原因、待回答與
    投影錯誤是 thala 給的說明文字，原樣保留、超寬交給 Tree 的橫向捲動。"""
    children: list[JobsNodeSpec] = [
        JobsNodeSpec(key=f"{claim.claim}/job/{job.role}/{job.ref.label}", segments=_job_segments(job, child_width))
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


def _fit_marks(marks: list[str], budget: int) -> list[str]:
    """標記依序放入預算；放不下的收成「+N」（N＝被收合的標記數）。全放不下回空。"""
    total = len(marks)
    for shown in range(total, -1, -1):
        tokens = [f"[{mark}] " for mark in marks[:shown]]
        hidden = total - shown
        if hidden:
            tokens.append(f"+{hidden} ")
        if sum(_display_width(token) for token in tokens) <= budget:
            return tokens
    return []


def _truncate(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if _display_width(text) <= width:
        return text
    return _ellipsize_middle(text, width) if width >= 3 else text[:width]


def _row_marks(claim: ClaimView) -> list[str]:
    """主列要顯示的標記。thala 已為受阻原因提供詢問時只留「待主 agent 回答」，「受阻」不重複佔寬度。"""
    marks = list(claim.marks)
    if claim.closed:
        marks.insert(0, claim.closure_label)
    elif MARK_BLOCKED in marks and "resolve_blocked" in claim.questions:
        marks.remove(MARK_BLOCKED)
    return marks


def _lead_mark_width(claim: ClaimView) -> int:
    """需要處理的 claim：第一個標記（後面還有時加「+N」）的寬度；其他 claim 為 0。"""
    if not claim.needs_attention:
        return 0
    first, *others = _row_marks(claim)
    return _display_width(f"[{first}] " + (f"+{len(others)} " if others else ""))


def _main_row_segments(
    claim: ClaimView, claim_col: int, rest_width: int
) -> tuple[tuple[str, str], ...]:
    """主列（不含展開箭頭／補齊空白）的片段；總顯示寬度不超過 ``rest_width``。"""
    marks = _row_marks(claim)
    avail = rest_width - _display_width(_GLYPH)
    claim_text = _pad_display(_ellipsize_middle(claim.claim, claim_col), claim_col) + " "
    if _display_width(claim_text) > avail:
        claim_text = _truncate(claim.claim, max(avail - 1, 0)) + " "
    avail -= _display_width(claim_text)
    # freshness 最優先（#393 要求顯示推導時間），預算不夠才截短。
    freshness = _truncate(claim.freshness, avail)
    avail -= _display_width(freshness)
    tokens = _fit_marks(marks, avail)
    avail -= sum(_display_width(token) for token in tokens)
    ident = _fit_trailer(
        (
            claim.project if claim.project != MISSING else "",
            claim.target_branch if claim.target_branch != MISSING else "",
            claim.issue if claim.issue != MISSING else "",
        ),
        avail - _display_width(_SEPARATOR),
    )
    trailer = f"{ident}{_SEPARATOR}{freshness}" if ident else freshness
    mark_segments = []
    for token in tokens:
        mark = token[1:-2] if token.startswith("[") else ""
        default = _FINISHED if claim.closed else _NEUTRAL
        mark_segments.append((token, _MARK_COLORS.get(mark, default)))
    return (
        (_GLYPH, claim_color(claim)),
        (claim_text, "bold" if claim.needs_attention else ""),
        *mark_segments,
        (trailer, ""),
    )


def _claim_spec(claim: ClaimView, claim_col: int, width: int, depth: int = 1) -> JobsNodeSpec:
    # 子節點在下一層：多一層 guide 縮排，且是葉節點（沒有展開箭頭）。
    children = _claim_children(claim, width - _GUIDE_WIDTH * depth)
    rest_width = width - _GUIDE_WIDTH * (depth - 1) - _ARROW_WIDTH
    segments = list(_main_row_segments(claim, claim_col, rest_width))
    if not children:
        # 葉節點沒有展開箭頭：補兩格，讓 glyph／claim 欄與有子節點的列同一欄起點。
        text, color = segments[0]
        segments[0] = (_ROW_ALIGN + text, color)
    return JobsNodeSpec(
        key=claim.claim,
        segments=tuple(segments),
        children=children,
        # 只有執行中的 claim 預設展開（讓執行中的 job 可見）；其餘（含待回答的原因行）
        # 預設收合，避免把 12 行的面板吃光（沿用 #322 的收合原則），enter/space 展開。
        expand=bool(children) and not claim.closed and claim.is_running,
    )


def _claim_column(claims: tuple[ClaimView, ...], width: int) -> int:
    """全批共用的 claim 欄寬：寬面板放得下全名；窄面板先讓出 freshness 的位置，
    再讓需要處理的 claim 放得下第一個標記（欄寬會低於下限時不讓）。"""
    if not claims:
        return _CLAIM_COL_MIN
    natural = max(_display_width(claim.claim) for claim in claims)
    fresh = max(_display_width(claim.freshness) for claim in claims)
    rest = width - _ARROW_WIDTH - _display_width(_GLYPH) - 1
    column = min(natural, max(_CLAIM_COL_MIN, rest // 2))
    with_lead_mark = rest - fresh - max(_lead_mark_width(claim) for claim in claims)
    if with_lead_mark >= _CLAIM_COL_MIN:
        column = min(column, with_lead_mark)
    return max(min(column, rest - fresh), min(natural, _CLAIM_MIN_WHEN_TIGHT))


def build_claim_nodes(view: JobsView, width: int) -> tuple[JobsNodeSpec, ...]:
    """``JobsView`` → Tree 節點；未結案在前，最近結案的收成一個預設收合的群（新到舊）。

    ``width`` 是面板可寫入的顯示寬度；每個主列（含展開箭頭與 guide 縮排）都不超過它。
    """
    open_claims = view.open_claims
    closed = view.closed_claims
    # claim 欄寬全批共用：只算一次（放在推導式裡每個 claim 重算會變成 O(n²)，跑在 UI 執行緒）。
    open_col = _claim_column(open_claims, width)
    specs = [_claim_spec(claim, open_col, width) for claim in open_claims]
    if closed:
        closed_col = _claim_column(closed, width - _GUIDE_WIDTH)
        # thala 的 status 只帶最近 50 件；全部的在瀏覽器。
        label = _truncate(f"最近結案 {len(closed)} 件（全部：m）", width - _ARROW_WIDTH - _display_width(_GLYPH))
        specs.append(
            JobsNodeSpec(
                key="__closed__",
                segments=((_GLYPH, _FINISHED), (label, _FINISHED)),
                children=tuple(_claim_spec(claim, closed_col, width, depth=2) for claim in closed),
                expand=False,
            )
        )
    return tuple(specs)


def jobs_border(view: JobsView) -> tuple[str, str]:
    """(標題, 副標)。open 數以 thala 的 open claim 計數為準（#393）。"""
    if view.available:
        open_count = view.open_count if view.open_count is not None else MISSING
        parts = [f"{open_count} open"]
        if view.awaiting_count:
            parts.append(f"{view.awaiting_count} 待回答")
        if view.handling_count:
            parts.append(f"{view.handling_count} 需處理")
        if view.running_count:
            parts.append(f"{view.running_count} 執行中")
        subtitle = "thala" if view.open_count_source == "thala" else "thala · 本頁計數"
        if view.thala_degraded:
            subtitle += " · thala degraded"
        if view.warnings:
            subtitle += f" · ⚠ {view.warnings[0]}"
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
