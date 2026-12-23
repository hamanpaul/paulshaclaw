"""Thala 瀏覽器（``m``）的節點內容：monitor 回覆 → ``Entry``。純函式，不碰 widget。

- 欄位照 thala 給的順序逐項列出，認不得的欄位也列出；標籤只是摘要，完整內容在全文。
- 有 ``load`` 的節點展開時才查詢；沒有子節點的列按 enter 看 ``text()`` 全文，或（``more``）載入下一頁。
- 是否結案以 ``closure`` 為準，不看 ``closed``：退回與取消的 claim 在 view 裡仍是 ``closed: false``。
- 資料表一律依 thala 回覆的欄名處理：表名與欄名會隨 thala 版本改變，沒見過或消失的都不算錯誤。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, replace
from functools import partial
from typing import Callable, Iterator, Mapping, Sequence

from paulshaclaw.thala.monitor import (
    ROWS_PER_PAGE,
    ClaimStatus,
    DecisionItem,
    JobDetail,
    JobRef,
    MonitorReplyError,
    MonitorSession,
    ReasonTag,
    RuntimeSummary,
    TablePage,
    TableQueryFailed,
    TableRow,
    ThalaMonitorError,
    ViewUnavailable,
)
from paulshaclaw.thala.poller import view_for_error
from paulshaclaw.thala.view import (
    MISSING,
    ClaimView,
    build_claim_view,
    build_jobs_view,
    core_stale_warning,
    describe_state,
)

from .thala_jobs import _row_marks

#: 標籤只取這麼多字：比任何終端都寬，實際顯示時再依面板寬度截短。
LABEL_LIMIT = 400

# 內容來自 agent 與 GitHub：ESC 等控制字元（C0／C1）不可原樣寫進終端；落單的 surrogate 無法編碼輸出。
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_CONTROL_EXCEPT_NEWLINE_TAB = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff]")


def clean_line(text: str) -> str:
    """標籤用：壓成一行、去控制字元、限制長度。"""
    return _CONTROL.sub("", re.sub("[\n\t]", " ", text[:LABEL_LIMIT]))


def clean_text(text: str) -> str:
    """全文用：保留換行與 tab，去掉其他控制字元。"""
    return _CONTROL_EXCEPT_NEWLINE_TAB.sub("", text)


def full_text(value: object) -> str:
    """完整內容。字串原樣；其他以縮排 JSON 呈現，字串值裡的 ``\\n`` 直接換行，長文才讀得下去。"""
    if isinstance(value, str):
        return value

    def break_newlines(line: str) -> str:
        indent = " " * (len(line) - len(line.lstrip(" ")) + 2)
        # 成對取出反斜線跳脫，才不會把「\\\\n」（反斜線後面接 n）誤認成換行。
        return re.sub(r"\\(.)", lambda m: "\n" + indent if m[1] == "n" else m[0], line)

    return "\n".join(map(break_newlines, json.dumps(value, ensure_ascii=False, indent=2).split("\n")))


@dataclass(frozen=True)
class Entry:
    """樹上的一列。"""

    #: 同一層內唯一；重查後用來找回展開狀態與游標。
    key: str
    label: str
    #: 接在標籤後面的次要文字（值或摘要）。
    note: str = ""
    children: tuple["Entry", ...] = ()
    #: 第一次展開（與按 r）時在背景執行緒查詢。
    load: Callable[[MonitorSession], "Loaded"] | None = None
    #: 「載入更早」的列：按 enter 時查詢，結果接在同一層、取代這一列。
    more: Callable[[MonitorSession], "Loaded"] | None = None
    text: Callable[[], str] | None = None
    expand: bool = False
    #: ``label`` 是 claim 識別碼：整列放不下時先縮短它的中間，讓後面的標記看得到。
    is_claim: bool = False


@dataclass(frozen=True)
class Loaded:
    """一次查詢的結果：子節點，以及要顯示在該節點上的摘要。"""

    entries: tuple[Entry, ...]
    note: str = ""


def _compact(value: object) -> str | None:
    """job 參照與模型併成一個詞；其他形狀回 None。"""
    if isinstance(value, Mapping):
        if value.keys() == {"job", "attempt"}:
            return f"{value['job']}#{value['attempt']}"
        if value.keys() == {"harness", "model"}:
            return f"{value['harness']}/{value['model']}"
    return None


def brief(value: object, key: str = "") -> str:
    """一個值的單行摘要。"""
    if value is None:
        return MISSING
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int) and key.endswith("_unix") and 0 < value < 10**11:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))
    if value in ({}, []):
        return "無"
    return _compact(value) or json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def summarize(value: object) -> str:
    """清單項目與物件的單行摘要；沒有值的欄位省略（全文仍看得到）。"""
    if isinstance(value, Mapping) and value and _compact(value) is None:
        return " · ".join(f"{key}={brief(item, key)}" for key, item in value.items() if item is not None) or MISSING
    if isinstance(value, list) and value:
        return " · ".join(map(brief, value))
    return brief(value)


def value_entry(key: str, value: object, names: Mapping[str, str] | None = None) -> Entry:
    """一個欄位：物件與清單可展開，其餘是葉節點。``names`` 是認得的欄位的中文名稱。"""
    name = (names or {}).get(key)
    children: tuple[Entry, ...] = ()
    if isinstance(value, Mapping):
        children = tuple(value_entry(child, item) for child, item in value.items())
        note = summarize(value)
    elif isinstance(value, list):
        children = tuple(
            replace(value_entry(str(index), item), label=summarize(item), note="") for index, item in enumerate(value)
        )
        note = f"{len(value)} 項" if value else brief(value)
    else:
        note = brief(value, key)
    return Entry(
        key=key,
        label=f"{name} {key}" if name else key,
        note=note,
        children=children,
        text=partial(full_text, value),
    )


def _unfolded(entry: Entry) -> Entry:
    """載入後連同下層一起展開。"""
    return replace(entry, expand=True, children=tuple(map(_unfolded, entry.children)))


TABLES_UNSUPPORTED = "此版 Thala 不支援資料表查詢，或查詢失敗"


def error_text(exc: Exception) -> str:
    """查詢失敗的一行說明。"""
    if isinstance(exc, TableQueryFailed):
        return TABLES_UNSUPPORTED
    text = describe_state(view_for_error(exc))
    return f"{text}：{exc.reason}" if isinstance(exc, ViewUnavailable) and exc.reason else text


def document_entries(data: Mapping[str, object], names: Mapping[str, str]) -> tuple[Entry, ...]:
    """一份回覆：第一列是整份原文，其後逐欄位列出。"""
    return (
        Entry(key="", label="完整內容", text=partial(full_text, data)),
        *(value_entry(key, value, names) for key, value in data.items()),
    )


# -- 執行環境（runtime_status） ------------------------------------------------

RUNTIME_NAMES = {
    "runtime_instance_id": "執行個體",
    "isolation": "隔離方式",
    "agents": "agent 可用性",
    "skills": "技能",
    "tick": "Core tick",
    "init": "啟動狀態",
    "gates": "派工閘門",
    "release": "版本",
    "refresh": "外部資料更新",
    "volumes": "磁碟",
    "api_budgets": "API 預算",
    "forge": "GitHub API",
    # 兩者都不含 planner job（thala-store facts.rs 的 load_repo_concurrency），與「N open · N job」不同。
    "active_claims_per_repo": "各 repo 有 builder／reviewer job 執行中的根 claim 數",
    "active_jobs_per_repo": "各 repo 執行中的 builder／reviewer job 數",
    "db_identity": "DB 身分",
}
#: 可用性緊接在模型後面，窄面板才看得到。
_AGENT_FIRST = ("agent_model", "label")


def _ordered(data: Mapping[str, object], first: tuple[str, ...]) -> dict[str, object]:
    """``first`` 的欄位移到最前面，其餘照原順序。"""
    return {key: data[key] for key in (*first, *data) if key in data}


def _core_warning(runtime: RuntimeSummary) -> str:
    """Core 停擺時放在摘要最前面：計數停在最後一次 tick，不能配上新的取得時間看起來像現況。"""
    warning = core_stale_warning(runtime.tick_unix, time.time())
    return f"⚠ {warning} · " if warning else ""


def _runtime_note(data: Mapping[str, object]) -> str:
    tick = data.get("tick")
    tick = tick if isinstance(tick, Mapping) else {}
    gates = data.get("gates")
    # 回覆含已解除的閘門（歷史）；只有沒有 closed_seq 的還在生效。
    held = [
        brief(gate.get("reason"))
        for gate in (gates if isinstance(gates, list) else ())
        if isinstance(gate, Mapping) and gate.get("closed_seq") is None
    ]
    return (
        f"{brief(tick.get('open_claims'))} open · {brief(tick.get('live_jobs'))} job · "
        f"閘門{' ' + '、'.join(held) if held else '無'}"
    )


def load_runtime(session: MonitorSession) -> Loaded:
    runtime = session.runtime_status()
    data = dict(runtime.raw)
    if isinstance(data.get("agents"), list):
        data["agents"] = [
            _ordered(agent, _AGENT_FIRST) if isinstance(agent, Mapping) else agent for agent in data["agents"]
        ]
    return Loaded(document_entries(data, RUNTIME_NAMES), _core_warning(runtime) + _runtime_note(data))


# -- 診斷（doctor） ------------------------------------------------------------

DOCTOR_NAMES = {
    "orphan_worktrees": "孤立 worktree",
    "residual_local_branches": "殘留本地分支",
    "temporary_refs": "暫存 ref",
    "candidate_refs": "候選 ref",
    "entries": "診斷項目",
    "volumes": "磁碟",
    "worktree_bytes": "worktree 佔用（bytes）",
    "thala_refs": "Thala ref",
}
#: monitor 的 doctor 不計算這兩項、固定回 0（thala-store facts.rs 的 load_doctor_facts），0 不是真實值。
_DOCTOR_NOT_COMPUTED = ("orphan_worktrees", "residual_local_branches")
NOT_COMPUTED = "未計算（monitor 固定回 0；實際值要看 Thala 的 doctor 指令）"
#: 只有 Thala 的 doctor 指令會加上的項目（thala-daemon cli.rs 的 store_doctor_entries）。
NOT_CHECKED = """\
monitor 的診斷不做下列檢查。沒有列出不代表沒有問題，要執行 Thala 的 doctor 指令才知道：

