"""Thala 瀏覽器（``m``）的節點內容：monitor 回覆 → ``Entry``。純函式，不碰 widget。

- 欄位照 thala 給的順序逐項列出，認不得的欄位也列出；標籤只是摘要，完整內容在全文。
- 有 ``load`` 的節點展開時才查詢；沒有子節點的列按 enter 看 ``text()`` 全文。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, replace
from functools import partial
from typing import Callable, Mapping

from paulshaclaw.thala.monitor import MonitorSession
from paulshaclaw.thala.view import MISSING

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
    text: Callable[[], str] | None = None
    expand: bool = False


@dataclass(frozen=True)
class Loaded:
    """一次查詢的結果：子節點，以及要顯示在該節點上的摘要。"""

    entries: tuple[Entry, ...]
    note: str = ""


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
    if isinstance(value, Mapping):
        if value.keys() == {"job", "attempt"}:
            return f"{value['job']}#{value['attempt']}"
        if value.keys() == {"harness", "model"}:
            return f"{value['harness']}/{value['model']}"
    if value in ({}, []):
        return "無"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def summarize(value: object) -> str:
    """清單項目與物件的單行摘要；沒有值的欄位省略（全文仍看得到）。"""
    if isinstance(value, Mapping) and value:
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
            Entry(key=str(index), label=summarize(item), text=partial(full_text, item))
            for index, item in enumerate(value)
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
    "active_claims_per_repo": "各 repo 進行中 claim",
    "active_jobs_per_repo": "各 repo 執行中 job",
    "db_identity": "DB 身分",
}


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
    data = session.runtime_status().raw
    return Loaded(document_entries(data, RUNTIME_NAMES), _runtime_note(data))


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
    return Loaded(entries, f"{len(items) if isinstance(items, list) else MISSING} 項")


#: 瀏覽器最上層的各節；展開時才查詢。
SECTIONS = (
    Entry(key="runtime_status", label="執行環境", load=load_runtime),
    Entry(key="doctor", label="診斷", load=load_doctor),
)
