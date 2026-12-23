"""Thala 瀏覽器的節點內容（純函式）：monitor 回覆 → Entry。"""
from __future__ import annotations

import json
import time

from paulshaclaw.cockpit.thala_entries import (
    LABEL_LIMIT,
    SECTIONS,
    Entry,
    clean_line,
    clean_text,
    full_text,
    load_doctor,
    load_runtime,
    value_entry,
)
from paulshaclaw.thala.monitor import ThalaMonitorClient
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, doctor_view, runtime_view


def _load(loader, **state):
    with FakeMonitorServer(FakeMonitorState(**state)) as server:
        with ThalaMonitorClient(server.path).session() as session:
            return loader(session)


def _by_key(entries) -> dict[str, Entry]:
    return {entry.key: entry for entry in entries}


def _row(entry: Entry) -> str:
    return f"{entry.label}  {entry.note}".rstrip()


# -- 執行環境 -----------------------------------------------------------------


def _runtime(**overrides):
    return {
        **runtime_view(open_claims=2, tick_unix=1_700_000_000),
        "gates": [
            {"reason": "drain", "opened_seq": 1, "closed_seq": 5, "detail": "舊的"},
            {"reason": "disk_critical", "opened_seq": 9, "closed_seq": None, "detail": "磁碟不足"},
        ],
        **overrides,
    }


def test_runtime_lists_every_field_in_order_including_unknown_ones() -> None:
    runtime = _runtime(future_field={"answer": 42}, future_flag=True)
    loaded = _load(load_runtime, runtime=runtime)
    full, *fields = loaded.entries
    assert [entry.key for entry in fields] == list(runtime)
    entries = _by_key(fields)
    assert _row(entries["runtime_instance_id"]) == "執行個體 runtime_instance_id  rt-a"
    assert _row(entries["future_flag"]) == "future_flag  true"
    assert [_row(child) for child in entries["future_field"].children] == ["answer  42"]
    # 第一列是整份原文：任何欄位都查得到。
    assert json.loads(full.text()) == runtime


def test_runtime_note_summarises_open_claims_jobs_and_only_open_gates() -> None:
    assert _load(load_runtime, runtime=_runtime()).note == "2 open · 0 job · 閘門 disk_critical"
    assert _load(load_runtime, runtime=_runtime(gates=[])).note == "2 open · 0 job · 閘門無"
    # 沒有 tick（Core 未起）或形狀不是預期的：顯示 --，不當掉。
    assert _load(load_runtime, runtime=_runtime(tick=None, gates="?")).note == "-- open · -- job · 閘門無"


# -- 診斷 ---------------------------------------------------------------------


def test_doctor_fields_the_monitor_never_computes_are_not_shown_as_zero() -> None:
    loaded = _load(load_doctor, doctor=doctor_view(temporary_refs=0, candidate_refs=3))
    full, *fields = loaded.entries
    entries = _by_key(fields)
    for key in ("orphan_worktrees", "residual_local_branches"):
        assert "未計算" in entries[key].note
        assert "未計算" in json.loads(full.text())[key]
    # 真的有計算的 0 照常顯示。
    assert entries["temporary_refs"].note == "0"
    assert entries["candidate_refs"].note == "3"


def test_doctor_fields_show_the_real_value_once_the_monitor_computes_them() -> None:
    entries = _by_key(_load(load_doctor, doctor=doctor_view(orphan_worktrees=2)).entries)
    assert entries["orphan_worktrees"].note == "2"


def test_doctor_items_are_expanded_and_open_their_full_text() -> None:
    items = [
        {"kind": "tick_slow", "claim": None, "job": None, "detail": "連續 3 次 tick 超過 5 秒"},
        {"kind": "future_kind", "claim": "claim-a", "job": {"job": "job-1", "attempt": 2}, "detail": "x"},
    ]
    loaded = _load(load_doctor, doctor=doctor_view(entries=items))
    assert loaded.note == "2 項"
    entry = _by_key(loaded.entries)["entries"]
    assert entry.expand
    first, second = entry.children
    assert first.label == "kind=tick_slow · detail=連續 3 次 tick 超過 5 秒"
    assert second.label == "kind=future_kind · claim=claim-a · job=job-1#2 · detail=x"
    # 標籤省略沒有值的欄位；全文保留。
    assert json.loads(first.text()) == items[0]


# -- 通用欄位 -----------------------------------------------------------------


def test_containers_expand_and_empty_values_are_visible_leaves() -> None:
    entry = value_entry("root", {"none": None, "list": [], "map": {}, "digests": [["skill", "abc"]]})
    children = _by_key(entry.children)
    assert children["none"].note == "--"
    assert children["list"].note == children["map"].note == "無"
    assert not children["list"].children
    assert children["digests"].note == "1 項"
    assert children["digests"].children[0].label == "skill · abc"


def test_unix_seconds_are_shown_as_local_time_but_kept_raw_in_the_full_text() -> None:
    entry = value_entry("tick_unix", 1_700_000_000)
    assert entry.note == time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_700_000_000))
    assert entry.text() == "1700000000"
    # 超出範圍的值不得讓整個節點失敗。
    assert value_entry("tick_unix", 10**30).note == str(10**30)
    assert value_entry("tick_unix", None).note == "--"


def test_agent_model_and_job_refs_are_compact_in_labels() -> None:
    entry = value_entry("agents", [{"agent_model": {"harness": "codex", "model": "m-1"}, "verified": False}])
    assert entry.children[0].label == "agent_model=codex/m-1 · verified=false"


def test_labels_strip_control_characters_and_are_bounded() -> None:
    assert clean_line("a\x1b[31mb\x9bc\nd\te\ud800") == "a[31mbc d e"
    assert len(clean_line("x" * 200_000)) == LABEL_LIMIT


def test_full_text_keeps_newlines_and_strips_other_control_characters() -> None:
    assert clean_text("第一行\r\n\t第二行\x1b[2J\x00\x85") == "第一行\n\t第二行[2J"


def test_full_text_breaks_escaped_newlines_so_long_strings_stay_readable() -> None:
    text = full_text({"goal": "第一行\n第二行", "path": "C:\\new"})
    assert text.splitlines() == ["{", '  "goal": "第一行', '    第二行",', '  "path": "C:\\\\new"', "}"]
    # 字串本身就是全文時原樣顯示。
    assert full_text("第一行\n第二行") == "第一行\n第二行"


def test_sections_are_lazy() -> None:
    assert [(entry.label, entry.children) for entry in SECTIONS] == [("執行環境", ()), ("診斷", ())]
    assert all(entry.load is not None for entry in SECTIONS)
