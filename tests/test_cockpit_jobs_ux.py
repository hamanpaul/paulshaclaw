"""JOBS 面板 Tree 化後的 UX 行為測試（#264 焦點/鍵盤/滑鼠/捲動）。

新版 JOBS（paulshaclaw/cockpit/jobs_panel.JobsPanel）是可 focus 的 Tree，
取代舊的不可互動 Static——這裡驗證的是「操作起來對不對」，內容渲染的斷言
在 tests/test_cockpit_thala_jobs.py 已覆蓋，不重複。
"""
from __future__ import annotations

import time
import unittest
from unittest.mock import patch

try:
    from textual.app import App as _TextualApp

    HAS_TEXTUAL = hasattr(_TextualApp, "run_test")
except Exception:  # pragma: no cover - textual 未安裝時整檔跳過
    HAS_TEXTUAL = False

from paulshaclaw.cockpit.app import CockpitApp
from paulshaclaw.cockpit.actions import LayoutActionService
from paulshaclaw.cockpit.help import HelpModal
from paulshaclaw.cockpit.models import PaneRecord
from paulshaclaw.cockpit.thala_browser import ThalaBrowser
from thala_fake_monitor import StaticJobsPoller, claim_status, jobs_view_from


def pane_record(
    pane_id,
    *,
    session_name="main",
    window_index="0",
    title="pane",
    command="bash",
    left=0,
    top=0,
    width=80,
    height=24,
    active=False,
    summary="",
):
    return PaneRecord(
        pane_id=pane_id,
        session_name=session_name,
        window_index=window_index,
        title=title,
        command=command,
        left=left,
        top=top,
        width=width,
        height=height,
        active=active,
        summary=summary,
    )


# %0 是 cockpit 本身；%1 是它的 active slot；%2/%3 是 WORK 候選列（既有測試沿用的版面）。
DEFAULT_PANES = (
    pane_record("%0", title="cockpit", active=True),
    pane_record("%1", title="slot", left=81, width=119, height=50),
    pane_record("%2", title="agent", top=25, height=12),
    pane_record("%3", title="pytest", top=38, height=12),
)


def make_app(*, jobs_view=None, panes=DEFAULT_PANES, **extra) -> CockpitApp:
    view = jobs_view if jobs_view is not None else jobs_view_from([])
    app = CockpitApp.from_snapshot(
        panes=panes,
        cockpit_pane_id="%0",
        cockpit_session_name="main",
        jobs_by_pane={},
        actions=LayoutActionService(),
        pane_loader=lambda *, cockpit_pane_id: panes,
        jobs_poller=StaticJobsPoller(view),
        **extra,
    )
    return app


def _ready_group_status(count: int):
    """`count` 個互不相干、沒有 job 的 claim——各自一個葉節點，方便單純驗證捲動/游標移動。"""
    return jobs_view_from([claim_status(f"claim-routine-{index:02d}") for index in range(count)])


def _multi_phase_status():
    """一個 claim 同時有執行中與等待啟動的 job：執行中的 claim 預設展開。"""
    return jobs_view_from(
        [
            claim_status(
                "claim-running",
                running_jobs=[{"job": "job-1", "attempt": 1}],
                pending_launch=[{"job": "job-2", "attempt": 1}],
            )
        ]
    )


def _needs_human_status():
    """待主 agent 回答且帶 thala 原因字串：預設收合，展開後看得到原因行。"""
    return jobs_view_from(
        [
            claim_status(
                "claim-needs-answer",
                rendered={"actions": ["candidate-worktree-dirty：需人工確認"], "action_attempts": [None]},
            )
        ],
        [["claim-needs-answer", {"final_approval": "ship-1"}]],
    )


