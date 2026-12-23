"""Thala 瀏覽器的節點內容（純函式）：monitor 回覆 → Entry。"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager

import pytest

from paulshaclaw.cockpit.thala_entries import (
    JOBS_ARE_PARTIAL,
    LABEL_LIMIT,
    NOT_PROVIDED,
    SECTIONS,
    TABLES_UNSUPPORTED,
    Entry,
    Loaded,
    clean_line,
    clean_text,
    error_text,
    full_text,
    load_claim,
    load_closed_claims,
    load_doctor,
    load_job,
    load_open_claims,
    load_questions,
    load_runtime,
    load_tables,
    value_entry,
)
from paulshaclaw.thala.monitor import JobRef, NotFound, TableQueryFailed, ThalaMonitorClient, ViewUnavailable
from thala_fake_monitor import (
    OMITTED,
    FakeMonitorServer,
    FakeMonitorState,
    claim_status,
    closure_view,
    doctor_view,
    job_inspect,
    runtime_view,
    table,
)


@contextmanager
def _session(server=None, **state):
    with server or FakeMonitorServer(FakeMonitorState(**state)) as server:
        with ThalaMonitorClient(server.path).session() as session:
            yield session


def _load(loader, **state):
    with _session(**state) as session:
        return loader(session)


def _by_key(entries) -> dict[str, Entry]:
    return {entry.key: entry for entry in entries}


def _row(entry: Entry) -> str:
    return f"{entry.label}  {entry.note}".rstrip()


# -- 執行環境 -----------------------------------------------------------------


def _runtime(**overrides):
    return {
        **runtime_view(open_claims=2),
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


def _stopped_core(minutes: int, open_claims: int = 5) -> dict:
    return runtime_view(open_claims=open_claims, tick_unix=int(time.time()) - minutes * 60)


def test_counts_from_a_stopped_core_are_marked_as_old() -> None:
    """Core 停了 daemon 仍照常回覆：計數停在最後一次 tick，不能配上新的取得時間看起來像現況。"""
    warning = "⚠ Core 已 180 分鐘沒有 tick，資料可能過時 · "
    assert _load(load_runtime, runtime=_stopped_core(180)).note == f"{warning}5 open · 0 job · 閘門無"
    loaded = _load(load_open_claims, claims=_open_claims(), runtime=_stopped_core(180))
    assert loaded.note == f"{warning}3 件（Core 計數 5）"
    # 剛錯過幾次 tick 不算停擺（門檻與 JOBS 相同）。
    assert _load(load_runtime, runtime=_stopped_core(2)).note == "5 open · 0 job · 閘門無"


def test_agent_availability_comes_right_after_the_model() -> None:
    """窄面板只看得到列首；是否可用要緊接在模型後面，判定時間要能讀。"""
    agent = {
        "agent_model": {"harness": "codex", "model": "m-1"},
        "subscription": "sub-a",
        "decision": "unavailable_doctor",
        "label": "不可用",
        "verified": False,
        "discovery": None,
        "observed_unix": 1_700_000_000,
    }
    loaded = _load(load_runtime, runtime=_runtime(agents=[agent, "future"]))
    item, unknown = _by_key(loaded.entries)["agents"].children
    assert item.label.startswith("agent_model=codex/m-1 · label=不可用 · ")
    assert {child.key for child in item.children} == set(agent)
    assert _row(_by_key(item.children)["observed_unix"]).startswith("observed_unix  2023-11-1")
    assert unknown.label == "future"


def test_per_repo_counters_say_which_jobs_they_count() -> None:
    """Thala 只計有 builder／reviewer job 在執行的根 claim；不是未結案的 claim 數。"""
    runtime = _runtime(active_claims_per_repo={"owner/repo-a": 1}, active_jobs_per_repo={"owner/repo-a": 2})
    entries = _by_key(_load(load_runtime, runtime=runtime).entries)
    assert _row(entries["active_claims_per_repo"]) == (
        "各 repo 有 builder／reviewer job 執行中的根 claim 數 active_claims_per_repo  owner/repo-a=1"
    )
    assert entries["active_jobs_per_repo"].label == "各 repo 執行中的 builder／reviewer job 數 active_jobs_per_repo"


# -- 診斷 ---------------------------------------------------------------------


def test_doctor_fields_the_monitor_never_computes_are_not_shown_as_zero() -> None:
    loaded = _load(load_doctor, doctor=doctor_view(temporary_refs=0, candidate_refs=3))
    _, full, *fields = loaded.entries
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


def test_doctor_says_which_checks_the_monitor_does_not_run() -> None:
    """完整性檢查只有 Thala 的 doctor 指令會做；沒有項目不等於沒有問題。"""
    loaded = _load(load_doctor)
    assert loaded.note == "0 項 · 不含資料完整性檢查"
    notice = loaded.entries[0]
    assert notice.label.startswith("⚠ monitor 不檢查資料完整性")
    for kind in (
        "state_witness_mismatch",
        "mutation_unattested",
        "trigger_set_drift",
        "ops_receipt_mismatch",
        "break_glass_recorded",
        "merge_queue_closed_claim",
    ):
        assert kind in notice.text()


def test_doctor_items_are_expanded_and_open_their_full_text() -> None:
    items = [
        {"kind": "tick_slow", "claim": None, "job": None, "detail": "連續 3 次 tick 超過 5 秒"},
        {"kind": "future_kind", "claim": "claim-a", "job": {"job": "job-1", "attempt": 2}, "detail": "x"},
    ]
    loaded = _load(load_doctor, doctor=doctor_view(entries=items))
    assert loaded.note.startswith("2 項 · ")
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
    assert _row(children["digests"].children[0]) == "skill · abc"


def test_list_items_expand_field_by_field() -> None:
    """清單項目的單行摘要放不下時，後面的欄位要看得到，不能只剩原始 JSON。"""
    item = {"binding": {"digest": "0" * 400}, "outcome": {"failed": "timeout"}, "at_unix": 1_700_000_000}
    (entry,) = value_entry("results", [item]).children
    assert entry.note == ""
    fields = _by_key(entry.children)
    assert _row(fields["outcome"]) == "outcome  failed=timeout"
    assert fields["at_unix"].note.startswith("2023-11-1")
    assert json.loads(entry.text()) == item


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
    labels = ["執行環境", "診斷", "待回答", "未結案 claim", "已結案 claim", "資料表"]
    assert [entry.label for entry in SECTIONS] == labels
    assert all(entry.load is not None and not entry.children for entry in SECTIONS)


# -- 待回答 --------------------------------------------------------------------


def test_every_waiting_question_is_listed_in_full_with_its_claim() -> None:
    queue = [
        ["claim-a", {"resolve_blocked": {"retry_exhausted": "build"}}],
        ["claim-a", {"finding_disposition": {"evidence": "ev-1", "finding": "長" * 1_000}}],
        ["claim-b", {"future_question": {"x": [1, 2]}}],
        ["claim-c", "future_unit_question"],
    ]
    claims = [claim_status("claim-b", repo="owner/repo-b")]
    with _session(queue=queue, claims=claims) as session:
        loaded = load_questions(session)
        assert loaded.note == "4 題（3 個 claim）"
        assert [entry.label for entry in loaded.entries] == ["claim-a", "claim-a", "claim-b", "claim-c"]
        assert len({entry.key for entry in loaded.entries}) == 4
        blocked, finding, future, unit = loaded.entries
        assert blocked.note == 'resolve_blocked={"retry_exhausted":"build"}'
        assert unit.note == "future_unit_question"
        for entry, (_, question) in zip(loaded.entries, queue):
            assert full_text(question) == entry.children[0].text()
        body = _by_key(finding.children)["finding_disposition"]
        assert _by_key(body.children)["finding"].text() == "長" * 1_000
        # 最後一列直接展開該 claim 的細節。
        assert _row(future.children[-1]) == "claim-b  claim 細節"
        assert "repo-b" in future.children[-1].load(session).note
    assert _load(load_questions, queue=[]).note == "0 題"
    assert _load(load_questions, queue=queue[2:]).note == "2 題"


# -- 未結案 claim ----------------------------------------------------------------


def _open_claims():
    return [
        claim_status("claim-idle", repo="owner/repo-a", target_branch="main", issue="owner/repo-a#1"),
        claim_status("claim-run", running_jobs=[{"job": "job-1", "attempt": 2}]),
        claim_status("claim-ask", rendered={"actions": [], "blocked_reasons": [{"retry_exhausted": "build"}]}),
        claim_status("claim-done", closure={"done": {"merge_commit": "abc"}}, closure_unix=1_700_000_000),
    ]


QUEUE = [["claim-ask", {"resolve_blocked": {"retry_exhausted": "build"}}]]


def test_open_claims_use_the_same_order_and_marks_as_jobs() -> None:
    """推導時間寫絕對時間：瀏覽器不自動更新，「12s前」放著就不對了。"""
    loaded = _load(load_open_claims, claims=_open_claims(), queue=QUEUE, runtime=runtime_view(open_claims=3))
    derived = "推導 " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_000))
    assert loaded.note == "3 件"
    assert [entry.key for entry in loaded.entries] == ["claim-ask", "claim-run", "claim-idle"]
    assert all(entry.load is not None for entry in loaded.entries)
    asked, running, idle = loaded.entries
    assert asked.note == f"[待主 agent 回答] [需 cancel 或調整授權] {derived}"
    assert running.note == f"[執行中] {derived}"
    assert idle.note == f"repo-a · main · owner/repo-a#1 · {derived}"


def test_open_claims_missing_from_status_are_pointed_out() -> None:
    """status 略過 view 還沒推導或損壞的 claim；與 Core 的計數不同時要看得出來。"""
    loaded = _load(load_open_claims, claims=_open_claims(), runtime=runtime_view(open_claims=5))
    assert loaded.note == "3 件（Core 計數 5）"


# -- 已結案 claim ----------------------------------------------------------------


def test_all_closed_claims_are_reachable_page_by_page_without_duplicates() -> None:
    closures = [closure_view(f"claim-{seq:03d}", seq) for seq in range(250)]
    notes, keys, pages = [], [], []
    with _session(closures=closures) as session:
        loader = load_closed_claims
        while loader is not None:
            loaded = loader(session)
            *claims, last = loaded.entries
            loader = last.more
            if loader is None:
                claims.append(last)
            else:
                assert last.label == "↓ 載入更早 100 件"
            pages.append(len(claims))
            keys.extend(entry.key for entry in claims)
            notes.append(loaded.note)
    assert pages == [100, 100, 50]
    assert keys == [f"claim-{seq:03d}" for seq in reversed(range(250))]
    assert notes == ["已載入 100 件，還有更早的", "已載入 200 件，還有更早的", "共 250 件"]
    assert _load(load_closed_claims).note == "共 0 件"


def test_closed_claims_show_how_and_when_they_closed() -> None:
    closures = [
        closure_view("claim-done", 3, issue="owner/repo-a#3"),
        closure_view("claim-reject", 2, closure={"reject": {"reason": "不需要", "decided_by": "decision-1"}}),
        closure_view("claim-old", 1, closure={"reject": {"reason": "x", "decided_by": "cancel-1"}}, closure_unix=None),
    ]
    done, reject, cancel = _load(load_closed_claims, closures=closures).entries
    closed_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_700_000_003))
    assert done.note == f"[已結案（done）] repo-a · main · owner/repo-a#3 · 結案 {closed_at}"
    assert reject.note.startswith("[已結案（reject）] repo-a · main · 結案 ")
    assert cancel.note == "[已結案（cancel）] repo-a · main · 結案 --"


# -- claim 細節 ------------------------------------------------------------------


def _claim(claim: str = "claim-a", known=None, **state):
    return _load(lambda session: load_claim(session, claim, known), **state)


def _document(loaded) -> dict:
    """「完整內容」一列的原文。"""
    (entry,) = [entry for entry in loaded.entries if entry.label == "完整內容"]
    return json.loads(entry.text())


def test_claim_detail_has_every_field_of_status_and_next_step() -> None:
    status = claim_status(
        "claim-a",
        repo="owner/repo-a",
        cost={"claim_tokens": 1_204_331},
        future_field={"answer": 42},
        recent_answer_outcomes=["applied"],
    )
    progress = {"criteria": {"satisfied": 2, "total": 5}}
    queue = [*QUEUE, ["claim-a", {"final_approval": "ship-1"}]]
    loaded = _claim(claims=[status], queue=queue, progress={"claim-a": progress})
    document = _document(loaded)
    assert document == {**status, "questions": [{"final_approval": "ship-1"}], "progress": progress}
    entries = _by_key(loaded.entries)
    assert set(document) <= set(entries)
    assert _row(entries["cost"]) == "用量與成本 cost  claim_tokens=1204331"
    assert _row(entries["future_field"]) == "future_field  answer=42"
    assert _row(entries["questions"]) == "待回答 questions  1 項"
    assert entries["questions"].expand
    assert entries["questions"].children[0].label == "final_approval=ship-1"
    assert not entries["questions"].children[0].expand  # 每題一列；內容很長的題目不佔滿畫面
    assert loaded.note.startswith("[待主 agent 回答] repo-a · 推導 ")


@pytest.mark.parametrize(
    ("closure", "field", "value"),
    [
        ({"done": {"ship_candidate": "ship-1", "merge_commit": "c" * 40}}, "merge_commit", "c" * 40),
        ({"reject": {"reason": "理由\n" * 500, "decided_by": "decision-1"}}, "reason", "理由\n" * 500),
    ],
)
def test_closure_of_a_closed_claim_is_unfolded_and_complete(closure, field, value) -> None:
    status = claim_status("claim-a", closure=closure, closure_unix=1_700_000_000)
    entry = _by_key(_claim(claims=[status]).entries)["closure"]
    (variant,) = entry.children
    assert entry.expand and variant.expand
    assert _by_key(variant.children)[field].text() == value


def test_questions_left_in_a_closed_claims_view_are_not_presented_as_waiting() -> None:
    """結案後 view 仍留著舊詢問：不標「待主 agent 回答」、不展開，並註明已失效；內容仍查得到。"""
    status = claim_status("claim-a", closure={"reject": {"reason": "不做", "decided_by": "d-1"}}, view_stale=True)
    loaded = _claim(claims=[status], questions={"claim-a": [{"final_approval": "ship-1"}]})
    assert loaded.note.startswith("[已結案（reject）]")
    assert "待主 agent 回答" not in loaded.note
    entry = _by_key(loaded.entries)["questions"]
    assert entry.label == "結案前的詢問（已失效） questions"
    assert not entry.expand
    assert entry.children[0].label == "final_approval=ship-1"


def test_closed_claim_without_a_usable_view_still_shows_its_closure() -> None:
    known = closure_view("claim-a", 7, closure={"reject": {"reason": "不做", "decided_by": "d-1"}})
    # 結案摘要獨有的欄位（closure_seq）與 status 的欄位合併。
    merged = _document(_claim(known=known, claims=[claim_status("claim-a", closure=known["closure"])]))
    assert merged["closure_seq"] == 7 and "rendered" in merged

    server = FakeMonitorServer(FakeMonitorState(closures=[known]))
    server.overrides["next_step"] = lambda query: {
        "error": {"view_unavailable": {"claim": query["claim"], "reason": "unknown field `x`"}}
    }
    with _session(server) as session:
        (entry,) = load_closed_claims(session).entries
        loaded = entry.load(session)
        with pytest.raises(ViewUnavailable):
            load_claim(session, "claim-a")
    problem, *_ = loaded.entries
    assert problem.label.startswith("⚠ 只有結案摘要") and "unknown field `x`" in problem.text()
    assert _document(loaded) == known
    assert loaded.note.startswith("[已結案（reject）] repo-a · main · 結案 ")


def test_unknown_claim_raises_so_the_node_shows_the_error() -> None:
    with pytest.raises(NotFound):
        _claim("claim-x")
    assert "not_found" in error_text(NotFound())


def test_claim_detail_lists_every_job_mentioned_in_the_reply_once() -> None:
    def ref(job: str, attempt: int = 1) -> dict:
        return {"job": job, "attempt": attempt}

    status = claim_status(
        "claim-a",
        running_jobs=[ref("job-run", 2)],
        pending_launch=[ref("job-wait")],
        launch_refusals=[[ref("job-wait"), ["job_not_current"]], [ref("job-old"), ["reservation_invalid"]]],
        rendered={
            "actions": [],
            "waiting_conditions": [{"running_job": ref("job-run", 2)}],
            "blocked_reasons": [{"isolation_incident": {"job": ref("job-leak"), "kind": "k"}}],
        },
    )
    jobs = _by_key(_claim(claims=[status]).entries)["jobs"]
    assert jobs.note.startswith("4 個 · ") and jobs.note.endswith(JOBS_ARE_PARTIAL)
    assert jobs.expand
    assert [_row(child) for child in jobs.children] == [
        "job-run#2  執行中",
        "job-wait#1  等待啟動、啟動受阻（job_not_current）",
        "job-old#1  啟動受阻（歷史 attempt）（reservation_invalid）",
        "job-leak#1",
    ]
    assert all(child.load is not None for child in jobs.children)
    # 一個都沒提到時也要說明清單不完整，不能看起來像沒跑過 job。
    none = _by_key(_claim(claims=[claim_status("claim-a")]).entries)["jobs"]
    assert none.note == none.text() == f"0 個 · {JOBS_ARE_PARTIAL}"


# -- job 細節 --------------------------------------------------------------------


def _job_state(detail) -> dict:
    status = claim_status("claim-a", running_jobs=[{"job": "job-1", "attempt": 1}])
    return {"claims": [status], "jobs": {("claim-a", "job-1", 1): detail}}


def test_job_detail_shows_the_whole_inspect_reply() -> None:
    detail = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
    detail["results"] = [{"outcome": {"completed": {"payload": {"summary": "x" * 160_000}}}, "terminal_exit": 0}]
    detail["usage"] = {"input_tokens": 1_000, "output_tokens": 20}
    detail["trace"] = {"selected": {"harness": "codex", "model": "m-1"}, "skipped": []}
    detail["future_field"] = [1]
    with _session(**_job_state(detail)) as session:
        jobs = _by_key(load_claim(session, "claim-a").entries)["jobs"]
        loaded = jobs.children[0].load(session)
    assert loaded.note == "completed · build · builder · codex/m-1 · launched"
    assert _document(loaded) == detail
    entries = _by_key(loaded.entries)
    assert [entry.key for entry in loaded.entries] == ["", "tables", *detail]
    assert _row(entries["usage"]) == "用量 usage  input_tokens=1000 · output_tokens=20"
    assert _row(_by_key(entries["trace"].children)["selected"]) == "selected  codex/m-1"
    assert json.loads(entries["results"].children[0].text()) == detail["results"][0]


@pytest.mark.parametrize(
    ("results", "outcome"),
    [
        ([{"outcome": {"completed": {"payload": "x"}}, "terminal_exit": 0}], "completed · "),
        ([{"outcome": {"failed": "output_invalid"}, "terminal_exit": 1}], "failed: output_invalid · exit 1 · "),
        ([{"outcome": {"failed": "timeout"}}], "failed: timeout · "),
        # 同一個 attempt 有多筆時看最後一筆；認不得的變體照樣列出。
        ([{"outcome": {"failed": "timeout"}}, {"outcome": {"completed": {}}}], "completed · "),
        ([{"outcome": {"future": {"x": 1}}}], 'future: {"x":1} · '),
        ([{"result_seq": 1}], "unknown · "),
        ([], ""),
        (["?"], ""),
    ],
)
def test_job_row_starts_with_how_the_job_ended(results, outcome) -> None:
    """失敗與成功的 job 都是 terminal；放在最前面，窄面板才看得到。"""
    detail = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
    detail["job"]["state"] = {"terminal": {"collected": True}}
    detail["results"] = results
    with _session(**_job_state(detail)) as session:
        jobs = _by_key(load_claim(session, "claim-a").entries)["jobs"]
        assert jobs.children[0].load(session).note == f"{outcome}build · builder · codex/m-1 · terminal"


# -- 資料表 ---------------------------------------------------------------------


def _pages(session, loaded, older: str) -> tuple[list[str], list[str]]:
    """從第一頁翻到底：所有列的 key 與每頁的摘要。"""
    keys, notes = [], [loaded.note]
    while loaded.entries and loaded.entries[-1].more is not None:
        *rows, more = loaded.entries
        assert more.label == older
        keys += [entry.key for entry in rows]
        loaded = more.more(session)
        notes.append(loaded.note)
        assert len(notes) < 10, "一直翻不到底"
    return keys + [entry.key for entry in loaded.entries], notes


def test_every_table_is_listed_with_its_row_count_and_pages_to_the_oldest_row() -> None:
    tables = {
        "zz_future": table("n", *((n,) for n in range(250))),
        "specs": table("spec_id"),
    }
    with _session(tables=tables) as session:
        loaded = load_tables(session)
        assert loaded.note == "2 張（1 張空表）"
        assert [_row(entry) for entry in loaded.entries] == ["規格 specs  0 筆", "zz_future  250 筆"]
        empty, future = loaded.entries
        assert empty.load(session).note == "0 筆"
        first = future.load(session)
        assert _row(first.entries[0]) == "#250  n=249"
        keys, notes = _pages(session, first, "↓ 載入更舊的資料列")
    assert keys == [str(rowid) for rowid in range(250, 0, -1)]
    assert notes == ["250 筆，已載入 100 筆", "250 筆，已載入 200 筆", "250 筆"]


def test_table_section_on_an_older_thala_says_so() -> None:
    with pytest.raises(TableQueryFailed) as failure:
        _load(load_tables)
    assert error_text(failure.value) == TABLES_UNSUPPORTED == "此版 Thala 不支援資料表查詢，或查詢失敗"


def test_row_shows_every_column_by_name_and_tells_null_from_not_provided() -> None:
    cells = ("第一行\n第二行 [/x]\x1b[31m", None, OMITTED, '{"a": [1, 2]}', "null", "{壞的", 1_700_000_000)
    tables = {"t": table("text nothing secret body_json null_json bad_json at_unix", cells)}
    with _session(tables=tables) as session:
        (row,) = load_tables(session).entries[0].load(session).entries
        # 清單上省略 NULL；未提供的欄位要看得到。
        assert row.note.startswith("text=第一行\n第二行 [/x]") and "nothing=" not in row.note
        assert f"secret={NOT_PROVIDED}" in row.note
        loaded = row.load(session)
    entries = _by_key(loaded.entries)
    assert list(entries) == ["", *tables["t"]["columns"]]
    assert entries["nothing"].note == "NULL"
    assert entries["secret"].note == entries["secret"].text() == NOT_PROVIDED
    assert entries["text"].text() == cells[0]
    assert entries["at_unix"].note.startswith("2023-11-1")
    # JSON 欄可以展開；內容是 null 的字串不是 NULL，壞掉的 JSON 照原樣。
    assert _row(entries["body_json"].children[0]) == "a  2 項"
    assert entries["null_json"].note == "null" and entries["bad_json"].note == "{壞的"
    document = entries[""].text()
    assert '"nothing": null' in document and f'"secret": "{NOT_PROVIDED}"' in document


def test_row_label_puts_long_ids_after_the_columns_that_tell_rows_apart() -> None:
    columns = "evidence_id claim_id subject_id findings_json producer_kind verdict note"
    cells = ("ev-1", "claim-a", "c" * 64, '["x"]', "reviewer", "fail", "長" * 100)
    with _session(claims=[claim_status("claim-a")], tables={"evidence": table(columns, cells)}) as session:
        history = _history(load_claim(session, "claim-a").entries).load(session)
    assert history.entries[0].children[0].note == (
        f"evidence_id=ev-1 · producer_kind=reviewer · verdict=fail · note={'長' * 40} · "
        f"subject_id={'c' * 40} · findings_json=[\"x\"]"
    )


def test_row_that_is_gone_when_opened_is_reported() -> None:
    server = FakeMonitorServer(FakeMonitorState(tables={"t": table("n", (1,), (2,))}))
    with _session(server) as session:
        newest, _ = load_tables(session).entries[0].load(session).entries
        server.state.tables["t"]["rows"].pop()
        assert newest.load(session).note == "這一列已不存在"


def _tables(**extra) -> dict:
    """兩個 claim；claim-a 的 job-1 有兩次 attempt。欄位是真實 schema 的一部分，值是合成的。"""
    return {
        "claims": table(
            "claim_id root_claim_id parent_claim_id spec_id",
            ("claim-a", "claim-a", None, "spec-a"),
            ("claim-b", "claim-b", None, "spec-b"),
            ("claim-child", "claim-a", "claim-a", "spec-child"),
        ),
        "specs": table("spec_id version", ("spec-a", 1), ("spec-b", 1), ("spec-child", 1), ("spec-a", 2)),
        "budgets": table("budget_id claim_id", ("budget-a", "claim-a"), ("budget-b", "claim-b"), ("api", None)),
        "jobs": table(
            "job_id attempt claim_id stage_id persona agent_harness agent_model reservation_id state",
            ("job-1", 1, "claim-a", "build", "builder", "codex", "m-1", "res-1", "terminal"),
            ("job-2", 1, "claim-b", "build", "builder", "codex", "m-1", "res-2", "terminal"),
            ("job-1", 2, "claim-a", "build", "builder", "claude", "m-2", "res-3", "launched"),
        ),
        "job_results": table("job_id attempt outcome", ("job-1", 1, "failed"), ("job-1", 2, "completed")),
        # reserve 不帶 job_id，只能靠預留碼。
        "budget_ledger": table(
            "budget_id reservation_id kind job_id attempt",
            ("budget-a", "res-1", "reserve", None, None),
            ("budget-a", "res-1", "settle", "job-1", 1),
            ("budget-a", "res-3", "reserve", None, None),
            ("budget-b", "res-2", "reserve", None, None),
            ("api", "res-api", "reserve", None, None),
        ),
        "job_api_reservations": table("job_id attempt budget_id reservation_id", ("job-1", 1, "api", "res-api")),
        "evidence": table(
            "evidence_id claim_id origin_job_id origin_attempt",
            ("ev-1", "claim-a", "job-1", 1),
            ("ev-2", "claim-a", "job-1", 2),
        ),
        "review_quality": table("evidence_id claim_id", ("ev-1", "claim-a"), ("ev-9", "claim-b"), ("ev-2", "claim-a")),
        "decisions": table("decision_id claim_id", ("d-a", "claim-a"), ("d-b", "claim-b"), ("d-old", "claim-a")),
        # op_id 常是 NULL；不能拿 NULL 去關聯，否則會帶進別的 claim 的列。
        "decision_clock": table("decision_id op_id", ("d-a", "op-a"), ("d-b", None), ("d-old", None)),
        "interventions": table("intervention_id claim_id op_id", ("i-b", "claim-b", None), ("i-a", "claim-a", "op-i")),
        "intervention_follow_ups": table("intervention_id", ("i-b",), ("i-a",)),
        "ops_chain_receipts": table("op_id", ("op-a",), ("op-x",), ("op-i",)),
        "isolation_incidents": table(
            "incident_id job_id attempt claim_id", ("in-b", "job-2", 1, "claim-b"), ("in-a", "job-1", 1, "claim-a")
        ),
        "isolation_incident_resolutions": table("incident_id", ("in-b",), ("in-a",)),
        "judgment_shadow_inputs": table(
            "shadow_id claim_id job_id attempt", ("s-b", "claim-b", "job-2", 1), ("s-a", "claim-a", "job-1", 1)
        ),
        "judgment_shadow_results": table("shadow_id", ("s-b",), ("s-a",)),
        "candidates": table("candidate_id claim_id", ("c-1", "claim-a"), ("c-2", "claim-a"), ("c-9", "claim-b")),
        "candidate_edges": table("parent_candidate_id child_candidate_id", ("c-1", "c-2"), ("c-9", "c-9")),
        "git_operations": table("operation_id claim_id", ("go-a", "claim-a"), ("go-b", "claim-b")),
        "merge_intents": table("operation_id", ("go-b",), ("go-a",)),
        "worktrees": table(
            "worktree_id job_id attempt claim_id", ("w-1", "job-1", 1, "claim-a"), ("w-2", "job-1", 2, "claim-a")
        ),
        "worktree_events": table("worktree_id kind", ("w-1", "created"), ("w-2", "created"), ("w-1", "deleted")),
        "merge_queue": table("claim_id", ("claim-b",)),
        "answer_requests": table("claim_id"),
        **extra,
    }


def _history(entries) -> Entry:
    return _by_key(entries)["tables"]


def _rowids(loaded) -> dict[str, list[int]]:
    return {entry.key: [int(child.key) for child in entry.children] for entry in loaded.entries}


def _claim_history(tables, **state):
    with _session(claims=[claim_status("claim-a")], tables=tables, **state) as session:
        return _history(load_claim(session, "claim-a").entries).load(session)


def test_claim_history_covers_every_table_that_mentions_the_claim() -> None:
    """沒見過的表只要有 claim_id 就列出；只以其他識別碼關聯的也要找得到；沒有這個 claim 資料的表不列。"""
    future = table("x claim_id", (1, "claim-b"), (2, "claim-a"))
    loaded = _claim_history(_tables(zz_future=future, aa_other=table("x", (1,))))
    assert _rowids(loaded) == {
        "jobs": [3, 1],
        "specs": [4, 1],  # 子 claim 的規格不混進來
        "decisions": [3, 1],
        "evidence": [2, 1],
        "review_quality": [3, 1],
        "candidates": [2, 1],
        "git_operations": [1],
        "budget_ledger": [3, 2, 1],
        "budgets": [1],
        "candidate_edges": [1],
        "claims": [3, 1],
        "decision_clock": [3, 1],
        "intervention_follow_ups": [2],
        "interventions": [2],
        "isolation_incident_resolutions": [2],
        "isolation_incidents": [2],
        "judgment_shadow_inputs": [2],
        "judgment_shadow_results": [2],
        "merge_intents": [2],
        "ops_chain_receipts": [3, 1],
        "worktree_events": [3, 2, 1],
        "worktrees": [2, 1],
        "zz_future": [2],
    }
    assert loaded.note == "23 張有資料"
    entries = _by_key(loaded.entries)
    assert _row(entries["jobs"]) == "工作 jobs  2 筆"
    assert _row(entries["zz_future"].children[0]) == "#2  x=2"  # 上層已寫明的 claim_id 不重複


def test_two_attempts_of_one_job_keep_separate_histories() -> None:
    # 只有 job_id、分不出 attempt 的表不能算在某一次 attempt 底下。
    tables = _tables(zz_future=table("job_id attempt", ("job-1", 2)), zz_vague=table("job_id", ("job-1",)))
    found = {}
    with _session(tables=tables) as session:
        for attempt in (1, 2):
            history = _history(load_job(session, "claim-a", JobRef("job-1", attempt)).entries)
            found[attempt] = _rowids(history.load(session))
    assert found[1] == {
        "jobs": [1], "job_results": [1], "evidence": [1], "review_quality": [1], "budget_ledger": [5, 2, 1],
        "job_api_reservations": [1], "worktree_events": [3, 1], "worktrees": [1],
        "isolation_incidents": [2], "isolation_incident_resolutions": [2],
        "judgment_shadow_inputs": [2], "judgment_shadow_results": [2],
    }  # fmt: skip
    assert found[2] == {
        "jobs": [3], "job_results": [2], "evidence": [2], "review_quality": [3], "budget_ledger": [3],
        "worktree_events": [2], "worktrees": [2], "zz_future": [1],
    }  # fmt: skip


def test_missing_tables_and_columns_do_not_hide_the_rest() -> None:
    tables = _tables(claims=table("claim_id", ("claim-a",)), decisions=table("claim_id", ("claim-a",)))
    del tables["budgets"], tables["specs"]
    rowids = _rowids(_claim_history(tables))
    assert rowids["claims"] == rowids["decisions"] == [1]
    assert rowids["evidence"] == [2, 1]
    assert not {"budgets", "specs", "budget_ledger", "decision_clock"} & set(rowids)

    # 列出後才消失、或讀取失敗的表：在該表註明，其他照常。
    server = FakeMonitorServer(FakeMonitorState(claims=[claim_status("claim-a")], tables=_tables()))
    errors = {"evidence": "not_found", "jobs": "malformed"}
    server.overrides["table_rows"] = lambda query: (
        {"error": errors[query["table"]]} if query["table"] in errors else server.state.table_rows(query)
    )
    with _session(server) as session:
        entries = _by_key(_history(load_claim(session, "claim-a").entries).load(session).entries)
    assert entries["evidence"].note == "⚠ degraded：thala monitor error: not_found"
    assert entries["jobs"].note == f"⚠ {TABLES_UNSUPPORTED}"
    assert entries["worktrees"].note == "2 筆"


def test_rows_found_through_several_ids_page_without_gaps_or_duplicates() -> None:
    """兩個 worktree 的事件都超過一頁、疏密不同：各查各的一頁再合併，不能漏掉中間的列。"""
    tables = _tables(worktree_events=table("worktree_id", *(("w-1" if n % 5 < 3 else "w-2",) for n in range(400))))
    with _session(claims=[claim_status("claim-a")], tables=tables) as session:
        history = _history(load_claim(session, "claim-a").entries).load(session)
        events = _by_key(history.entries)["worktree_events"]
        keys, notes = _pages(session, Loaded(events.children, events.note), "↓ 載入更舊的資料列")
    assert keys == [str(rowid) for rowid in range(400, 0, -1)]
    # 只算屬於這個 claim 的筆數，不附整張表的總數。
    assert notes == ["已載入 168 筆，還有更舊的", "已載入 334 筆，還有更舊的", "400 筆"]


def test_links_from_a_cut_off_table_are_marked_as_incomplete() -> None:
    """關聯只從最新 100 筆查起；看不出來的話，會以為更早的決定沒有紀錄。"""
    ids = [(f"d-{n}", f"op-{n}") for n in range(150)]
    tables = _tables(
        decisions=table("decision_id claim_id", *((decision, "claim-a") for decision, _ in ids)),
        decision_clock=table("decision_id op_id", *ids),
        ops_chain_receipts=table("op_id", *((op,) for _, op in ids)),
        authorization=table("claim_id decision_id", *(("claim-a", decision) for decision, _ in ids[:60])),
    )
    entries = _by_key(_claim_history(tables).entries)
    partly = "（只含最新 100 筆 decisions 關聯到的）"
    # 標示在標籤裡：載入更舊的列只會換掉後面的筆數。
    assert _row(entries["decision_clock"]) == f"decision_clock{partly}  100 筆"
    assert _row(entries["ops_chain_receipts"]) == f"ops_chain_receipts{partly}  100 筆", "隔一層關聯也要標示"
    # 直接帶有 claim_id 的表查得完整。
    assert _row(entries["authorization"]) == "授權 authorization  60 筆"
    assert _row(entries["decisions"]) == "決定 decisions  已載入 100 筆，還有更舊的"


def test_claim_lists_every_job_attempt_from_the_jobs_table() -> None:
    columns = "job_id attempt claim_id stage_id persona agent_harness agent_model state"
    cells = ("claim-a", "build", "builder", "codex", "m-1", "terminal")
    tables = {"jobs": table(columns, *(("job-1", n, *cells) for n in range(1, 251)))}
    running, waiting = ({"job": "job-1", "attempt": n} for n in (250, 3))
    status = claim_status("claim-a", running_jobs=[running], pending_launch=[waiting])
    with _session(claims=[status], tables=tables) as session:
        jobs = _by_key(load_claim(session, "claim-a").entries)["jobs"]
        assert jobs.note == "已載入 101 個，還有更舊的"
        # 回覆提到的在最前面，並註明處境；其餘新到舊。
        assert [_row(child) for child in jobs.children[:3]] == [
            "job-1#250  執行中 · build · builder · codex/m-1 · terminal",
            "job-1#3  等待啟動",
            "job-1#249  build · builder · codex/m-1 · terminal",
        ]
        keys, notes = _pages(session, Loaded(jobs.children), "↓ 載入更舊的 job")
    assert sorted(keys, key=lambda key: int(key.split("#")[1])) == [f"job-1#{n}" for n in range(1, 251)]
    assert notes[-1] == "250 個"


def test_job_list_falls_back_to_the_reply_when_the_jobs_table_cannot_be_used() -> None:
    status = claim_status("claim-a", running_jobs=[{"job": "job-1", "attempt": 1}])
    for tables in (None, {}, {"jobs": table("claim_id", ("claim-a",))}):
        jobs = _by_key(_claim(claims=[status], tables=tables).entries)["jobs"]
        assert jobs.note == f"1 個 · {JOBS_ARE_PARTIAL}"
        assert [_row(child) for child in jobs.children] == ["job-1#1  執行中"]
    # 只少了說明用的欄位：清單照樣完整。
    tables = {"jobs": table("job_id attempt claim_id", ("job-9", 1, "claim-a"))}
    jobs = _by_key(_claim(claims=[status], tables=tables).entries)["jobs"]
    assert [_row(child) for child in jobs.children] == ["job-1#1  執行中", "job-9#1"]


@pytest.mark.parametrize("reply", [{"error": "malformed"}, {"job": "x" * (4 * 1024 * 1024)}])
def test_job_tables_stay_reachable_when_inspect_fails(reply) -> None:
    """輸出超過單行上限時 inspect 只回 malformed；整條連線不能再用時（逾時、斷線、回覆過大）也一樣。"""
    server = FakeMonitorServer(FakeMonitorState(tables=_tables()))
    server.overrides["inspect"] = lambda query: reply
    with server:
        client = ThalaMonitorClient(server.path, timeout=5)
        with client.session() as session:
            loaded = load_job(session, "claim-a", JobRef("job-1", 1))
        assert loaded.note == "⚠ 讀不到執行內容" and "過大" in loaded.entries[0].text()
        with client.session() as session:  # 瀏覽器每次展開都另開連線
            assert _rowids(_history(loaded.entries).load(session))["job_results"] == [1]
