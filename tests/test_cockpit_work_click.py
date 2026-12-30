"""WORK 清單點擊行為（issue #409）：以實際 Pilot 點擊事件驗證單次 Selected、雙擊窗、渲染欄位。

fixture 沿用 test_cockpit_three_layer 的 make_app／FakeActions／FakeClock，不另起一套。
"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from rich.cells import cell_len
from textual.widgets import ListView, Static

import test_cockpit_three_layer as fx
from paulshaclaw.cockpit.app import CockpitApp, WorkItem
from paulshaclaw.cockpit.models import PaneRecord


def _spy_selected():
    """計數 CockpitApp.on_list_view_selected 的呼叫次數（Textual 以 cls.__dict__ 分派，需 patch 類別屬性）。"""
    original = CockpitApp.on_list_view_selected
    return patch.object(CockpitApp, "on_list_view_selected", autospec=True, side_effect=original)


class WorkClickTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_click_posts_one_selected_and_only_moves_cursor(self) -> None:
        actions = fx.FakeActions()
        clock = fx.FakeClock()
        app = fx.make_app(actions=actions, clock=clock)
        with _spy_selected() as spy:
            async with app.run_test(size=(100, 40)) as pilot:
                await pilot.pause()
                await pilot.click("#row-2")
                await pilot.pause()
                self.assertEqual(spy.call_count, 1)
                work_list = app.query_one("#work-list", ListView)
                # DEFAULT_PANES：row-1 為 active 首列，row-2（%2）是候選第 0 列 → 清單 index 1。
                self.assertEqual(work_list.index, 1)
                self.assertEqual(app.state.selected_pane.pane_id, "%2")
        self.assertEqual(actions.swaps(), [])
        self.assertEqual(app._last_click, ("%2", clock.now))

    async def test_two_clicks_within_window_switch_once(self) -> None:
        actions = fx.FakeActions()
        clock = fx.FakeClock()
        app = fx.make_app(actions=actions, clock=clock)
        with _spy_selected() as spy:
            async with app.run_test(size=(100, 40)) as pilot:
                await pilot.pause()
                await pilot.click("#row-2")
                clock.now += 0.1
                await pilot.click("#row-2")
                await pilot.pause()
                self.assertEqual(spy.call_count, 2)
        self.assertEqual(actions.swaps(), [("swap", "%2", "%1")])

    async def test_two_clicks_one_second_apart_do_not_switch(self) -> None:
        actions = fx.FakeActions()
        clock = fx.FakeClock()
        app = fx.make_app(actions=actions, clock=clock)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.click("#row-2")
            clock.now += 1.0
            await pilot.click("#row-2")
            await pilot.pause()
        self.assertEqual(actions.swaps(), [])
        self.assertEqual(app._last_click, ("%2", clock.now))

    async def test_click_on_removed_row_is_swallowed(self) -> None:
        actions = fx.FakeActions()
        app = fx.make_app(actions=actions, clock=fx.FakeClock())
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            work_list = app.query_one("#work-list", ListView)
            stale_item = work_list.children[1]
            # 列表在點擊前被重建，原本的列已不在清單中。
            app.state = app.state.move_selection(1)
            app._refresh_widgets()
            await pilot.pause()
            self.assertNotIn(stale_item, work_list._nodes)
            with _spy_selected() as spy:
                # 模擬點擊到已被移除的列：事件由 work-list 分派，不得拋例外、不得產生 Selected。
                work_list.post_message(WorkItem._ChildClicked(stale_item))
                await pilot.pause()
                self.assertEqual(spy.call_count, 0)
        self.assertEqual(actions.swaps(), [])
        self.assertIsNone(app._last_click)

    async def test_enter_switches_selected_candidate(self) -> None:
        actions = fx.FakeActions()
        app = fx.make_app(actions=actions, clock=fx.FakeClock())
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
        self.assertEqual(actions.swaps(), [("swap", "%2", "%1")])

    async def test_double_click_on_active_row_is_noop(self) -> None:
        actions = fx.FakeActions()
        clock = fx.FakeClock()
        app = fx.make_app(actions=actions, clock=clock)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            await pilot.click("#row-1")
            clock.now += 0.1
            await pilot.click("#row-1")
            await pilot.pause()
        self.assertEqual(actions.swaps(), [])
        self.assertIsNone(app._last_click)


def _row_plain(static: Static) -> str:
    renderable = static.renderable
    return renderable.plain if hasattr(renderable, "plain") else str(renderable)


class WorkRenderTests(unittest.IsolatedAsyncioTestCase):
    async def test_rows_align_session_column_and_count_matches_bottom(self) -> None:
        panes = (
            fx.pane_record("%0", title="cockpit", width=120, height=40),
            fx.pane_record("%1", title="slot", left=81, width=119, height=50),
            fx.pane_record("%2", title="agent", top=25, height=12, summary="編譯中 agent"),
            fx.pane_record("%3", title="pytest", top=38, height=12),
        )
        app = fx.make_app(panes=panes, clock=fx.FakeClock())
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            work_list = app.query_one("#work-list", ListView)
            rows = [_row_plain(child.query_one(Static)) for child in work_list.children]

            # 首列為 active（%1），不含 ACTIVE 字樣，前綴 ● 與其他列的 › ／空白同佔兩格。
            self.assertEqual(len(rows), 3)
            self.assertTrue(rows[0].startswith("● main:0 %1 "))
            self.assertNotIn("ACTIVE", rows[0])
            self.assertTrue(rows[1].startswith("› main:0 %2 "))
            self.assertTrue(rows[2].startswith("  main:0 %3 "))

            # session 起始欄（顯示寬度）各列相同，即使其中一列摘要含中文。
            starts = {cell_len(row[: row.index("main:0")]) for row in rows}
            self.assertEqual(starts, {2})

            # 底部副標數量等於畫面列數。
            self.assertEqual(work_list.border_subtitle, f"main:0 · {len(rows)} panes")


if __name__ == "__main__":
    unittest.main()