async def _tab_until(pilot, app, target_id: str, *, max_presses: int = 6) -> bool:
    """連按 tab 直到 focus 落在 `target_id`（或超過上限）；回傳是否成功命中。

    只有 #work-list 與 #global-jobs 兩個 focusable widget，理論上一次 tab 就會
    輪到對方，但 Header/Footer 未來若也變 focusable 不該讓測試脆得一按就炸。
    """
    for _ in range(max_presses):
        await pilot.press("tab")
        await pilot.pause()
        if getattr(app.focused, "id", None) == target_id:
            return True
    return False


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsFocusTests(unittest.IsolatedAsyncioTestCase):
    async def test_tab_cycles_focus_into_jobs_panel_and_back(self) -> None:
        app = make_app(jobs_view=_ready_group_status(3))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            self.assertEqual(getattr(app.focused, "id", None), "work-list")

            reached_jobs = await _tab_until(pilot, app, "global-jobs")
            self.assertTrue(reached_jobs, "tab 應該最終會輪到 #global-jobs")

            reached_work = await _tab_until(pilot, app, "work-list")
            self.assertTrue(reached_work, "再 tab 下去應該會輪回 #work-list")

    async def test_click_on_jobs_panel_moves_focus(self) -> None:
        app = make_app(jobs_view=_ready_group_status(3))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            self.assertEqual(getattr(app.focused, "id", None), "work-list")

            await pilot.click("#global-jobs")
            await pilot.pause()

            self.assertEqual(getattr(app.focused, "id", None), "global-jobs")


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsKeyboardRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_down_in_jobs_panel_moves_tree_cursor_not_work_selection(self) -> None:
        app = make_app(jobs_view=_ready_group_status(5))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            jobs = app.query_one("#global-jobs")
            selected_before = app.state.selected_pane
            cursor_before = jobs.cursor_line

            await _tab_until(pilot, app, "global-jobs")
            await pilot.press("down")
            await pilot.pause()

            # tree 游標動了……
            self.assertNotEqual(jobs.cursor_line, cursor_before)
            # ……但 WORK 的選取狀態完全沒被碰到，兩個清單互不干擾。
            self.assertEqual(app.state.selected_pane, selected_before)

    async def test_down_in_work_list_still_moves_work_selection(self) -> None:
        """既有行為不回歸：WORK 有 focus 時 down 仍動 WORK 選擇。"""
        app = make_app(jobs_view=_ready_group_status(2))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            self.assertEqual(getattr(app.focused, "id", None), "work-list")
            selected_before = app.state.selected_pane

            await pilot.press("down")
            await pilot.pause()

            self.assertNotEqual(app.state.selected_pane, selected_before)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsExpandCollapseTests(unittest.IsolatedAsyncioTestCase):
    async def test_enter_toggles_expand_on_running_claim(self) -> None:
        """執行中的 claim 預設展開（job 子節點可見）；job 是葉、enter 不觸發 toggle，
        需先 down 把游標落到 claim 節點，再按 enter 收／展開（Tree 原生 toggle）。"""
        app = make_app(jobs_view=_multi_phase_status())
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            jobs = app.query_one("#global-jobs")
            (group_node,) = jobs.root.children
            # 執行中的 claim 預設展開（job 子節點可見）。
            self.assertTrue(group_node.is_expanded)
            self.assertEqual(len(group_node.children), 2)

            await _tab_until(pilot, app, "global-jobs")
            await pilot.pause()
            await pilot.press("down")  # 游標從根落到群節點
            await pilot.pause()

            await pilot.press("enter")
            await pilot.pause()
            self.assertFalse(group_node.is_expanded)

            await pilot.press("enter")
            await pilot.pause()
            self.assertTrue(group_node.is_expanded)

    async def test_needs_human_group_defaults_collapsed_until_operator_expands(self) -> None:
        app = make_app(jobs_view=_needs_human_status())
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            jobs = app.query_one("#global-jobs")
            (group_node,) = jobs.root.children

            self.assertFalse(group_node.is_expanded)
            self.assertTrue(len(group_node.children) >= 1, "待回答的 claim 應該掛出原因 child")
            await _tab_until(pilot, app, "global-jobs")
            await pilot.pause()
            await pilot.press("down")  # 游標從根落到群節點
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            self.assertTrue(group_node.is_expanded)
            detail_text = str(group_node.children[0].label)
            self.assertIn("↳", detail_text)
            self.assertIn("candidate-worktree-dirty", detail_text)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsPanelCollapseTests(unittest.IsolatedAsyncioTestCase):
    async def test_collapsed_panel_stays_empty_after_resize_and_refills_on_expand(self) -> None:
        """`j` 收合會改變面板大小、觸發 resize：不得把節點畫回只剩一列的面板。"""
        app = make_app(jobs_view=_ready_group_status(3))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            jobs = app.query_one("#global-jobs")
            self.assertEqual(len(jobs.root.children), 3)
            await pilot.press("j")
            await pilot.pause()
            self.assertEqual(len(jobs.root.children), 0)
            await pilot.resize_terminal(70, 40)
            await pilot.pause()
            self.assertEqual(len(jobs.root.children), 0)
            self.assertEqual(str(jobs.border_title), "JOBS ▸ · 3 open")  # 標題仍看得到摘要
            await pilot.press("j")
            await pilot.pause()
            self.assertEqual(len(jobs.root.children), 3)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsScrollingTests(unittest.IsolatedAsyncioTestCase):
    async def test_scrolling_past_max_height_advances_scroll_offset(self) -> None:
        # max_height 展開態是 12：25 個 claim 保證超過一頁，逼出直向捲動。
        app = make_app(jobs_view=_ready_group_status(25))
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            jobs = app.query_one("#global-jobs")
            self.assertEqual(jobs.scroll_offset.y, 0)

            await _tab_until(pilot, app, "global-jobs")
            for _ in range(30):
                await pilot.press("down")
            await pilot.pause()

            self.assertGreater(jobs.scroll_offset.y, 0)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class RefreshTickUnderModalTests(unittest.IsolatedAsyncioTestCase):
    """`m`／`?` 開著時遇到週期刷新：cockpit 不得結束，主畫面照常更新（終審 #6）。"""

    MODALS = (("m", ThalaBrowser), ("question_mark", HelpModal))

    async def test_refresh_timer_does_not_end_the_app_while_a_modal_is_open(self) -> None:
        for key, modal in self.MODALS:
            with self.subTest(modal=modal.__name__):
                app = make_app(jobs_view=_ready_group_status(2))
                with patch("paulshaclaw.cockpit.app.REFRESH_INTERVAL_SECONDS", 0.05):
                    async with app.run_test(size=(100, 40)) as pilot:
                        await pilot.press(key)
                        await pilot.pause()
                        self.assertIsInstance(app.screen, modal)
                        with patch.object(app, "_refresh_banner") as refresh_banner:
                            await pilot.pause(0.3)
                        self.assertTrue(app.is_running)
                        self.assertIsNone(app._exception)
                        self.assertIsInstance(app.screen, modal)
                        # 週期刷新確實有跑到主畫面的最後一步（JOBS 之後的 banner）。
                        self.assertGreaterEqual(refresh_banner.call_count, 1)

    async def test_jobs_failure_does_not_end_the_app(self) -> None:
        app = make_app(jobs_view=_ready_group_status(2))
        with patch("paulshaclaw.cockpit.app.REFRESH_INTERVAL_SECONDS", 0.05):
            async with app.run_test(size=(100, 40)) as pilot:
                await pilot.pause()
                with patch.object(app, "_refresh_jobs_panel", side_effect=RuntimeError("boom")) as refresh:
                    await pilot.pause(0.3)
                self.assertGreaterEqual(refresh.call_count, 2)
                self.assertTrue(app.is_running)
                self.assertIsNone(app._exception)

    async def test_failed_work_list_rebuild_is_retried_on_the_next_refresh(self) -> None:
        """重建清單中途失敗時不得記成「已更新」，否則內容沒再變之前都停在舊清單。"""
        panes = [*DEFAULT_PANES]
        app = make_app(jobs_view=_ready_group_status(2))
        app.pane_loader = lambda *, cockpit_pane_id: tuple(panes)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause()
            work = app.query_one("#work-list")
            panes[-1] = pane_record("%9", title="new", top=38, height=12)
            with patch.object(app, "_main_widget", side_effect=LookupError("boom")):
                app._on_refresh_tick()
            app._on_refresh_tick()
            await pilot.pause()
            self.assertEqual([item.pane_id for item in work.children], ["%1", "%2", "%9"])

    async def test_closing_a_modal_refreshes_the_main_screen_at_once(self) -> None:
        """開著的期間 pane 有變化：一關閉就看到，不等下一次週期刷新。"""
        for key, modal in self.MODALS:
            with self.subTest(modal=modal.__name__):
                panes = [*DEFAULT_PANES]
                app = make_app(jobs_view=_ready_group_status(2))
                app.pane_loader = lambda *, cockpit_pane_id: tuple(panes)
                async with app.run_test(size=(100, 40)) as pilot:
                    await pilot.pause()
                    work = app.query_one("#work-list")
                    await pilot.press(key)
                    await pilot.pause()
                    panes[-1] = pane_record("%9", title="new", top=38, height=12)
                    app.jobs_poller.view = _ready_group_status(5)
                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertNotIsInstance(app.screen, modal)
                    self.assertEqual([item.pane_id for item in work.children], ["%1", "%2", "%9"])
                    self.assertEqual(str(app.query_one("#global-jobs").border_title), "JOBS · 5 open")

    async def test_main_screen_keeps_updating_under_a_modal(self) -> None:
        """刷新時 modal 開著：WORK 與 JOBS 仍寫到主畫面，關閉後不會停在舊清單。"""
        for key, modal in self.MODALS:
            with self.subTest(modal=modal.__name__):
                panes = [*DEFAULT_PANES]
                app = make_app(jobs_view=_ready_group_status(2))
                app.pane_loader = lambda *, cockpit_pane_id: tuple(panes)
                async with app.run_test(size=(100, 40)) as pilot:
                    await pilot.pause()
                    work = app.query_one("#work-list")
                    jobs = app.query_one("#global-jobs")
                    self.assertEqual([item.pane_id for item in work.children], ["%1", "%2", "%3"])
                    await pilot.press(key)
                    await pilot.pause()
                    self.assertIsInstance(app.screen, modal)

                    panes[-1] = pane_record("%9", title="new", top=38, height=12)
                    app.jobs_poller.view = _ready_group_status(5)
                    app._on_refresh_tick()
                    await pilot.pause()
                    self.assertEqual(str(jobs.border_title), "JOBS · 5 open")
                    self.assertEqual(len(jobs.root.children), 5)

                    await pilot.press("escape")
                    await pilot.pause()
                    self.assertNotIsInstance(app.screen, modal)
                    self.assertEqual([item.pane_id for item in work.children], ["%1", "%2", "%9"])


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class FreshnessAtRenderTimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_ages_keep_growing_between_polls(self) -> None:
        """輪詢間隔 600 秒時同一份結果會重畫很多次；推導時間不得停在取得當下（終審 #3）。"""
        fetched = int(time.time()) - 600
        view = jobs_view_from([claim_status("claim-a", derived_unix=fetched - 5)], now=fetched)
        self.assertEqual(view.claims[0].freshness, "推導 5s前")  # 取得當下
        app = make_app(jobs_view=view)

        def row() -> str:
            return str(app.query_one("#global-jobs").root.children[0].label)

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            self.assertIn("推導 10m前", row())
            with patch("paulshaclaw.cockpit.app.time.time", return_value=fetched + 7_200.0):
                app._on_refresh_tick()
                self.assertIn("推導 2h前", row())
            with patch("paulshaclaw.cockpit.app.time.time", return_value=fetched + 86_400.0):
                app._on_refresh_tick()
                self.assertIn("推導 1d前", row())
