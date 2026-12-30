"""JOBS 面板的 claim 中心渲染（paulshaclaw#393，M6 WP-C6）。

純函式：``JobsView`` → ``JobsNodeSpec``，不碰 widget、不查 thala。
- 未結案 claim 依 repo 分群（只有一個 repo 時不畫 repo 層）；同 repo 內同一 issue
  有兩張以上未結案才另成 issue 群，其餘直接列在 repo 之下。群依其中最優先的 claim 排序。
- claim 為父節點；執行中／等待啟動／啟動受阻的 job 為子節點，顯示 stage、
  persona、agent_model（thala 沒給或 inspect 不到時顯示 ``--``）。
- 多標記同時成立、互不覆蓋；原因只原樣顯示 thala 的中文字串。
- 每個 claim 顯示推導時間（freshness）；已結案的 claim 沉底、預設收合。

主列寬度預算（不變式：主列含 Tree 展開箭頭不超過給定寬度）：
glyph → freshness（最優先保留，不足一個字元寬的窄面板才截短）→ claim 名稱（全批同寬以對齊；
必要時縮短，讓需要處理的 claim 放得下第一個標記）→ 標記（放不下的收成「+N」）→
issue／project／branch（省略群組已有的資訊，從尾端丟）。葉節點補兩格與展開箭頭同寬，所以有無子節點的主列 glyph 與
claim 欄都在同一欄起點。群組列（repo／issue）同樣受寬度限制，次要欄從尾端丟。
"""
from __future__ import annotations

from collections import Counter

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


def _clip_text(text: str, width: int) -> str:
    """依顯示寬度由左截斷（全形字佔兩欄，不會超過 ``width``）。"""
    out = ""
    used = 0
    for ch in text:
        cost = _display_width(ch)
        if used + cost > width:
            break
        out += ch
        used += cost
    return out


def _truncate(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if _display_width(text) <= width:
        return text
    return _ellipsize_middle(text, width) if width >= 3 else _clip_text(text, width)


def _clip_segments(segments: tuple[tuple[str, str], ...], width: int) -> list[tuple[str, str]]:
    """由左而右依顯示寬度截斷片段（保留樣式）；連 glyph 都放不下的極窄寬度只留得下的部分。"""
    if sum(_display_width(text) for text, _ in segments) <= width:
        return list(segments)
    out: list[tuple[str, str]] = []
    used = 0
    for text, style in segments:
        room = width - used
        if room <= 0:
            break
        clipped = _clip_text(text, room)
        used += _display_width(clipped)
        if clipped:
            out.append((clipped, style))
        if len(clipped) < len(text):
            break
    return out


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
    claim: ClaimView, claim_col: int, rest_width: int, identifiers: tuple[str, str, str]
) -> list[tuple[str, str]]:
    """主列（不含展開箭頭／補齊空白）的片段；總顯示寬度不超過 ``rest_width``。"""
    marks = _row_marks(claim)
    avail = rest_width - _display_width(_GLYPH)
    # freshness 最優先（#393 要求顯示推導時間）：先保留它的位置，claim 名稱與標記只用剩下的寬度。
    freshness = _truncate(claim.freshness, avail)
    avail -= _display_width(freshness)
    claim_text = _pad_display(_ellipsize_middle(claim.claim, claim_col), claim_col) + " "
    if _display_width(claim_text) > avail:
        room = avail - 1
        claim_text = _truncate(claim.claim, room) + " " if room > 0 else ""
    avail -= _display_width(claim_text)
    tokens = _fit_marks(marks, avail)
    avail -= sum(_display_width(token) for token in tokens)
    room = avail - _display_width(_SEPARATOR)
    issue = identifiers[0]
    issue_width = _display_width(issue)
    # 編號不可從中間截斷。剛好放得下時，優先顯示編號而非省略號。
    if issue and room < issue_width + 2:
        ident = issue if issue_width <= room else ""
    else:
        ident = _fit_trailer(identifiers, room)
    trailer = f"{ident}{_SEPARATOR}{freshness}" if ident else freshness
    mark_segments = []
    for token in tokens:
        mark = token[1:-2] if token.startswith("[") else ""
        default = _FINISHED if claim.closed else _NEUTRAL
        mark_segments.append((token, _MARK_COLORS.get(mark, default)))
    return _clip_segments(
        (
            (_GLYPH, claim_color(claim)),
            (claim_text, "bold" if claim.needs_attention else ""),
            *mark_segments,
            (trailer, ""),
        ),
        rest_width,
    )