- state_witness_mismatch：資料表與 state witness 不符
- mutation_unattested：未經 store 的資料變更
- trigger_set_drift：稽核觸發器集合不符
- ops_receipt_mismatch：已簽收的 ops 紀錄被改寫
- break_glass_recorded：break-glass 尚未登記 follow-up issue
- merge_queue_closed_claim：merge queue 內有已結案的 claim"""


def load_doctor(session: MonitorSession) -> Loaded:
    data = dict(session.doctor())
    for key in _DOCTOR_NOT_COMPUTED:
        if data.get(key) == 0:
            data[key] = NOT_COMPUTED
    items = data.get("entries")
    entries = tuple(
        # 診斷項目是這一節的重點，載入後直接展開。
        replace(entry, expand=True) if entry.key == "entries" else entry
        for entry in document_entries(data, DOCTOR_NAMES)
    )
    notice = Entry(key="!", label="⚠ monitor 不檢查資料完整性（enter 看有哪些）", text=lambda: NOT_CHECKED)
    count = len(items) if isinstance(items, list) else MISSING
    return Loaded((notice, *entries), f"{count} 項 · 不含資料完整性檢查")


# -- 資料表（tables／table_rows） ------------------------------------------------

#: 常看的資料表的中文名稱；claim 與 job 的資料表照這個順序排在最前面，其餘照表名。
TABLE_NAMES = {
    "jobs": "工作",
    "job_results": "結果",
    "job_usage": "用量",
    "job_selection_traces": "選模紀錄",
    "specs": "規格",
    "authorization": "授權",
    "plans": "計畫",
    "decisions": "決定",
    "answer_requests": "回答",
    "evidence": "證據",
    "review_quality": "審查品質",
    "candidates": "候選成果",
    "git_operations": "Git 操作",
    "budget_ledger": "預算帳",
    "notifications": "事件",
}
NOT_PROVIDED = "未提供（有值，但 Thala 沒有傳回）"
#: 資料列的標籤裡，每一欄只取這麼多字，後面的欄位才看得到。
CELL_LIMIT = 40
#: 很長、又看不出差別的欄位，在標籤裡排到後面；第一欄（通常是主鍵）除外。
_LATE_COLUMNS = ("_id", "_identity", "_digest", "_json")

#: 一張表的查詢條件（欄名與值，要全部符合）；空的就是整張表。
Condition = tuple[tuple[str, object], ...]


def _table_label(table: str) -> str:
    return f"{TABLE_NAMES[table]} {table}" if table in TABLE_NAMES else table


def _row_note(row: TableRow, known: Mapping[str, object]) -> str:
    """一列的單行摘要；NULL 與 ``known``（上層已寫明的 claim 或 job）省略。"""
    cells = {**row.values, **dict.fromkeys(row.omitted, NOT_PROVIDED)}
    first = next(iter(cells), "")
    return " · ".join(
        f"{key}={brief(cells[key], key)[:CELL_LIMIT]}"
        for key in sorted(cells, key=lambda key: key != first and key.endswith(_LATE_COLUMNS))
        if cells[key] is not None and not (key in known and known[key] == cells[key])
    )


def _cell(name: str, value: object) -> object:
    """``*_json`` 欄的物件與清單解開成可展開的內容；其他照原樣（內容是 ``null`` 的字串不能變成 NULL）。"""
    if name.endswith("_json") and isinstance(value, str) and value[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def load_row(session: MonitorSession, table: str, rowid: int, known: Mapping[str, object]) -> Loaded:
    """重查一列，列出所有欄位；清單只留摘要，不留整頁內容。"""
    (page,) = session.table_rows([(table, {})], before=rowid + 1, limit=1)
    if isinstance(page, ThalaMonitorError):
        raise page
    if not page.rows or page.rows[0].rowid != rowid:
        return Loaded((), "這一列已不存在")
    (row,) = page.rows
    data = {name: _cell(name, value) for name, value in row.values.items()} | dict.fromkeys(row.omitted, NOT_PROVIDED)
    entries = (
        replace(entry, note="NULL") if entry.key in data and data[entry.key] is None else entry
        for entry in document_entries(data, {})
    )
    return Loaded(tuple(entries), _row_note(row, known))


def _merge_pages(
    table: str,
    found: Mapping[Condition, TablePage | ThalaMonitorError],
    known: Mapping[str, object],
    shown: int = 0,
    total: int | None = None,
) -> Loaded:
    """同一張表各個條件查到的頁合併成一頁：同一列只列一次，新到舊。``shown`` 是前面幾頁的筆數。"""
    rows: dict[int, TableRow] = {}
    floor = None
    for page in found.values():
        if isinstance(page, ThalaMonitorError):
            raise page
        rows.update((row.rowid, row) for row in page.rows)
        if page.next is not None:
            floor = page.next if floor is None else max(floor, page.next)
    # 還有下一頁的條件只查到它的 next；比它舊的列留給下一頁，才不會漏掉或重複。
    entries = [
        Entry(
            key=str(rowid),
            label=f"#{rowid}",
            note=_row_note(row, known),
            load=partial(load_row, table=table, rowid=rowid, known=known),
        )
        for rowid, row in sorted(rows.items(), reverse=True)
        if floor is None or rowid >= floor
    ]
    shown += len(entries)
    if floor is not None:
        more = partial(load_rows, table=table, conditions=tuple(found), known=known, before=floor, shown=shown)
        entries.append(Entry(key="↓", label="↓ 載入更舊的資料列", more=more))
    if floor is None:
        note = f"{shown:,} 筆"
    elif total is None:
        note = f"已載入 {shown:,} 筆，還有更舊的"
    else:
        note = f"{total:,} 筆，已載入 {shown:,} 筆"
    return Loaded(tuple(entries), note)


def load_rows(
    session: MonitorSession,
    table: str,
    conditions: tuple[Condition, ...],
    known: Mapping[str, object],
    before: int | None = None,
    shown: int = 0,
) -> Loaded:
    """一張表裡符合任一條件的列，新到舊的一頁；沒有條件就是整張表，另外標示目前的總筆數。"""
    counts = {} if conditions[0] else {info.name: info.rows for info in session.tables()}
    pages = session.table_rows([(table, dict(condition)) for condition in conditions], before)
    return _merge_pages(table, dict(zip(conditions, pages)), known, shown, counts.get(table))


def load_tables(session: MonitorSession) -> Loaded:
    tables = session.tables()
    entries = tuple(
        Entry(
            key=info.name,
            label=_table_label(info.name),
            note=f"{info.rows:,} 筆",
            load=partial(load_rows, table=info.name, conditions=((),), known={}),
        )
        for info in tables
    )
    return Loaded(entries, f"{len(tables)} 張（{sum(not info.rows for info in tables)} 張空表）")


#: 沒有 claim_id／job_id 欄、只以其他識別碼關聯的列：（來源表, 識別碼欄, 對方的欄名）。
#: 識別碼取自來源表已查到的列；對方是任何有該欄的表，不限定表名。
Link = tuple[str, str, tuple[str, ...]]
_LINKS: tuple[Link, ...] = (
    ("decisions", "decision_id", ("decision_id",)),
    ("decision_clock", "op_id", ("op_id",)),
    ("candidates", "candidate_id", ("parent_candidate_id", "child_candidate_id")),
    ("git_operations", "operation_id", ("operation_id",)),
    ("worktrees", "worktree_id", ("worktree_id",)),
    ("judgment_shadow_inputs", "shadow_id", ("shadow_id",)),
    ("isolation_incidents", "incident_id", ("incident_id",)),
    ("interventions", "intervention_id", ("intervention_id",)),
    ("interventions", "op_id", ("op_id",)),
)
_CLAIM_LINKS = (
    ("claims", "spec_id", ("spec_id",)),
    ("budgets", "budget_id", ("budget_id",)),
    *_LINKS,
)
#: 預算帳只有 bind 與 settle 帶 job_id；reserve、estimate、release 要靠預留碼。審查品質只帶 claim_id 與 evidence_id。
_JOB_LINKS = (
    ("evidence", "evidence_id", ("evidence_id",)),
    ("jobs", "reservation_id", ("reservation_id",)),
    ("job_api_reservations", "reservation_id", ("reservation_id",)),
    *_LINKS,
)


def _direct_conditions(columns: Sequence[str], scope: Mapping[str, object]) -> list[Condition]:
    """``scope`` 的欄位（claim_id，或 job_id 與 attempt）都齊全的條件，含帶前綴的，例如 ``origin_job_id`` 與
    ``origin_attempt``。job_id 與 attempt 缺一就不算：分不出是哪一次 attempt。"""
    first = next(iter(scope))
    prefixes = [name.removesuffix(first) for name in columns if name.endswith(first)]
    return [
        tuple((prefix + name, value) for name, value in scope.items())
        for prefix in prefixes
        if all(prefix + name in columns for name in scope)
    ]


def load_history(session: MonitorSession, scope: Mapping[str, object], links: tuple[Link, ...]) -> Loaded:
    """一個 claim 或一次 job attempt 在所有資料表裡的列；沒有資料的表不列。

    要查哪些表由 thala 回覆的欄名決定：先查直接帶有這些欄的表，再依查到的識別碼查關聯的表，直到沒有新的。
    """
    columns = {info.name: info.columns for info in session.tables() if info.rows}
    direct = {table: _direct_conditions(names, scope) for table, names in columns.items()}
    found: dict[str, dict[Condition, TablePage | ThalaMonitorError]] = {}
    cut: dict[str, str] = {}  # 關聯查不全的表 → 只查了最新一頁的來源表（隔幾層都一樣）
    wanted = [(table, condition) for table, conditions in direct.items() for condition in conditions]
    while wanted:
        pages = session.table_rows([(table, dict(condition)) for table, condition in wanted])
        for (table, condition), page in zip(wanted, pages):
            found.setdefault(table, {})[condition] = page
        wanted = []
        for source, column, targets in links:
            pages = [page for page in found.get(source, {}).values() if isinstance(page, TablePage)]
            values = dict.fromkeys(
                row.values.get(column)
                for page in pages
                for row in page.rows
                # claims 也會查到子 claim；只跟著這個 claim 自己的那一列。沒有這些欄的來源表整張都算。
                if all(row.values.get(name, value) == value for name, value in scope.items())
            )
            values.pop(None, None)
            for table, names in columns.items():
                related = [((target, value),) for target in targets if target in names for value in values]
                if table != source and related:
                    wanted += [(table, item) for item in related if item not in found.get(table, {})]
                    if not direct[table] and (source in cut or any(page.next is not None for page in pages)):
                        cut[table] = cut.get(source, source)

    entries = []
    for table, conditions in _ordered(dict(sorted(found.items())), tuple(TABLE_NAMES)).items():
        known = dict(cell for condition in direct[table] for cell in condition)
        try:
            loaded = _merge_pages(table, conditions, known)
        except ThalaMonitorError as exc:
            loaded = Loaded((), f"⚠ {error_text(exc)}")
        else:
            if not loaded.entries:
                continue
        # 寫在標籤而不是摘要：載入更舊的列之後，摘要會換成新的筆數。
        partly = f"（只含最新 {ROWS_PER_PAGE} 筆 {cut[table]} 關聯到的）" if table in cut else ""
        entries.append(Entry(key=table, label=_table_label(table) + partly, note=loaded.note, children=loaded.entries))
    return Loaded(tuple(entries), f"{len(entries)} 張有資料")


def _history_entry(what: str, scope: Mapping[str, object], links: tuple[Link, ...]) -> Entry:
    load = partial(load_history, scope=scope, links=links)
    return Entry(key="tables", label="資料表", note=f"展開列出各資料表裡{what}", load=load)


# -- claim（status＋next_step） ------------------------------------------------

CLAIM_NAMES = {
    "closure": "結案",
    "closure_unix": "結案時間",
    "closure_seq": "結案序號",
    "closed": "推導當下已結案（以 closure 為準）",
    "questions": "待回答",
    "progress": "進度",
    "rendered": "推導結果",
    "cost": "用量與成本",
    "fallback": "選模紀錄",
    "facts_seq": "推導依據的事實序號",
    "derived_unix": "推導時間",
    "view_stale": "推導後另有新事實",
    "running_jobs": "執行中",
    "pending_launch": "等待啟動",
    "launch_refusals": "啟動受阻",
    "pending_answers": "待處理的回答數",
    "recent_answer_outcomes": "回答的處理結果",
    "target_branch": "目標分支",
    "parent": "上層 claim",
    "root": "根 claim",
}
#: 結案後 view 仍留著當時的詢問（decision queue 不列），不能看起來像在等回答。
STALE_QUESTIONS = "結案前的詢問（已失效）"
#: 查不到 ``jobs`` 表時只列得出回覆提到的 job；已結案的 claim 通常一個都不會提到，要說明清楚。
JOBS_ARE_PARTIAL = f"只含這份回覆提到的 job；{TABLES_UNSUPPORTED}"
#: 先列要看的，其餘照回覆的順序。
_CLAIM_FIRST = ("closure", "questions", "progress", "rendered", "cost")


def _claim_note(view: ClaimView) -> str:
    """claim 列的次要文字；標記與 JOBS 相同。時間用絕對時間：瀏覽器不自動更新，「12s前」放著就不對了。"""
    marks = "".join(f"[{mark}] " for mark in _row_marks(view))
    if view.closed:
        when = f"結案 {brief(view.closure_unix, 'closure_unix')}"
    else:
        when = f"推導 {brief(view.derived_unix, 'derived_unix')}"
    identity = (part for part in (view.project, view.target_branch, view.issue) if part != MISSING)
    return marks + " · ".join((*identity, when))


def claim_entry(claim: str, note: str = "", known: Mapping[str, object] | None = None, expand: bool = False) -> Entry:
    load = partial(load_claim, claim=claim, known=known)
    return Entry(key=claim, label=claim, note=note, load=load, expand=expand, is_claim=True)


def _job_refs(value: object) -> Iterator[JobRef]:
    """回覆裡任何位置的 ``{job, attempt}``。"""
    ref = JobRef.parse(value)
    if ref is not None:
        yield ref
    if isinstance(value, Mapping):
        value = list(value.values())
    for item in value if isinstance(value, list) else ():
        yield from _job_refs(item)


def _mentioned_jobs(view: ClaimView, data: Mapping[str, object]) -> dict[JobRef, str]:
    """回覆提到的 job attempt 與它們的處境（執行中、等待啟動…）。"""
    roles: dict[JobRef, list[str]] = {}
    for job in view.jobs:
        reasons = f"（{'、'.join(job.refusals)}）" if job.refusals else ""
        roles.setdefault(job.ref, []).append(job.role_label + reasons)
    for ref in _job_refs(data):
        roles.setdefault(ref, [])
    return {ref: "、".join(items) for ref, items in roles.items()}


def _job_entry(claim: str, ref: JobRef, *notes: str) -> Entry:
    note = " · ".join(filter(None, notes))
    return Entry(key=ref.label, label=ref.label, note=note, load=partial(load_job, claim=claim, ref=ref))


def load_jobs(
    session: MonitorSession, claim: str, mentioned: Mapping[JobRef, str], before: int | None = None, shown: int = 0
) -> Loaded:
    """``jobs`` 表裡這個 claim 的所有 attempt，新到舊；claim 回覆提到的（``mentioned``）排在第一頁最前面。"""
    (page,) = session.table_rows([("jobs", {"claim_id": claim})], before)
    if isinstance(page, ThalaMonitorError):
        raise page
    notes: dict[JobRef, str] = {}
    for cells in (row.values for row in page.rows):
        ref = JobRef.parse({"job": cells.get("job_id"), "attempt": cells.get("attempt")})
        if ref is None:
            raise ThalaMonitorError("jobs 表沒有 job_id 與 attempt 欄")
        stage, persona, harness, model, state = (
            str(cells.get(name) or "")[:CELL_LIMIT]
            for name in ("stage_id", "persona", "agent_harness", "agent_model", "state")
        )
        agent = "/".join(filter(None, (harness, model)))
        notes[ref] = " · ".join(filter(None, (stage, persona, agent, state)))
    refs = [*(mentioned if before is None else ()), *(ref for ref in notes if ref not in mentioned)]
    entries = [_job_entry(claim, ref, mentioned.get(ref, ""), notes.get(ref, "")) for ref in refs]
    shown += len(entries)
    if page.next is None:
        return Loaded(tuple(entries), f"{shown} 個")
    more = partial(load_jobs, claim=claim, mentioned=mentioned, before=page.next, shown=shown)
    entries.append(Entry(key="↓", label="↓ 載入更舊的 job", more=more))
    return Loaded(tuple(entries), f"已載入 {shown} 個，還有更舊的")


def load_claim(session: MonitorSession, claim: str, known: Mapping[str, object] | None = None) -> Loaded:
    """``status`` 與 ``next_step`` 合併成一份（重複的欄位出自同一份 view）。

    ``known`` 是 ``recent_closures`` 已給的結案摘要：view 損壞或不存在時仍看得到結案內容。
    """
    data = dict(known or {})
    problem: tuple[Entry, ...] = ()
    try:
        data.update(session.next_step(claim))  # 先查：中途結案的話，後查的 status 會帶 closure
        for status in session.status(claim).claims:
            data.update(status.raw)
    except MonitorReplyError as exc:
        if known is None:
            raise
        reason = error_text(exc)
        problem = (Entry(key="!", label=f"⚠ 只有結案摘要：{reason}", text=lambda: reason),)
    status = ClaimStatus.parse({**data, "claim": claim})
    closed = status.closure is not None
    raw_questions = data.get("questions")
    questions = tuple(DecisionItem.parse([claim, item]) for item in raw_questions or () if not closed)
    view = build_claim_view(status, questions, {}, time.time())

    data = _ordered(data, _CLAIM_FIRST)
    names = {**CLAIM_NAMES, "questions": STALE_QUESTIONS} if closed else CLAIM_NAMES
    full, *fields = document_entries(data, names)
    entries = [
        _unfolded(entry) if entry.key == "closure" else replace(entry, expand=entry.key == "questions" and not closed)
        for entry in fields
    ]
    mentioned = _mentioned_jobs(view, data)
    try:
        jobs = load_jobs(session, claim, mentioned)
    except ThalaMonitorError:
        partial_list = tuple(_job_entry(claim, ref, role) for ref, role in mentioned.items())
        jobs = Loaded(partial_list, f"{len(partial_list)} 個 · {JOBS_ARE_PARTIAL}")
    job_list = Entry(
        key="jobs", label="job", note=jobs.note, children=jobs.entries, text=lambda: jobs.note, expand=True
    )
    history = _history_entry("這個 claim 的資料列（各次 attempt 的結果等在 job 底下）", {"claim_id": claim}, _CLAIM_LINKS)
    return Loaded((*problem, full, job_list, history, *entries), _claim_note(view))


# -- job（inspect） ------------------------------------------------------------

JOB_NAMES = {
    "job": "工作內容",
    "runtime": "執行紀錄",
    "results": "結果",
    "usage": "用量",
    "trace": "選模紀錄",
    "isolation_suspect": "曾有隔離事故",
    "terminal_unix": "結果入庫時間",
}


def _outcome(results: object) -> tuple[str, ...]:
    """最後一筆結果的結論：``completed`` 或 ``failed: 失敗類別``，結束碼不是 0 時附上；還沒有結果時為空。"""
    last = results[-1] if isinstance(results, list) and results else None
    if not isinstance(last, Mapping):
        return ()
    outcome, code = ReasonTag.parse(last.get("outcome")), last.get("terminal_exit")
    # completed 的內容是整份輸出，不放進標籤。
    text = outcome.kind if outcome.kind == "completed" or not outcome.detail else f"{outcome.kind}: {outcome.detail}"
    return (text, f"exit {code}") if code else (text,)


def load_job(session: MonitorSession, claim: str, ref: JobRef) -> Loaded:
    history = _history_entry("這次 attempt 的資料列", {"job_id": ref.job, "attempt": ref.attempt}, _JOB_LINKS)
    try:
        reply = session.inspect(claim, ref)
    except ThalaMonitorError as exc:  # 例如整份超過單行上限、逾時；資料表展開時另外連線查，仍看得到
        reason = error_text(exc)
        return Loaded((Entry(key="!", label=f"⚠ {reason}", text=lambda: reason), history), "⚠ 讀不到執行內容")
    data = reply["job"]
    detail = JobDetail.parse(ref, reply)
    parts = (*_outcome(data.get("results")), detail.stage, detail.persona, detail.agent_model, detail.state)
    full, *fields = document_entries(data, JOB_NAMES)
    return Loaded((full, history, *fields), " · ".join(part or MISSING for part in parts))


# -- claim 清單 ----------------------------------------------------------------


def load_questions(session: MonitorSession) -> Loaded:
    """待回答一律取自 decision queue；view 裡的詢問在結案後不會清掉。"""
    items = session.decision_queue()

    def fields(question: object) -> tuple[Entry, ...]:
        if isinstance(question, Mapping):
            return document_entries(question, {})
        return (Entry(key="", label="完整內容", text=partial(full_text, question)),)

    entries = tuple(
        Entry(
            key=brief([item.claim, item.raw]),
            label=item.claim,
            note=summarize(item.raw),
            children=(*fields(item.raw), claim_entry(item.claim, "claim 細節")),
            is_claim=True,
        )
        for item in items
    )
    claims = len({item.claim for item in items})
    return Loaded(entries, f"{len(items)} 題" + (f"（{claims} 個 claim）" if claims != len(items) else ""))


def load_open_claims(session: MonitorSession) -> Loaded:
    snapshot = session.status()
    claims = build_jobs_view(snapshot, session.decision_queue()).open_claims
    counted = snapshot.runtime.open_claims
    # status 不列 view 還沒推導或損壞的 claim；計數不同時註明，不讓它們無聲消失。
    differs = f"（Core 計數 {counted}）" if counted not in (None, len(claims)) else ""
    note = f"{_core_warning(snapshot.runtime)}{len(claims)} 件{differs}"
    return Loaded(tuple(claim_entry(view.claim, _claim_note(view)) for view in claims), note)


#: 每頁件數，也是 thala 的 ``recent_closures`` 上限。
CLOSURES_PER_PAGE = 100


def load_closed_claims(session: MonitorSession, before: tuple[int, int] | None = None, shown: int = 0) -> Loaded:
    """全部已結案 claim，新到舊逐頁載入；``shown`` 是前面幾頁的件數。"""
    page = session.recent_closures(CLOSURES_PER_PAGE, before)
    now = time.time()
    entries = [
        claim_entry(
            item.claim,
            _claim_note(build_claim_view(ClaimStatus.parse(item.raw), (), {}, now)),
            known=item.raw,
        )
        for item in page.closures
    ]
    shown += len(entries)
    if page.next is None:
        return Loaded(tuple(entries), f"共 {shown} 件")
    older = Entry(
        key="↓",
        label=f"↓ 載入更早 {CLOSURES_PER_PAGE} 件",
        more=partial(load_closed_claims, before=page.next, shown=shown),
    )
    return Loaded((*entries, older), f"已載入 {shown} 件，還有更早的")


#: 瀏覽器最上層的各節；展開時才查詢。
SECTIONS = (
    Entry(key="runtime_status", label="執行環境", load=load_runtime),
    Entry(key="doctor", label="診斷", load=load_doctor),
    Entry(key="decision_queue", label="待回答", load=load_questions),
    Entry(key="open", label="未結案 claim", load=load_open_claims),
    Entry(key="closed", label="已結案 claim", load=load_closed_claims),
    Entry(key="tables", label="資料表", load=load_tables),
)
