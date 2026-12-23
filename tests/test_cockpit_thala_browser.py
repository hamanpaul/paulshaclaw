"""``m`` 全畫面 Thala 瀏覽器：展開才查詢、失敗只影響該節點、唯讀全文。"""
from __future__ import annotations

import subprocess
import sys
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
from paulshaclaw.cockpit.thala_entries import Entry, Loaded
from paulshaclaw.thala.monitor import ThalaMonitorClient
from test_cockpit_jobs_ux import make_app
from thala_fake_monitor import FakeMonitorServer, FakeMonitorState, doctor_view, runtime_view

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
        node = tree.root.children[index]
        tree.select_node(node)
        await pilot.press("enter")
        await self._until(pilot, lambda: node.children and node.id not in self.app.screen._loading, "查詢沒有結束")
        await pilot.pause()
        return node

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
            self.assertEqual(self._labels(tree.root), ["執行環境", "診斷"])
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