def _claim_spec(
    claim: ClaimView, claim_col: int, width: int, depth: int, *, issue: str = "", project: str = ""
) -> JobsNodeSpec:
    # 子節點在下一層：多一層 guide 縮排，且是葉節點（沒有展開箭頭）。
    children = _claim_children(claim, width - _GUIDE_WIDTH * depth)
    rest_width = width - _GUIDE_WIDTH * (depth - 1) - _ARROW_WIDTH
    branch = claim.target_branch if claim.target_branch != MISSING else ""
    segments = _main_row_segments(claim, claim_col, rest_width, (issue, project, branch))
    if not children:
        # 葉節點沒有展開箭頭：補兩格，讓 glyph／claim 欄與有子節點的列同一欄起點。
        text, color = segments[0] if segments else ("", "")
        segments[:1] = [(_ROW_ALIGN + text, color)]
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


_OPEN_SCOPE = "open"
_CLOSED_SCOPE = "closed"
_ISSUE_GROUP_MIN = 2  # 同一 repo 內同一 issue 至少這麼多張未結案 claim 才另成一群


def _repo_names(claims: tuple[ClaimView, ...]) -> dict[str, str]:
    """repo → 群組標題名稱。同名 project 來自不同 owner 時改用完整 ``owner/name``；缺 repo 為 ``--``。"""
    project_of = {claim.repo: claim.project for claim in claims}
    siblings = Counter(project for repo, project in project_of.items() if repo != MISSING)
    return {
        repo: repo if repo != MISSING and siblings[project] > 1 else project
        for repo, project in project_of.items()
    }


def _has_issue(claim: ClaimView) -> bool:
    return claim.issue not in (MISSING, "")


def _issue_label(issue: str) -> str:
    """``owner/name#N`` → ``#N``；沒有 ``#`` 的字串當成編號原樣顯示。"""
    return f"#{issue.rpartition('#')[2] if '#' in issue else issue}"


def _group_spec(
    key: str,
    parts: tuple[str, ...],
    *,
    width: int,
    depth: int,
    color: str,
    bold: bool,
    children: tuple[JobsNodeSpec, ...],
    expand: bool,
) -> JobsNodeSpec:
    """群組列（repo／issue）：主列含 guide 縮排、展開箭頭與 glyph，總寬不超過 ``width``。
    次要欄依 ``_fit_trailer`` 從尾端丟棄，名稱（第一欄）盡量保留。"""
    budget = width - _GUIDE_WIDTH * (depth - 1) - _ARROW_WIDTH
    text = _fit_trailer(parts, budget - _display_width(_GLYPH))
    text = text or _truncate(" · ".join(parts), budget - _display_width(_GLYPH))
    return JobsNodeSpec(
        key=key,
        segments=tuple(_clip_segments(((_GLYPH, color), (text, "bold" if bold else "")), budget)),
        children=children,
        expand=expand,
    )


def _issue_spec(
    prefix: str, issue: str, members: list[ClaimView], *, width: int, depth: int, column: int, closed: bool
) -> JobsNodeSpec:
    children = tuple(_claim_spec(claim, column, width, depth + 1) for claim in members)
    color, bold = (_FINISHED, False) if closed else (claim_color(members[0]), any(c.needs_attention for c in members))
    return _group_spec(
        f"{prefix}/issue/{issue}",
        (f"{_issue_label(issue)} · {len(members)} 張",),
        width=width,
        depth=depth,
        color=color,
        bold=bold,
        children=children,
        expand=not closed,
    )


def _issue_level(
    claims: list[ClaimView],
    counts: Counter,
    *,
    width: int,
    depth: int,
    column: int,
    closed: bool,
    prefix: str,
    show_project: bool,
) -> tuple[JobsNodeSpec, ...]:
    """同一 repo 內的一層：同 issue 兩張以上成群（群位於其中最優先 claim 的位置），其餘直接列出。"""
    entries: list[ClaimView | tuple[str, list[ClaimView]]] = []
    buckets: dict[str, list[ClaimView]] = {}
    for claim in claims:
        if _has_issue(claim) and counts[(claim.repo, claim.issue)] >= _ISSUE_GROUP_MIN:
            members = buckets.get(claim.issue)
            if members is None:
                members = buckets[claim.issue] = []
                entries.append((claim.issue, members))
            members.append(claim)
        else:
            entries.append(claim)
    specs: list[JobsNodeSpec] = []
    for entry in entries:
        if isinstance(entry, ClaimView):
            issue = _issue_label(entry.issue) if _has_issue(entry) else ""
            project = entry.project if show_project and entry.project != MISSING else ""
            specs.append(_claim_spec(entry, column, width, depth, issue=issue, project=project))
        else:
            issue, members = entry
            specs.append(_issue_spec(prefix, issue, members, width=width, depth=depth, column=column, closed=closed))
    return tuple(specs)


