"""``m`` 全畫面 Thala 瀏覽器：展開才查詢、失敗只影響該節點、唯讀全文。"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from textual.app import App as _TextualApp

    HAS_TEXTUAL = hasattr(_TextualApp, "run_test")
except Exception:  # pragma: no cover - textual 未安裝時整檔跳過
    HAS_TEXTUAL = False

from paulshaclaw.cockpit import thala_browser
from paulshaclaw.cockpit.thala_browser import ThalaBrowser
from paulshaclaw.cockpit.thala_entries import NOT_PROVIDED, TABLES_UNSUPPORTED, Entry, Loaded
from paulshaclaw.thala.monitor import ThalaMonitorClient
from test_cockpit_jobs_ux import make_app
from thala_fake_monitor import (
    OMITTED,
    FakeMonitorServer,
    FakeMonitorState,
    claim_status,
    closure_view,
    doctor_view,
    job_inspect,
    jobs_view_from,
    runtime_view,
    table,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cockpit_imports_without_textual() -> None:
    code = (
        "import sys\n"
        "for name in ('textual', 'textual.app', 'textual.screen', 'textual.widgets', 'textual.binding',"
        " 'textual.message'):\n"
        "    sys.modules[name] = None\n"
        "import paulshaclaw.cockpit.app as app\n"
        "app.ThalaBrowser(client=None)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class BrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.server = FakeMonitorServer(
            FakeMonitorState(
                runtime={**runtime_view(open_claims=2), "future_field": {"answer": 42}},
                doctor=doctor_view(entries=[{"kind": "tick_slow", "claim": None, "job": None, "detail": "慢"}]),
            )
        )
        self.server.__enter__()
        self.addCleanup(self.server.close)
        self.app = make_app()
        self.app.jobs_poller.client = ThalaMonitorClient(self.server.path)

    # -- 工具 -----------------------------------------------------------------

    async def _open(self, pilot):
        await pilot.press("m")
        await pilot.pause()
        self.assertIsInstance(self.app.screen, ThalaBrowser)
        return self.app.screen.query_one("#thala-tree")

    async def _until(self, pilot, condition, message: str) -> None:
        deadline = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), deadline, message)
            await pilot.pause(0.01)

    async def _expand(self, pilot, tree, index: int):
        """游標移到第 ``index`` 節按 enter，等查詢結束。"""
        return await self._enter(pilot, tree, tree.root.children[index])

    async def _enter(self, pilot, tree, node):
        """游標移到 ``node`` 按 enter，等查詢結束。"""
        tree.select_node(node)
        await pilot.press("enter")
        await self._loaded(pilot, node)
        return node

    async def _loaded(self, pilot, node) -> None:
        await self._until(pilot, lambda: node.children and node.id not in self.app.screen._loading, "查詢沒有結束")
        await pilot.pause()

    @staticmethod
    def _child(node, key: str):
        return next(child for child in node.children if child.data.key == key)

    @staticmethod
    def _labels(node) -> list[str]:
        return [str(child.label) for child in node.children]

    @staticmethod
    def _screen_lines(tree) -> list[str]:
        return ["".join(segment.text for segment in tree.render_line(y)) for y in range(tree.size.height)]

    # -- 展開與重查 -----------------------------------------------------------

    async def test_nothing_is_queried_until_a_section_is_expanded(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            self.assertEqual(
                self._labels(tree.root), ["執行環境", "診斷", "待回答", "未結案 claim", "已結案 claim", "資料表"]
            )
            self.assertEqual(self.server.queries(), [])

            runtime = await self._expand(pilot, tree, 0)
            self.assertEqual(self.server.queries(), [{"query": "runtime_status"}])
            self.assertRegex(str(runtime.label), r"^執行環境  2 open · 0 job · 閘門無 · 取得 \d\d:\d\d:\d\d$")
            keys = [child.data.key for child in runtime.children]
            self.assertEqual(keys, ["", *self.server.state.runtime])
            unknown = runtime.children[-1]
            unknown.expand()
            self.assertEqual(self._labels(unknown), ["answer  42"])

            # 收合再展開沿用已載入的內容。
            await pilot.press("enter")
            await pilot.press("enter")
            await pilot.pause()
            self.assertTrue(runtime.is_expanded)
            self.assertEqual(len(self.server.queries()), 1)

    async def test_reload_refetches_the_section_and_keeps_expansion_and_cursor(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            doctor = await self._expand(pilot, tree, 1)
            self.assertIn("1 項", str(doctor.label))
            entries = next(child for child in doctor.children if child.data.key == "entries")
            self.assertTrue(entries.is_expanded)
            tree.select_node(entries.children[0])
            self.server.state.doctor["entries"].append({"kind": "disk_warn", "detail": "滿了"})

            await pilot.press("r")
            await self._until(pilot, lambda: "2 項" in str(doctor.label), "沒有重查")
            await pilot.pause()
            self.assertEqual(self.server.queries(), [{"query": "doctor"}] * 2)
            cursor = tree.cursor_node
            self.assertEqual(str(cursor.label), "kind=tick_slow · detail=慢")
            self.assertEqual(len(cursor.parent.children), 2)
            self.assertIs(tree.get_node_by_id(cursor.id), cursor)

            # 使用者收合的節點，重查後仍收合。
            cursor.parent.collapse()
            await pilot.press("r")
            await self._until(pilot, lambda: len(self.server.queries()) == 3 and not self.app.screen._loading, "沒有重查")
            entries = next(child for child in doctor.children if child.data.key == "entries")
            self.assertFalse(entries.is_expanded)

            # 原本那一列在新內容裡不存在（這裡是查詢失敗）：游標停在該節，不跳到別處。
            tree.select_node(doctor.children[-1])
            self.server.overrides["doctor"] = lambda query: {"error": "malformed"}
            await pilot.press("r")
            await self._until(pilot, lambda: len(doctor.children) == 1, "沒有重查")
            await pilot.pause()
            self.assertIs(tree.cursor_node, doctor)

    async def test_failed_query_shows_on_that_node_only_and_can_be_retried(self) -> None:
        self.server.overrides["doctor"] = lambda query: {"error": "malformed"}
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            doctor = await self._expand(pilot, tree, 1)
            self.assertEqual(len(doctor.children), 1)
            self.assertIn("malformed", self._labels(doctor)[0])
            self.assertIn("r 重查", self._labels(doctor)[0])
            runtime = await self._expand(pilot, tree, 0)
            self.assertIn("2 open", str(runtime.label))

            self.server.overrides.clear()
            tree.select_node(doctor.children[0])
            await pilot.press("r")
            await self._until(pilot, lambda: "1 項" in str(doctor.label), "沒有重試")
            self.assertGreater(len(doctor.children), 1)

    async def test_unconfigured_socket_is_reported_in_the_tree(self) -> None:
        self.app.jobs_poller.client = ThalaMonitorClient(None)
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            runtime = await self._expand(pilot, tree, 0)
            self.assertIn("PSC_THALA_CONSUMER_SOCKET", self._labels(runtime)[0])

    async def test_nested_loads_survive_a_reload_of_the_level_above(self) -> None:
        """展開著的下層節點在上層重查後會換成新節點：要重新載入，舊節點的結果則丟棄。"""
        loads: list[str] = []

        def inner(session) -> Loaded:
            loads.append("inner")
            return Loaded((Entry(key="leaf", label=f"第 {loads.count('inner')} 次"),))

        def outer(session) -> Loaded:
            loads.append("outer")
            return Loaded((Entry(key="inner", label="下層", load=inner),))

        with patch.object(thala_browser, "SECTIONS", (Entry(key="outer", label="上層", load=outer),)):
            async with self.app.run_test(size=(80, 24)) as pilot:
                tree = await self._open(pilot)
                node = await self._expand(pilot, tree, 0)
                stale = node.children[0]
                stale.expand()
                await self._until(pilot, lambda: self._labels(stale) == ["第 1 次"], "下層沒有載入")
                await pilot.press("r")
                await self._until(
                    pilot, lambda: node.children[0] is not stale and self._labels(node.children[0]) == ["第 2 次"], "沒有重新載入"
                )
                self.app.screen.post_message(ThalaBrowser.NodeLoaded(stale, "遲到的結果"))
                await pilot.pause()
                self.assertEqual(self._labels(node.children[0]), ["第 2 次"])
                self.assertIsNone(self.app._exception)

    # -- 游標 -----------------------------------------------------------------

    def _cursor_is_on_screen(self, tree) -> bool:
        return 0 <= tree.cursor_line - tree.scroll_offset.y < tree.scrollable_content_region.height

    async def test_cursor_row_stays_on_screen_when_a_reply_adds_rows_above_it(self) -> None:
        self.server.state.doctor = doctor_view(entries=[{"kind": "k", "detail": str(n)} for n in range(40)])
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(query):
            release.wait(5)
            return {"doctor": self.server.state.doctor}

        self.server.overrides["doctor"] = slow
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            doctor = tree.root.children[1]
            tree.select_node(doctor)
            await pilot.press("enter", "end")
            cursor = tree.cursor_node
            self.assertEqual(cursor.data.key, "tables")
            release.set()
            await self._loaded(pilot, doctor)
            await pilot.pause()
            self.assertIs(tree.cursor_node, cursor)
            self.assertGreater(tree.cursor_line, 40)
            self.assertTrue(self._cursor_is_on_screen(tree), (tree.cursor_line, tree.scroll_offset))

            # 使用者自己用滾輪捲開時，不把畫面拉回游標。
            tree.scroll_to(y=0, animate=False)
            await pilot.pause()
            self.assertFalse(self._cursor_is_on_screen(tree))
            runtime = tree.root.children[0]
            runtime.expand()
            await self._loaded(pilot, runtime)
            await pilot.pause()
            self.assertEqual(tree.scroll_offset.y, 0)

    async def test_replies_arriving_together_leave_the_cursor_in_its_own_section(self) -> None:
        def leaves(prefix: str, count: int) -> Loaded:
            return Loaded(tuple(Entry(key=f"{prefix}{n}", label=f"{prefix}{n}") for n in range(count)))

        sections = tuple(Entry(key=key, label=key, load=lambda session, key=key: leaves(key, 3)) for key in "ab")
        with patch.object(thala_browser, "SECTIONS", sections):
            async with self.app.run_test(size=(80, 24)) as pilot:
                tree = await self._open(pilot)
                first, second = tree.root.children
                for node in (first, second):
                    node.expand()
                    await self._loaded(pilot, node)
                tree.select_node(second.children[1])
                browser = self.app.screen
                browser._loading.update((first.id, second.id))
                browser.post_message(ThalaBrowser.NodeLoaded(first, leaves("a", 30)))
                browser.post_message(ThalaBrowser.NodeLoaded(second, "查詢逾時"))
                await self._until(pilot, lambda: len(second.children) == 1, "沒有更新")
                await pilot.pause()
                self.assertIs(tree.cursor_node, second)

    # -- 查詢數 ---------------------------------------------------------------

    async def test_closed_browser_stops_querying_and_all_browsers_share_the_limit(self) -> None:
        """關閉後排隊中的查詢不再送出；重開的瀏覽器也不另有一份額度。"""
        lock, running, peak, total = threading.Lock(), [0], [0], [0]
        release = threading.Event()
        self.addCleanup(release.set)

        def inner(session) -> Loaded:
            with lock:
                total[0] += 1
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            release.wait(5)
            with lock:
                running[0] -= 1
            return Loaded(())

        sections = tuple(Entry(key=str(n), label=str(n), load=inner) for n in range(12))
        limit = thala_browser.MAX_QUERIES
        with patch.object(thala_browser, "SECTIONS", sections):
            async with self.app.run_test(size=(80, 24)) as pilot:
                for _ in range(3):
                    tree = await self._open(pilot)
                    for node in tree.root.children:
                        node.expand()
                    await self._until(pilot, lambda: running[0] == limit, "沒有查詢")
                    await pilot.pause(0.05)
                    await pilot.press("escape")
                    await pilot.pause()
                release.set()
                await self._until(
                    pilot,
                    lambda: not any(thread.name == "thala-browser" for thread in threading.enumerate()),
                    "關閉後還有查詢執行緒",
                )
        self.assertEqual(peak[0], limit)
        self.assertEqual(total[0], limit, "關閉後仍送出排隊中的查詢")

    async def test_queued_queries_of_replaced_nodes_are_not_sent(self) -> None:
        """重查上一層會換掉底下的節點；舊節點還在排隊的查詢結果用不到，不送。"""
        release, loads = threading.Event(), []
        self.addCleanup(release.set)

        def inner(session) -> Loaded:
            loads.append(1)
            release.wait(5)
            return Loaded(())

        children = tuple(Entry(key=str(n), label=str(n), load=inner) for n in range(12))
        section = Entry(key="s", label="節", load=lambda session: Loaded(children))
        with patch.object(thala_browser, "SECTIONS", (section,)):
            async with self.app.run_test(size=(80, 24)) as pilot:
                tree = await self._open(pilot)
                node = await self._expand(pilot, tree, 0)
                for child in node.children:
                    child.expand()
                await self._until(pilot, lambda: len(loads) == thala_browser.MAX_QUERIES, "沒有查詢")
                browser = self.app.screen
                browser._loading.add(node.id)
                browser.post_message(ThalaBrowser.NodeLoaded(node, "查詢逾時"))
                await self._until(pilot, lambda: len(node.children) == 1, "沒有更新")
                release.set()
                await self._until(
                    pilot,
                    lambda: not any(thread.name == "thala-browser" for thread in threading.enumerate()),
                    "查詢沒有結束",
                )
        self.assertEqual(len(loads), thala_browser.MAX_QUERIES)

    async def test_only_a_few_queries_run_at_the_same_time(self) -> None:
        """重查一節會連帶重查底下所有展開的節點；Thala 每個 socket 只收 32 條連線，超過就直接斷線。"""
        lock, running, peak, release = threading.Lock(), [0], [0], threading.Event()

        def inner(session) -> Loaded:
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            release.wait(0.05)
            with lock:
                running[0] -= 1
            return Loaded((Entry(key="leaf", label="完成"),))

        section = Entry(
            key="s",
            label="節",
            load=lambda session: Loaded(tuple(Entry(str(n), str(n), load=inner, expand=True) for n in range(12))),
        )
        with patch.object(thala_browser, "SECTIONS", (section,)):
            async with self.app.run_test(size=(80, 24)) as pilot:
                tree = await self._open(pilot)
                node = await self._expand(pilot, tree, 0)
                await self._until(
                    pilot, lambda: all(self._labels(child) == ["完成"] for child in node.children), "沒有全部載入"
                )
        self.assertEqual(peak[0], thala_browser.MAX_QUERIES)

    # -- claim 與 job -----------------------------------------------------------

    def _use(self, **state) -> None:
        self.server.state.__dict__.update(state)

    async def test_open_claim_unfolds_down_to_the_whole_job_output(self) -> None:
        detail = job_inspect("claim-a", "job-1", 1, stage="build", persona="builder", harness="codex", model="m-1")
        output = "很長的輸出。" * 30_000
        detail["results"] = [{"outcome": {"completed": {"payload": output}}}]
        detail["usage"] = {"input_tokens": 1_000}
        detail["trace"] = {"selected": None, "skipped": []}
        self._use(
            claims=[claim_status("claim-a", repo="owner/repo-a", running_jobs=[{"job": "job-1", "attempt": 1}])],
            jobs={("claim-a", "job-1", 1): detail},
        )
        async with self.app.run_test(size=(120, 40)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 3)
            self.assertRegex(str(section.label), r"^未結案 claim  1 件（Core 計數 2） · 取得 ")
            (claim,) = section.children
            self.assertRegex(str(claim.label), r"^claim-a  \[執行中\] repo-a · 推導 [-\d]+ [:\d]+$")
            await self._enter(pilot, tree, claim)
            self.assertRegex(str(claim.label), r"^claim-a  \[執行中\] repo-a · 推導 [-\d]+ [:\d]+ · 取得 ")
            jobs = self._child(claim, "jobs")
            self.assertTrue(jobs.is_expanded)
            job = await self._enter(pilot, tree, jobs.children[0])
            self.assertIn("completed · build · builder · codex/m-1 · launched", str(job.label))
            self.assertEqual(
                [child.data.key for child in job.children if child.data.key in ("results", "usage", "trace")],
                ["results", "usage", "trace"],
            )
            node = self._child(job, "results")
            for key in ("0", "outcome", "completed", "payload"):
                node.expand()
                node = self._child(node, key)
            await pilot.pause()
            tree.select_node(node)
            await pilot.press("enter")
            await pilot.pause()
            viewer = self.app.screen
            self.assertIn(output, viewer._text)

    async def test_title_shows_when_the_data_under_the_cursor_was_fetched(self) -> None:
        """列上的取得時間在窄面板會被截掉，標題一定看得到。"""
        self._use(claims=[claim_status("claim-a", repo="owner/" + "r" * 80)])
        async with self.app.run_test(size=(68, 24)) as pilot:
            tree = await self._open(pilot)
            self.assertEqual(tree.border_title, "Thala")
            times = iter(("10:00:00", "11:00:00"))
            strftime = time.strftime

            def clock(form, *args):
                return next(times) if form == "%H:%M:%S" else strftime(form, *args)

            with patch.object(thala_browser.time, "strftime", clock):
                section = await self._expand(pilot, tree, 3)
                self.assertEqual(tree.border_title, "Thala · 取得 10:00:00 · 未結案 claim")
                await self._enter(pilot, tree, section.children[0])
            self.assertEqual(tree.border_title, "Thala · 取得 11:00:00 · claim-a")
            self.assertNotIn("11:00:00", "\n".join(self._screen_lines(tree)))
            await pilot.press("down")  # 欄位列：看它所屬的那次查詢
            await pilot.pause()
            self.assertEqual(tree.border_title, "Thala · 取得 11:00:00 · claim-a")
            tree.select_node(section)
            await pilot.pause()
            self.assertEqual(tree.border_title, "Thala · 取得 10:00:00 · 未結案 claim")
            await pilot.press("home")
            await pilot.pause()
            self.assertEqual(tree.border_title, "Thala")

            # 重查失敗：舊內容已換成錯誤，標題不能還寫著舊的取得時間。
            self.server.overrides["status"] = lambda query: "eof"
            tree.select_node(section)
            await pilot.press("r")
            await self._until(pilot, lambda: len(section.children) == 1 and not self.app.screen._loading, "沒有重查")
            self.assertIn("⚠", self._labels(section)[0])
            self.assertEqual(tree.border_title, "Thala")

    async def test_failed_claim_query_keeps_what_the_list_already_showed(self) -> None:
        self._use(claims=[claim_status("claim-a", repo="owner/repo-a")])
        self.server.overrides["next_step"] = lambda query: {
            "error": {"view_unavailable": {"claim": "claim-a", "reason": "欄位 x 無法解析"}}
        }
        async with self.app.run_test(size=(120, 40)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 3)
            claim = await self._enter(pilot, tree, section.children[0])
            self.assertIn("repo-a", str(claim.label))
            self.assertIn("欄位 x 無法解析", self._labels(claim)[0])

    # -- 分頁 -----------------------------------------------------------------

    async def test_older_closed_claims_are_appended_page_by_page(self) -> None:
        self._use(closures=[closure_view(f"claim-{seq:03d}", seq) for seq in range(250)])
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 4)
            self.assertIn("已載入 100 件，還有更早的", str(section.label))
            # 已展開的 claim 不受後續載入影響。
            self._use(claims=[claim_status("claim-249", closure={"done": {}})])
            first = await self._enter(pilot, tree, section.children[0])

            tree.select_node(section.children[-1])
            await pilot.press("enter")
            await self._until(pilot, lambda: len(section.children) == 201, "沒有載入第二頁")
            await pilot.pause()
            self.assertIs(section.children[0], first)
            self.assertTrue(first.is_expanded)
            self.assertEqual(tree.cursor_node.data.key, "claim-149", "游標停在新載入的第一筆")

            tree.select_node(section.children[-1])
            await pilot.press("enter", "enter", "r")  # 載入中重複按不會多載入一頁
            await self._until(pilot, lambda: len(section.children) == 250, "沒有載入最後一頁")
            await pilot.pause()
            self.assertEqual(
                [child.data.key for child in section.children], [f"claim-{seq:03d}" for seq in reversed(range(250))]
            )
            self.assertIn("共 250 件", str(section.label))
            self.assertEqual(len(self.server.queries("recent_closures")), 3)

    async def test_failed_older_page_keeps_the_loaded_ones_and_can_be_retried(self) -> None:
        self._use(closures=[closure_view(f"claim-{seq:03d}", seq) for seq in range(150)])
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 4)
            self.server.overrides["recent_closures"] = lambda query: "eof"
            older = section.children[-1]
            tree.select_node(older)
            for key in ("enter", "r"):
                await pilot.press(key)
                await self._until(pilot, lambda: not self.app.screen._loading, "查詢沒有結束")
                await pilot.pause()
                self.assertIn("⚠ degraded", str(older.label))
                self.assertEqual(len(section.children), 101)
            self.server.overrides.clear()
            await pilot.press("enter")
            await self._until(pilot, lambda: len(section.children) == 150, "沒有重試")

    async def test_older_page_arriving_after_a_reload_is_dropped(self) -> None:
        self._use(closures=[closure_view(f"claim-{seq:03d}", seq) for seq in range(150)])
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 4)
            stale = section.children[-1]
            tree.select_node(section)
            await pilot.press("r")
            await self._until(pilot, lambda: section.children[-1] is not stale, "沒有重查")
            self.app.screen.post_message(ThalaBrowser.NodeLoaded(stale, Loaded((Entry(key="late", label="遲到"),))))
            await pilot.pause()
            self.assertEqual(len(section.children), 101)
            self.assertIsNone(self.app._exception)

    async def test_key_handled_after_its_node_was_replaced_is_dropped(self) -> None:
        """按鍵的 message 可能排在重查結果後面：那時節點已不在樹上，不再查詢。"""
        self._use(closures=[closure_view(f"claim-{seq:03d}", seq) for seq in range(150)])
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 4)
            claim, older = section.children[0], section.children[-1]
            tree.select_node(section)
            await pilot.press("r")
            await self._until(pilot, lambda: section.children[-1] is not older, "沒有重查")
            tree.post_message(tree.NodeSelected(older))
            tree.post_message(tree.NodeExpanded(claim))
            await pilot.pause(0.1)
            self.assertEqual({query["query"] for query in self.server.queries()}, {"recent_closures"})
            self.assertEqual(len(self.server.queries()), 2)
            self.assertEqual(len(section.children), 101)
            self.assertIsNone(self.app._exception)

    # -- 資料表 ---------------------------------------------------------------

    async def test_table_section_pages_rows_and_opens_them_column_by_column(self) -> None:
        rows = [(n, f"[/x]\x1b[31m{n}", None, OMITTED) for n in range(150)]
        self._use(tables={"empty": table("a"), "zz_future": table("n text nothing secret", *rows)})
        async with self.app.run_test(size=(120, 40)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 5)
            self.assertRegex(str(section.label), r"^資料表  2 張（1 張空表） · 取得 ")
            self.assertEqual(self._labels(section), ["empty  0 筆", "zz_future  150 筆"])
            self.assertEqual(self.server.queries(), [{"query": "tables"}], "展開前不查各表內容")

            future = await self._enter(pilot, tree, section.children[1])
            self.assertIn("150 筆，已載入 100 筆 · 取得 ", str(future.label))
            await pilot.press("end")
            self.assertIn("載入更舊", str(tree.cursor_node.label))
            await pilot.press("enter")
            await self._until(pilot, lambda: len(future.children) == 150, "沒有載入更舊的")
            await pilot.pause()
            self.assertEqual([child.data.key for child in future.children], [str(n) for n in range(150, 0, -1)])
            self.assertEqual(tree.cursor_node.data.key, "50", "游標停在新載入的第一筆")

            row = await self._enter(pilot, tree, future.children[-1])
            self.assertEqual(
                self._labels(row), ["完整內容", "n  0", "text  [/x][31m0", "nothing  NULL", f"secret  {NOT_PROVIDED}"]
            )
            await pilot.press("end")
            await pilot.pause()
            lines = "\n".join(self._screen_lines(tree))
            self.assertIn("nothing  NULL", lines)
            self.assertIn("secret  未提供", lines)
            self.assertNotIn("\x1b", lines)
            self.assertIsNone(self.app._exception)

    async def test_claim_unfolds_to_its_tables_and_rows(self) -> None:
        columns = "job_id attempt claim_id stage_id"
        self._use(
            claims=[claim_status("claim-a")],
            jobs={("claim-a", "job-1", 2): job_inspect(
                "claim-a", "job-1", 2, stage="build", persona="builder", harness="codex", model="m-1"
            )},
            tables={
                "jobs": table(columns, ("job-1", 1, "claim-a", "plan"), ("job-1", 2, "claim-a", "build")),
                "job_results": table("job_id attempt outcome", ("job-1", 1, "failed"), ("job-1", 2, "completed")),
                "zz_future": table("claim_id x", ("claim-b", 1), ("claim-a", 2)),
                "zz_unrelated": table("claim_id", ("claim-b",)),
            },
        )  # fmt: skip
        async with self.app.run_test(size=(120, 40)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 3)
            claim = await self._enter(pilot, tree, section.children[0])
            jobs = self._child(claim, "jobs")
            self.assertEqual(self._labels(jobs), ["job-1#2  build", "job-1#1  plan"])
            self.assertEqual(self.server.queries("tables"), [], "展開資料表那一列才查")

            history = await self._enter(pilot, tree, self._child(claim, "tables"))
            self.assertEqual(self._labels(history), ["工作 jobs  2 筆", "zz_future  1 筆"])
            future = self._child(history, "zz_future")
            tree.select_node(future)
            await pilot.press("enter")
            row = await self._enter(pilot, tree, future.children[0])
            self.assertEqual(self._labels(row), ["完整內容", "claim_id  claim-a", "x  2"])

            job = await self._enter(pilot, tree, jobs.children[0])
            history = await self._enter(pilot, tree, self._child(job, "tables"))
            results = self._child(history, "job_results")
            self.assertEqual(self._labels(results), ["#2  outcome=completed"])

    async def test_older_thala_only_loses_the_table_views(self) -> None:
        self._use(claims=[claim_status("claim-a", running_jobs=[{"job": "job-1", "attempt": 1}])])
        async with self.app.run_test(size=(120, 40)) as pilot:
            tree = await self._open(pilot)
            section = await self._expand(pilot, tree, 5)
            self.assertEqual(self._labels(section), [f"⚠ {TABLES_UNSUPPORTED}（r 重查）"])
            claims = await self._expand(pilot, tree, 3)
            claim = await self._enter(pilot, tree, claims.children[0])
            self.assertEqual(self._labels(self._child(claim, "jobs")), ["job-1#1  執行中"])
            self.assertEqual(
                [child.data.key for child in claim.children if child.data.key not in ("", "jobs", "tables")][:2],
                ["questions", "progress"],
            )
            history = await self._enter(pilot, tree, self._child(claim, "tables"))
            self.assertEqual(self._labels(history), [f"⚠ {TABLES_UNSUPPORTED}（r 重查）"])
            runtime = await self._expand(pilot, tree, 0)
            self.assertIn("2 open", str(runtime.label))

    # -- 從 JOBS 選取的 claim 開啟 ------------------------------------------------

    async def _open_from_jobs(self, pilot, row: int):
        """游標移到 JOBS 第 ``row`` 列（0 起算）再按 m。"""
        jobs = self.app.query_one("#global-jobs")
        await pilot.press("tab", *["down"] * (row + 1))
        self.assertEqual(jobs.cursor_line, row)
        return await self._open(pilot)

    def _app_with_jobs(self) -> None:
        self._use(
            claims=[
                claim_status("claim-run", running_jobs=[{"job": "job-1", "attempt": 1}]),
                claim_status("claim-idle"),
                claim_status("claim-done", closure={"done": {"merge_commit": "c" * 40}}, closure_unix=1_700_000_000),
            ]
        )
        self.app = make_app(jobs_view=jobs_view_from(self.server.state.claims))
        self.app.jobs_poller.client = ThalaMonitorClient(self.server.path)

    async def test_opens_at_the_claim_selected_in_jobs(self) -> None:
        # JOBS：claim-run、它的 job 子列、claim-idle、最近結案（收合）。
        for row, claim in ((0, "claim-run"), (1, "claim-run"), (2, "claim-idle")):
            with self.subTest(row=row):
                self._app_with_jobs()
                async with self.app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    tree = await self._open_from_jobs(pilot, row)
                    selected = tree.root.children[0]
                    await self._loaded(pilot, selected)
                    self.assertEqual(selected.data.key, claim)
                    self.assertTrue(selected.is_expanded)
                    self.assertIs(tree.cursor_node, selected)
                    self.assertGreater(len(selected.children), 5)
                    # 其他各節仍在下面，而且沒有查詢。
                    self.assertEqual(self._labels(tree.root)[1:], [entry.label for entry in thala_browser.SECTIONS])
                    (jobs_query,) = self.server.queries("table_rows")
                    self.assertEqual(jobs_query["filter"], {"claim_id": claim})
                    asked = [query for query in self.server.queries() if query is not jobs_query]
                    self.assertEqual({query["claim"] for query in asked}, {claim})
                    self.server.requests.clear()

    async def test_opens_at_a_closed_claim_selected_in_jobs(self) -> None:
        self._app_with_jobs()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("tab", *["down"] * 4, "enter", "down")
            tree = await self._open(pilot)
            selected = tree.root.children[0]
            await self._loaded(pilot, selected)
            self.assertEqual(selected.data.key, "claim-done")
            lines = "\n".join(self._screen_lines(tree))
            self.assertIn("c" * 40, lines)

    async def test_opens_at_the_top_when_no_claim_is_selected(self) -> None:
        self._app_with_jobs()
        async with self.app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            tree = await self._open_from_jobs(pilot, 3)  # 「最近結案」群組列不是 claim
            self.assertEqual(len(tree.root.children), len(thala_browser.SECTIONS))
            await pilot.press("escape")
            # JOBS 收合或沒有資料時，之前的游標不算數。
            await pilot.press("up", "j")
            tree = await self._open(pilot)
            self.assertEqual(len(tree.root.children), len(thala_browser.SECTIONS))

    # -- 標籤 -----------------------------------------------------------------

    async def test_labels_are_literal_text_cut_to_the_panel_width(self) -> None:
        detail = "等待 [review] 完成 [/x] \x1b[31m" + "很長的說明" * 40
        self.server.state.doctor = doctor_view(entries=[{"kind": "k", "detail": detail}])
        for width in (68, 120):
            with self.subTest(width=width):
                self.app = make_app()
                self.app.jobs_poller.client = ThalaMonitorClient(self.server.path)
                async with self.app.run_test(size=(width, 24)) as pilot:
                    tree = await self._open(pilot)
                    await self._expand(pilot, tree, 1)
                    self.assertEqual(tree.max_scroll_x, 0)
                    lines = self._screen_lines(tree)
                    (row,) = [line for line in lines if "detail=" in line]
                    self.assertIn("等待 [review] 完成 [/x] [31m很長", row)
                    self.assertTrue(row.rstrip().endswith("…"), row)
                    self.assertNotIn("\x1b", "".join(lines))
                    self.assertIsNone(self.app._exception)

    async def test_long_ids_are_shortened_in_the_middle_so_the_marks_stay_readable(self) -> None:
        name = "issue-43-" + "very-long-" * 4 + "round-2"
        blocked = {"actions": [], "blocked_reasons": [{"retry_exhausted": "build"}]}
        self._use(
            claims=[claim_status(name, rendered=blocked), claim_status("issue-44", rendered=blocked)],
            closures=[closure_view(name, 1, closure={"reject": {"reason": "x", "decided_by": "cancel-1"}})],
            queue=[[name, {"final_approval": "ship-1"}]],
        )
        for width, shown in ((68, "issue-43-v…g-round-2"), (160, name)):
            with self.subTest(width=width):
                self.app = make_app()
                self.app.jobs_poller.client = ThalaMonitorClient(self.server.path)
                async with self.app.run_test(size=(width, 40)) as pilot:
                    tree = await self._open(pilot)
                    for index in (2, 3, 4):
                        await self._expand(pilot, tree, index)
                    question, waiting, idle, closed = [
                        line for line in self._screen_lines(tree) if "issue-4" in line
                    ]
                    self.assertIn("  final_approval=ship-1", question)
                    self.assertIn(f"▶ {shown}  [待主 agent 回答] [需 cancel ", waiting)
                    self.assertIn("▶ issue-44  [需 cancel 或調整授權] ", idle)
                    self.assertIn(f"▶ {shown}  [已結案（cancel）] ", closed)

    # -- 全文 -----------------------------------------------------------------

    async def _view(self, pilot, text: str):
        section = Entry(key="s", label="節", load=lambda session: Loaded((Entry(key="t", label="長文 [/x]", text=lambda: text),)))
        with patch.object(thala_browser, "SECTIONS", (section,)):
            tree = await self._open(pilot)
        await self._expand(pilot, tree, 0)
        await pilot.press("down", "enter")
        await pilot.pause()
        return self.app.screen.query_one("#thala-text")

    async def test_enter_on_a_leaf_opens_the_full_text_and_escape_goes_back(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            await self._expand(pilot, tree, 0)
            browser = self.app.screen
            await pilot.press("down", "enter")
            await pilot.pause()
            area = self.app.screen.query_one("#thala-text")
            self.assertTrue(area.read_only)
            self.assertIn('"future_field": {', area.text)
            before = area.text
            await pilot.press("x", "backspace", "ctrl+z", "j", "t", "c", "question_mark", "q")
            self.assertEqual(area.text, before)
            await pilot.press("escape")
            self.assertIs(self.app.screen, browser)
            await pilot.press("escape")
            self.assertEqual(len(self.app.screen_stack), 1)

    async def test_viewer_scrolls_with_keys_and_loads_long_text_in_steps(self) -> None:
        chunk = 2_000
        text = "\n".join(f"第 {index} 行\x1b" for index in range(1_000))
        clean = text.replace("\x1b", "")
        with patch.object(thala_browser, "TEXT_CHUNK", chunk):
            async with self.app.run_test(size=(80, 24)) as pilot:
                area = await self._view(pilot, text)
                self.assertEqual(area.text, clean[:chunk])
                self.assertIn(r"長文 \[/x]", str(area.border_title))  # Textual 以跳脫後的 markup 回傳標題
                self.assertIn(f"{len(clean):,} 字", str(area.border_title))
                self.assertIn("已載入 2,000 字", str(area.border_subtitle))
                previous = -1.0
                for _ in range(200):
                    await pilot.press("pagedown")
                    await pilot.pause()
                    if area.scroll_y == previous:
                        break
                    # 每次至多前進一頁：載入下一段時畫面不會跳走。
                    self.assertLessEqual(area.scroll_y - max(previous, 0), area.size.height)
                    self.assertGreater(area.scroll_y, previous)
                    previous = area.scroll_y
                self.assertEqual(area.text, clean)
                self.assertNotIn("已載入", str(area.border_subtitle))
                await pilot.press("ctrl+z")
                self.assertEqual(area.text, clean, "復原鍵不得拿掉已載入的內容")

    async def test_wheel_scrolling_keeps_its_place_when_more_text_is_loaded(self) -> None:
        """滾輪不移動游標：載入下一段後畫面不得跳回游標所在的開頭，游標也不得被推走。"""
        text = "\n".join(f"第 {index} 行" for index in range(1_000))
        with patch.object(thala_browser, "TEXT_CHUNK", 1_000):
            async with self.app.run_test(size=(80, 24)) as pilot:
                area = await self._view(pilot, text)
                loaded = area.max_scroll_y
                area.scroll_to(y=loaded, animate=False)
                await pilot.pause()
                await pilot.pause()
                self.assertGreater(area.max_scroll_y, loaded)
                self.assertEqual(area.scroll_y, loaded)
                self.assertEqual(area.cursor_location, (0, 0))

    async def test_single_very_long_line_is_broken_up_but_complete(self) -> None:
        """真實的 job 輸出可達十幾萬字且沒有換行；不折開的話每按一鍵要等近一秒。"""
        text = "這是 text word 內容 " * 30_000
        async with self.app.run_test(size=(80, 24)) as pilot:
            area = await self._view(pilot, text)
            location = (0, 3_000)
            area.move_cursor(location)
            while self.app.screen._shown < len(text):
                area.scroll_to(y=area.max_scroll_y, animate=False)
                await pilot.pause()
            self.assertEqual(area.cursor_location, location)
            self.assertEqual(area.text.replace("\n", ""), text)
            self.assertLessEqual(max(map(len, area.text.split("\n"))), 2 * thala_browser.TEXT_LINE_LIMIT)

    # -- 結束 -----------------------------------------------------------------

    async def test_result_arriving_after_the_browser_closed_is_ignored(self) -> None:
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            browser, node = self.app.screen, tree.root.children[0]
            await pilot.press("escape")
            await pilot.pause()
            for result in (Loaded((Entry(key="late", label="遲到"),)), "遲到的失敗"):
                browser._loading.add(node.id)  # 正在關閉時：樹已拆掉，瀏覽器還沒收到通知
                browser.on_thala_browser_node_loaded(ThalaBrowser.NodeLoaded(node, result))

    async def test_quitting_during_a_query_does_not_wait_for_it(self) -> None:
        self.server.overrides["runtime_status"] = lambda query: "hang"
        started = 0.0
        async with self.app.run_test(size=(80, 24)) as pilot:
            tree = await self._open(pilot)
            tree.root.children[0].expand()
            await self._until(pilot, lambda: self.server.queries(), "沒有送出查詢")
            await pilot.press("escape")
            started = time.monotonic()
            await pilot.press("q")
        self.assertLess(time.monotonic() - started, 2.0)


def test_query_thread_does_not_hold_the_process(tmp_path) -> None:
    """整個行程的結束也不等查詢（Textual 的 thread worker 會等到逾時）。"""
    script = tmp_path / "quit_during_query.py"
    script.write_text(
        "import asyncio, sys, time\n"
        "sys.path[:0] = [%r, %r]\n"
        "from test_cockpit_jobs_ux import make_app\n"
        "from paulshaclaw.thala.monitor import ThalaMonitorClient\n"
        "async def main():\n"
        "    app = make_app()\n"
        "    app.jobs_poller.client = ThalaMonitorClient(sys.argv[1])\n"
        "    async with app.run_test(size=(80, 24)) as pilot:\n"
        "        await pilot.press('m')\n"
        "        await pilot.press('enter')\n"
        "        await pilot.pause(0.2)\n"
        "    print(time.time())\n"
        "asyncio.run(main())\n" % (str(REPO_ROOT), str(REPO_ROOT / "tests")),
        encoding="utf-8",
    )
    with FakeMonitorServer() as server:
        server.overrides["runtime_status"] = lambda query: "hang"
        result = subprocess.run([sys.executable, str(script), server.path], capture_output=True, text=True, timeout=30)
        finished = time.time()
        assert server.queries() == [{"query": "runtime_status"}]
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert finished - float(result.stdout) < 2.0
