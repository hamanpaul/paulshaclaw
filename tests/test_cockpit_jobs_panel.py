"""cockpit jobs_panel 模組測試：狀態配色 + JobsPanel（Tree）widget 的重建行為。

節點內容由 thala_jobs.build_claim_nodes 產生（claim 為中心，M6 WP-C6）。
"""
from __future__ import annotations

import unittest

try:
    from textual.app import App as _TextualApp, ComposeResult

    HAS_TEXTUAL = hasattr(_TextualApp, "run_test")
except Exception:  # pragma: no cover - textual not installed
    _TextualApp = object  # type: ignore
    ComposeResult = None  # type: ignore
    HAS_TEXTUAL = False

from paulshaclaw.cockpit.jobs_panel import JobsPanel, _display_width, status_style
from paulshaclaw.cockpit.thala_jobs import build_claim_nodes
from thala_fake_monitor import claim_status, jobs_view_from


class StatusStyleTests(unittest.TestCase):
    def test_status_style_five_buckets(self):
        """#308 owner 裁決：glyph 統一「•」，五桶顏色——wait-for-start 白、
        working 綠、broke 紅、wait-confirm 橘、finished 灰；未知退中性。"""
        # 白＝終端預設前景（#317）
        self.assertEqual(status_style("ready"), ("•", ""))
        self.assertEqual(status_style("blocked"), ("•", ""))
        self.assertEqual(status_style("running"), ("•", "#22C55E"))
        self.assertEqual(status_style("failed"), ("•", "#EF4444"))
        self.assertEqual(status_style("needs_human"), ("•", "#F97316"))
        self.assertEqual(status_style("attention"), ("•", "#F97316"))
        self.assertEqual(status_style("passed"), ("•", "#94A3B8"))
        self.assertEqual(status_style("exited"), ("•", "#94A3B8"))
        # 未知狀態退更暗的中性色，不與 finished 撞色（#311）。
        glyph, color = status_style("mystery-state")
        self.assertEqual(glyph, "•")
        self.assertEqual(color, "#64748B")


def _view(*, extra_reason: bool = True, more_claims: int = 0):
    actions = ["等 CI"] + (["再等一下"] if extra_reason else [])
    claims = [
        claim_status(
            "claim-abc",
            running_jobs=[{"job": "job-1", "attempt": 1}],
            rendered={"actions": actions, "action_attempts": [None] * len(actions)},
        )
    ]
    claims.extend(claim_status(f"claim-zzz-{index}") for index in range(more_claims))
    return jobs_view_from(claims)


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed")
class JobsPanelWidgetTests(unittest.IsolatedAsyncioTestCase):
    class _HostApp(_TextualApp):
        def compose(self) -> "ComposeResult":
            yield JobsPanel(id="global-jobs")

    @staticmethod
    def _show(panel: JobsPanel, view) -> None:
        panel.set_nodes(lambda width: build_claim_nodes(view, width))

    async def test_set_nodes_builds_expected_node_structure(self):
        app = self._HostApp()
        async with app.run_test(size=(100, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            self._show(panel, _view())
            await pilot.pause()
            self.assertEqual(len(panel.root.children), 1)
            claim_node = panel.root.children[0]
            self.assertEqual(claim_node.data, "claim-abc")
            self.assertTrue(claim_node.is_expanded)  # 執行中的 claim 預設展開
            keys = [child.data for child in claim_node.children]
            self.assertEqual(
                keys,
                ["claim-abc/job/running/job-1#1", "claim-abc/reason/0", "claim-abc/reason/1"],
            )

    async def test_manual_collapse_survives_next_rebuild(self):
        app = self._HostApp()
        async with app.run_test(size=(100, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            self._show(panel, _view())
            await pilot.pause()
            collapsed_node = panel.root.children[0]
            collapsed_node.collapse()  # 使用者手動收合（會 post NodeCollapsed）
            await pilot.pause()

            # 內容不同才會真的重建；再換回來，同 key 的手動收合仍蓋過預設展開。
            self._show(panel, _view(extra_reason=False))
            await pilot.pause()
            self._show(panel, _view())
            await pilot.pause()
            self.assertIsNot(panel.root.children[0], collapsed_node)
            self.assertFalse(panel.root.children[0].is_expanded)

    async def test_cursor_position_preserved_across_rebuild(self):
        app = self._HostApp()
        async with app.run_test(size=(100, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            self._show(panel, _view())
            await pilot.pause()
            reason_node = panel.root.children[0].children[1]
            panel.select_node(reason_node)
            await pilot.pause()
            self.assertEqual(panel.cursor_node.data, "claim-abc/reason/0")

            self._show(panel, _view(more_claims=2))
            await pilot.pause()
            self.assertEqual(panel.cursor_node.data, "claim-abc/reason/0")

    async def test_set_message_shows_single_leaf(self):
        app = self._HostApp()
        async with app.run_test(size=(100, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            self._show(panel, _view())
            await pilot.pause()
            panel.set_message("degraded：thala 不可用", "#FBBF24")
            await pilot.pause()
            self.assertEqual(len(panel.root.children), 1)
            self.assertEqual(panel.root.children[0].data, "__message__")

    async def test_no_rebuild_when_projection_unchanged(self):
        app = self._HostApp()
        async with app.run_test(size=(100, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            self._show(panel, _view())
            await pilot.pause()
            before = panel.root.children[0]
            # 同樣內容的新 JobsView（新物件、文字投影相同）不重建，避免閃爍與 cursor 抖動。
            self._show(panel, _view())
            await pilot.pause()
            self.assertIs(before, panel.root.children[0])

    async def test_resize_rebuilds_from_cached_builder_with_new_width(self):
        """on_resize 以快取的 builder 依新寬度重建（不等下一輪 thala 輪詢）。"""
        app = self._HostApp()
        widths: list[int] = []
        view = _view()

        def builder(width: int):
            widths.append(width)
            return build_claim_nodes(view, width)

        async with app.run_test(size=(120, 40)) as pilot:
            panel = app.query_one("#global-jobs", JobsPanel)
            panel.set_nodes(builder)
            await pilot.pause()
            before = len(widths)
            await pilot.resize_terminal(70, 40)
            await pilot.pause()
            self.assertGreater(len(widths), before)
            self.assertLess(widths[-1], widths[0])
            label = str(panel.root.children[0].label)
            # 主列（加上 Tree 的兩欄展開箭頭）不超過新寬度。
            self.assertLessEqual(_display_width(label) + 2, widths[-1])
            panel.set_message("degraded", "#FBBF24")
            await pilot.pause()
            calls = len(widths)
            await pilot.resize_terminal(90, 40)
            await pilot.pause()
            self.assertEqual(len(widths), calls)  # 顯示訊息後不再用舊 builder 重建


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