def _repo_spec(
    repo: str,
    members: list[ClaimView],
    *,
    names: dict[str, str],
    width: int,
    depth: int,
    column: int,
    counts: Counter,
    scope: str,
) -> JobsNodeSpec:
    closed = scope == _CLOSED_SCOPE
    prefix = f"{scope}/repo/{repo}"
    children = _issue_level(
        members, counts, width=width, depth=depth + 1, column=column, closed=closed, prefix=prefix, show_project=False
    )
    if closed:
        parts: tuple[str, ...] = (names[repo], f"已結案 {len(members)}")
        color, bold = _FINISHED, False
    else:
        parts = (names[repo], f"未結案 {len(members)}")
        extra = (
            ("待回答", sum(c.awaiting_answer for c in members)),
            ("需處理", sum(c.needs_handling for c in members)),
            ("執行中", sum(c.is_running for c in members)),
        )
        parts += tuple(f"{label} {count}" for label, count in extra if count)
        color = claim_color(members[0])
        bold = any(c.needs_attention for c in members)
    return _group_spec(
        prefix,
        parts,
        width=width,
        depth=depth,
        color=color,
        bold=bold,
        children=children,
        expand=not closed,
    )


def _tree(
    claims: tuple[ClaimView, ...], width: int, depth: int, scope: str, names: dict[str, str]
) -> tuple[JobsNodeSpec, ...]:
    """claim 依 repo → issue 分群；只有一個 repo 時不畫 repo 層。``depth`` 是這一批頂層節點的層級。"""
    if not claims:
        return ()
    counts = Counter((claim.repo, claim.issue) for claim in claims if _has_issue(claim))
    multi_repo = len({claim.repo for claim in claims}) > 1
    has_issue_group = any(n >= _ISSUE_GROUP_MIN for n in counts.values())
    # 全批共用一個 claim 欄寬，以最深的一層計算，讓各層的 claim 欄對齊。
    deepest = depth + int(multi_repo) + int(has_issue_group)
    column = _claim_column(claims, width - _GUIDE_WIDTH * (deepest - 1))
    if not multi_repo:
        return _issue_level(
            list(claims), counts, width=width, depth=depth, column=column,
            closed=scope == _CLOSED_SCOPE, prefix=scope, show_project=True
        )
    by_repo: dict[str, list[ClaimView]] = {}
    for claim in claims:  # dict 保留第一次出現的順序＝群組中最優先 claim 的順序
        by_repo.setdefault(claim.repo, []).append(claim)
    return tuple(
        _repo_spec(
            repo, members, names=names, width=width, depth=depth, column=column, counts=counts, scope=scope
        )
        for repo, members in by_repo.items()
    )


def build_claim_nodes(view: JobsView, width: int) -> tuple[JobsNodeSpec, ...]:
    """``JobsView`` → Tree 節點。未結案的 claim 依 repo → issue 分群（群依其中最優先的 claim 排序）；
    最近結案的收成一個預設收合的 ``__closed__`` 群，展開後同樣依 repo、issue 分群（新到舊）。

    ``width`` 是面板可寫入的顯示寬度；每個主列（含展開箭頭與 guide 縮排）都不超過它。
    節點 key 只由 claim 與 repo／issue 決定、與寬度無關，重排時展開狀態與游標得以保留。
    """
    names = _repo_names(view.claims)
    closed = view.closed_claims
    specs = list(_tree(view.open_claims, width, 1, _OPEN_SCOPE, names))
    if closed:
        # thala 的 status 只帶最近 50 件；全部的在瀏覽器。
        label = _truncate(f"最近結案 {len(closed)} 件（全部：m）", width - _ARROW_WIDTH - _display_width(_GLYPH))
        specs.append(
            JobsNodeSpec(
                key="__closed__",
                segments=((_GLYPH, _FINISHED), (label, _FINISHED)),
                children=_tree(closed, width, 2, _CLOSED_SCOPE, names),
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
