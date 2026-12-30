from __future__ import annotations

import time
from collections.abc import Callable

from paulshaclaw.thala.poller import ThalaJobsPoller
from paulshaclaw.thala.view import JobsView

from . import branding, cost_bar, sysmon

try:
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.widgets import Footer, Header, ListItem, ListView, Static
except Exception:  # pragma: no cover - fallback when textual not installed
    # Minimal stubs so module is importable without textual installed.
    from typing import Any, Generic, Iterable, TypeVar

    T = TypeVar("T")

    class App(Generic[T]):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.screen = None

        def set_interval(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover - noop
            return None

        def query_one(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover - noop
            raise LookupError("query_one unavailable in textual fallback")

        def push_screen(self, screen: Any) -> None:  # pragma: no cover - noop
            self.screen = screen

        def exit(self) -> None:  # pragma: no cover - noop
            return None

    ComposeResult = Iterable[Any]

    class Binding:  # pragma: no cover - noop
        # 簽名要收 **kwargs：BINDINGS 有用 show= 等 textual 參數，stub 太窄會讓
        # 無 textual 環境在 class body 評估 BINDINGS 時直接 TypeError。
        def __init__(self, key: str, handler: str, description: str, **kwargs: Any) -> None:
            self.key = key
            self.handler = handler
            self.description = description

    class _Widget:  # pragma: no cover - noop
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    Footer = Header = Static = _Widget

    class ListItem(_Widget):
        pass

    class ListView(_Widget):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__()
        def clear(self) -> None:  # pragma: no cover - noop
            pass
        def append(self, item: Any) -> None:  # pragma: no cover - noop
            pass

from .actions import LayoutActionService
from .help import HelpModal, ModalScreen
from .jobs_panel import (
    JobsPanel,
    _display_width,
    _ellipsize_middle,
    _fit_trailer,
    _JOBS_WIDTH_FALLBACK,
    _pad_display,
    _STATUS_DEFAULT,
    _STATUS_STYLE,
    status_style,
)
from .models import JobSummary, PaneRecord
from .store import CockpitState
from .thala_browser import ThalaBrowser
from .thala_jobs import build_claim_nodes, jobs_border, jobs_message


class WorkItem(ListItem):
    """工作清單列：附掛 pane_id 供雙擊偵測直讀（Selected.item.pane_id）。"""

    def __init__(self, *args, pane_id: str | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.pane_id = pane_id


class WorkListView(ListView):
    """WORK 清單：enter 覆寫為直達 app swap action。"""

    def _on_list_item__child_clicked(self, event: ListItem._ChildClicked) -> None:
        # 不呼叫 super()：Textual 依 MRO 會接著執行 ListView 的同名處理函式（設 index、
        # post 一次 Selected）。這裡若再呼叫 super()，父類處理函式會跑兩次，單擊就送出兩次
        # Selected 而被當成雙擊。列已不在清單中時，停止冒泡並阻止父類處理函式執行。
        if event.item not in self._nodes:
            event.stop()
            event.prevent_default()

    def action_select_cursor(self) -> None:
        app = getattr(self, "app", None)
        action = getattr(app, "action_swap_selected", None)
        if callable(action):
            action()


def pane_display_label(pane: PaneRecord) -> str:
    return f"{pane.session_name}:{pane.window_index} {pane.pane_id} {pane.display_summary}"


def format_session_summary(state: CockpitState) -> str:
    """banner 副標：``main · 12 panes · 3 sess``（cockpit pane 不計入 panes 數）。"""
    others = [pane for pane in state.panes if pane.pane_id != state.cockpit_pane_id]
    sessions = {pane.session_name for pane in state.panes}
    return f"{state.cockpit_session_name} · {len(others)} panes · {len(sessions)} sess"


def format_work_pane_subtitle(state: CockpitState) -> str:
    here = state.cockpit_session_name
    if state.cockpit_window_index is not None:
        here = f"{here}:{state.cockpit_window_index}"
    # 數量與 WORK 清單的列數一致：首列（active pane）加上候選列；降級時仍顯示 ⚠ 提示。
    row_count = len(state.candidate_section) + (1 if state.active_pane is not None else 0)
    suffix = (
        f"⚠ {state.degraded_reason}"
        if state.degraded_reason
        else f"{row_count} panes"
    )
    return f"{here} · {suffix}"


#: cockpit `t`（舊 manager tick）在 M6 停用：不送出任何請求、不起任何執行緒（WP-C8）。
MANAGER_TICK_DISABLED_NOTICE = (
    "manager tick 已停用（Thala M6）：cockpit 只經唯讀 consumer 入口查詢 Thala，"
    "不送出任何寫入請求；決策與操作請由主 agent 處理。"
)


# How often the cockpit re-reads the tmux pane list so the work summary stays
# live. Kept at 30s so the periodic redraw isn't a visible flicker; each tick is
# bounded anyway (one `list-panes`, a tiny `ps` only for title-less minicom
# panes) — no large or growing
# reads, so it can't pile up the way an unbounded scan would.
REFRESH_INTERVAL_SECONDS = 30.0
DOUBLE_CLICK_SECONDS = 0.4
#: UI 執行緒每秒看一次 poller 的最新結果（只比對物件身分，有變才重畫）。
# 不用 call_from_thread：它會阻塞背景執行緒等 UI，關閉時可能互相卡住。
JOBS_UI_CHECK_SECONDS = 1.0

# htop 風系統監控要「即時但不吃資源」：把「高頻 /proc 監控」與「低頻 tmux pane 重載」拆成兩個 tick。
# 這條只讀 /proc（CPU/Mem/Swp/I/O/Net）＋就地更新 banner 一個 widget——不 fork tmux、不重建清單，
# 故能用 htop 的 ~1.5s 步調而幾乎不佔資源；就地 update + 固定寬橫條 → Textual 只重繪變動的 cell，不閃。
SYSMON_INTERVAL_SECONDS = 1.5


class CockpitApp(App[None]):
    TITLE = "PaulShiaBro Cockpit"
    # 視覺設計系統（OLED slate + run-green）：與模組同層的 cockpit.tcss。
    # textual 未安裝時只是個字串類別屬性，不影響 import；安裝時才載入套用。
    CSS_PATH = "cockpit.tcss"
    # up/down/enter 不再綁在 App 層：focused widget 原生處理（WORK=ListView 游標＋
    # WorkListView enter→swap；JOBS=Tree 游標/展開），交由 textual 的
    # focused-widget-first 按鍵順序接手（見模組頂註記）。
    BINDINGS = [
        Binding("tab", "focus_next", "切換面板"),
        Binding("j", "toggle_jobs", "JOBS 收合"),
        Binding("m", "thala_browser", "thala 狀態"),
        Binding("t", "manager_tick", "tick（已停用）"),
        Binding("c", "focus_cockpit", "回 cockpit"),
        Binding("question_mark", "show_help", "說明"),
        Binding("q", "quit_app", "離開"),
        Binding("ctrl+q", "quit_app", "離開", show=False),
    ]

    def __init__(
        self,
        *,
        state: CockpitState,
        jobs_by_pane: dict[str, tuple[JobSummary, ...]],
        actions: LayoutActionService,
        pane_loader: Callable[..., tuple[PaneRecord, ...]] | None = None,
        clock: Callable[[], float] | None = None,
        jobs_poller: ThalaJobsPoller | None = None,
    ) -> None:
        super().__init__()
        self.state = state
        self.jobs_by_pane = jobs_by_pane
        self.actions = actions
        self.pane_loader = pane_loader
        self._clock: Callable[[], float] = clock or time.monotonic
        self._last_click: tuple[str, float] | None = None
        self._displacement: tuple[str, str] | None = None
        self._jobs_collapsed = False
        # 系統監控（banner 右側 htop 風）：CPU%/IO%/Net 速率需前後快照差值，故保留上次快照；
        # _last_stats 存最後有效讀數，None 時沿用以避免快速重刷閃爍。
        self._mon_prev = None
        self._last_stats: dict = {}   # 最後有效讀數（bridge 偶發缺樣）
        self._stale: dict = {}        # 各項連續缺樣次數（超過容忍即降級為 '--'）
        # Last-rendered work-list content, so we skip rebuilding (and flickering)
        # the list on refreshes that didn't change it.
        self._last_work_items: tuple[str, ...] | None = None
        # WP-C6：JOBS 由背景 poller 查 thala monitor；UI 只讀最新結果，永不阻塞。
        self.jobs_poller = jobs_poller or ThalaJobsPoller.from_env()
        self._last_jobs_view: JobsView | None = None

    @classmethod
    def from_snapshot(
        cls,
        *,
        panes: tuple[PaneRecord, ...],
        cockpit_pane_id: str,
        cockpit_session_name: str,
        jobs_by_pane: dict[str, tuple[JobSummary, ...]],
        actions: LayoutActionService,
        pane_loader: Callable[..., tuple[PaneRecord, ...]] | None = None,
        clock: Callable[[], float] | None = None,
        jobs_poller: ThalaJobsPoller | None = None,
    ) -> "CockpitApp":
        return cls(
            state=CockpitState.from_panes(
                panes,
                cockpit_pane_id=cockpit_pane_id,
                cockpit_session_name=cockpit_session_name,
            ),
            jobs_by_pane=jobs_by_pane,
            actions=actions,
            pane_loader=pane_loader,
            clock=clock,
            jobs_poller=jobs_poller,
        )

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="brand-banner")  # 破蝦哥 🦞 banner（issue #116）；內容於 on_mount 填入
        yield WorkListView(id="work-list")
        yield JobsPanel(id="global-jobs")
        yield Footer()

    def on_mount(self) -> None:
        # 吉祥物（破蝦哥 🦞）品牌（issue #116）：標題前綴 + 置頂 banner C。皆 fail-soft，絕不擋 TUI 啟動。
        try:
            self.title = branding.cockpit_title()
        except Exception:
            pass
        # brand-banner（+ 系統監控）由 _refresh_widgets 統一填入並每 tick 刷新。
        self._refresh_widgets()
        # 兩段式節奏（htop 風）：慢 tick 重載 tmux pane 清單（fork 較重、panes 不常變）；
        # 快 tick 只讀 /proc 就地刷新系統監控（極輕、不閃）。textual stub 無 set_interval，僅容忍其缺席。
        try:
            self.set_interval(REFRESH_INTERVAL_SECONDS, self._on_refresh_tick)
            self.set_interval(SYSMON_INTERVAL_SECONDS, self._on_sysmon_tick)
            self.set_interval(JOBS_UI_CHECK_SECONDS, self._check_jobs_update)
        except AttributeError:
            pass
        # Ensure a focusable widget is focused so Pilot key presses reach the app
        try:
            work_list = self.query_one("#work-list", ListView)
            work_list.focus()
        except Exception:
            # fallback stubs may not support focus; ignore
            pass
        # 背景輪詢 thala（未設定 socket 時不起執行緒）；UI 由 _check_jobs_update 取結果。
        try:
            self.jobs_poller.start()
        except Exception:
            pass

    def on_unmount(self) -> None:
        # 只要求停止、短暫等待；背景執行緒若卡在一次查詢，會在該次逾時後自行結束。
        try:
            self.jobs_poller.stop()
        except Exception:
            pass

    def _check_jobs_update(self) -> None:
        """UI 執行緒定期檢查 poller 是否有新結果；有才重畫 JOBS。"""
        if self.jobs_poller.latest() is self._last_jobs_view:
            return
        try:
            self._refresh_jobs_panel()
        except Exception:
            pass

    _MON_COL = 15   # banner 各列補到的固定可見寬
    _MON_GAP = 2    # banner 與監控列間距

    def _brand_banner_renderable(self):
        """破蝦哥 banner C + 右側 htop 風系統監控（CPU/Mem/Swp/I/O 橫條 + Net 速率）。

        橫條寬隨終端寬度自適應；監控 fail-soft：讀 /proc 失敗則只顯示 banner。
        """
        banner_lines = branding.banner("c").rstrip("\n").split("\n")
        stat_lines: list[str] = []
        try:
            cur = sysmon.read_snapshot()
            stats = sysmon.compute_stats(self._mon_prev, cur)
            self._mon_prev = cur
            # None 短暫沿用上次有效值以 bridge 偶發缺樣；但持久缺樣即降級為 '--'（不顯示假遙測）。
            stats = sysmon.merge_stale(stats, self._last_stats, self._stale)
            stat_lines = sysmon.format_stat_lines(stats, bar_width=self._monitor_bar_width())
        except Exception:
            stat_lines = []
        # 保留完整 cost 文字，讓 Textual 依內容寬自然換行；寬版仍靠右。
        full_width_cost: str | None = None
        try:
            line = cost_bar.cost_line()
            if line:
                pad = max(0, self._banner_raw_width() - len(branding.strip_ansi(line)))
                full_width_cost = " " * pad + line
        except Exception:
            pass
        composed = self._compose_banner_stats(banner_lines, stat_lines)
        # 完整 cost 接在 sysmon 下方，短列靠右，長列自然換行。
        if full_width_cost:
            composed += full_width_cost + "\n"
        try:
            from rich.text import Text

            return Text.from_ansi(composed)
        except Exception:
            return composed

    def _banner_raw_width(self) -> int:
        """banner 內容可見寬（扣除 border/padding；未 mount 時 app → 80）。"""
        width = 0
        try:  # 優先用 brand-banner widget 自身寬度（= pane 內容寬）
            width = int(self.query_one("#brand-banner").content_size.width)
        except Exception:
            pass
        if width <= 0:
            try:
                width = int(self.size.width)
            except Exception:
                width = 0
        if width <= 0:
            width = 80
        return width

    def _monitor_bar_width(self) -> int:
        """依 banner pane 寬度算橫條可用寬，讓 bar 撐到 pane 右緣（htop 風）。取不到寬度退回 80。"""
        # 每監控列固定開銷：label(3)+space+"["+"]"+space+percent(4) = 11（百分比在 ] 右側）；
        # 再扣 banner 欄+間距。長條內仍疊 used/total（Mem/Swp）。
        return max(4, min(200, self._banner_raw_width() - self._MON_COL - self._MON_GAP - 11))

    def _compose_banner_stats(self, banner_lines, stat_lines):
        """把 banner 各列補到固定可見寬後，於右側接上監控列（依可見寬對齊）。

        stat 行數可多於破蝦哥 art 行數（如 sysmon 之後再接 cost footer）；多出來的
        stat 行仍要輸出，左側 mascot 欄留空白對齊。"""
        out = []
        for i in range(max(len(banner_lines), len(stat_lines))):
            if i < len(banner_lines):
                bline = banner_lines[i]
                visible = branding.strip_ansi(bline)
                row = bline + " " * max(0, self._MON_COL - len(visible))
            else:
                row = " " * self._MON_COL
            if i < len(stat_lines):
                row += " " * self._MON_GAP + stat_lines[i]
            out.append(row)
        return "\n".join(out) + "\n"

    def on_list_view_highlighted(self, event: object) -> None:
        try:
            list_view = self.query_one("#work-list", ListView)
            highlighted_index = getattr(list_view, "index", None)
        except Exception:
            return
        if not isinstance(highlighted_index, int):
            return
        candidate_index = highlighted_index - (1 if self.state.active_pane is not None else 0)
        if candidate_index < 0:
            if self.state.active_pane is not None and self.state.candidate_section:
                try:
                    list_view.index = self._selected_list_index()
                except Exception:
                    pass
            return
        if self.state.selected_pane is not None and candidate_index == self.state.selected_index:
            return
        self.state = self.state.set_selection(candidate_index)
        self._refresh_widgets()

    def _on_refresh_tick(self) -> None:
        self._reconcile_state()
        try:
            self._refresh_jobs_panel()
        except Exception:  # 計時器回呼拋例外會讓 Textual 結束 app（連帶收掉整個 operator shell）
            pass

    def _on_sysmon_tick(self) -> None:
        """高頻（htop 步調）系統監控刷新：只讀 /proc 就地更新 banner，不碰 tmux、不重建清單，
        故極輕；就地 update + 固定寬橫條 → 只重繪變動 cell，不閃。"""
        self._refresh_banner()

    def _refresh_banner(self) -> None:
        """就地更新破蝦哥 banner + htop 風系統監控。供 widget 全刷與高頻 sysmon tick 共用。
        fail-soft：任何 /proc 讀取或呈現錯誤都不擋刷新。"""
        try:
            banner = self.query_one("#brand-banner", Static)
            self._set_border(banner, "🦞 破蝦哥 · Cockpit", format_session_summary(self.state))
            banner.update(self._brand_banner_renderable())
        except Exception:
            pass

    def on_resize(self, event: object) -> None:
        """終端／pane resize 時立即重排 banner——cost 單行右對齊的前導補白需依當下寬度重算，
        不能等下一個 sysmon tick 才更新。fail-soft，不擋 resize。"""
        try:
            self._refresh_banner()
        except Exception:
            pass

    def action_move_up(self) -> None:
        if self._background_actions_blocked():
            return
        self.state = self.state.move_selection(-1)
        self._refresh_widgets()

    def action_move_down(self) -> None:
        if self._background_actions_blocked():
            return
        self.state = self.state.move_selection(1)
        self._refresh_widgets()

    def _background_actions_blocked(self) -> bool:
        """說明、Thala 瀏覽器或全文檢視開著：不得操作底下的主畫面。"""
        try:
            return isinstance(self.screen, ModalScreen)
        except Exception:
            return False

    def _selected_list_index(self) -> int:
        selected_offset = 1 if self.state.active_pane is not None else 0
        selected = self.state.selected_pane
        if selected is not None:
            for index, pane in enumerate(self.state.candidate_section):
                if pane.pane_id == selected.pane_id:
                    return selected_offset + index
        return selected_offset

    def action_swap_selected(self) -> None:
        self._last_click = None
        if self._background_actions_blocked():
            return
        active_pane = self.state.active_pane
        selected_pane = self.state.selected_pane
        if active_pane is None or selected_pane is None:
            return
        self._activate(selected_pane.pane_id, active_pane.pane_id)

    def action_focus_cockpit(self) -> None:
        if self._background_actions_blocked():
            return
        self.actions.return_to_cockpit(self.state.cockpit_pane_id)

    def _on_modal_closed(self) -> None:
        """說明或 Thala 瀏覽器關閉後：重讀 pane 並重畫主畫面，不停在開啟前的內容。"""
        self._reconcile_state()

    def action_show_help(self) -> None:
        if self._background_actions_blocked():
            return
        self._last_click = None
        self.push_screen(HelpModal(self.BINDINGS))

    def action_thala_browser(self) -> None:
        """`m`：開啟全畫面 Thala 瀏覽器（展開才在背景查詢，不阻塞 UI）。"""
        if self._background_actions_blocked():
            return
        self._last_click = None
        self.push_screen(ThalaBrowser(self.jobs_poller.client, self._jobs_cursor_claim()))

    def _jobs_cursor_claim(self) -> str | None:
        """JOBS 游標所在的 claim（停在它的子列也算）；沒有選到 claim 回 None。"""
        try:
            key = self._main_widget("#global-jobs", JobsPanel).cursor_node.data
        except Exception:  # 還沒選過、JOBS 收合，或沒有 textual
            return None
        claim = str(key).partition("/")[0]  # 子列的 key 是「claim/…」；claim ID 不含 /
        view = self._last_jobs_view
        return claim if view is not None and any(item.claim == claim for item in view.claims) else None

    def action_manager_tick(self) -> None:
        """`t`：舊 manager tick 已停用（WP-C8）——只提示，不送請求、不起執行緒。"""
        if self._background_actions_blocked():
            return
        self._notify_soft(MANAGER_TICK_DISABLED_NOTICE, severity="warning")

    def action_quit_app(self) -> None:
        if self._background_actions_blocked():
            return
        try:
            self.exit()
        except AttributeError:
            pass

    def _reconcile_state(self) -> None:
        if self.pane_loader is None:
            return
        panes = self.pane_loader(cockpit_pane_id=self.state.cockpit_pane_id)
        self.state = self.state.refresh(panes)
        try:
            self._refresh_widgets()
        except Exception:
            pass

    def on_list_view_selected(self, event: object) -> None:
        list_view = getattr(event, "list_view", None)
        if getattr(list_view, "id", None) != "work-list":
            return
        pane_id = getattr(getattr(event, "item", None), "pane_id", None)
        active = self.state.active_pane
        if not pane_id or (active is not None and pane_id == active.pane_id):
            self._last_click = None
            return
        now = self._clock()
        last = self._last_click
        if last is not None and last[0] == pane_id and now - last[1] < DOUBLE_CLICK_SECONDS:
            selected = self.state.selected_pane
            if selected is not None and selected.pane_id == pane_id:
                self.action_swap_selected()
                return
        self._last_click = (pane_id, now)

    def _text(self, segments: list[tuple[str, str]]):
        """把 (文字, rich 樣式) 片段組成 rich Text；rich 缺席（textual stub 環境）則退回純字串。

        以 append 逐段上色而非 console markup，避免 pane 標題含 ``[node]`` / ``[▪]`` 之類方括號
        被當成 markup tag 誤解析（fail-soft：任何錯誤都退回純文字，絕不擋刷新）。
        """
        plain = "".join(text for text, _ in segments)
        try:
            from rich.text import Text

            out = Text()
            for text, style in segments:
                out.append(text, style=style or "")
            return out
        except Exception:
            return plain

    def _pane_status(self, pane: PaneRecord) -> tuple[str, str, str]:
        """(glyph, 顏色, 狀態字) — 取該 pane 首個 job 狀態；無 job 回空字（不顯示尾綴）。"""
        jobs = self.jobs_by_pane.get(pane.pane_id, ())
        if not jobs:
            return ("", "#94A3B8", "")
        status = jobs[0].status or ""
        glyph, color = status_style(status)
        return (glyph, color, status)

    def _work_row_segments(self, active: PaneRecord | None) -> list[list[tuple[str, str]]]:
        """工作清單每列的上色片段（順序＝顯示順序）；純字串 key 與彩色 renderable 皆由此衍生，
        確保去閃爍比對（key）與實際上色（Text）永遠一致。"""
        rows: list[list[tuple[str, str]]] = []
        if active is not None:
            # 首列：綠色 ●（與候選列的 › 同佔兩格），文字起始欄與其他列對齊。
            rows.append(
                [
                    ("● ", "bold #22C55E"),
                    (pane_display_label(active), "bold #22C55E"),
                ]
            )
        selected = self.state.selected_pane
        for pane in self.state.candidate_section:
            is_selected = bool(selected and pane.pane_id == selected.pane_id)
            marker = "›" if is_selected else " "
            glyph, color, name = self._pane_status(pane)
            segs: list[tuple[str, str]] = [
                (f"{marker} ", "bold #22C55E" if is_selected else "#475569"),
                (pane_display_label(pane), "bold #F8FAFC" if is_selected else "#CBD5E1"),
            ]
            if name:
                segs.append((f"  {glyph} {name}", color))
            rows.append(segs)
        return rows

    def _work_list_items(self, active: PaneRecord | None) -> tuple[str, ...]:
        # 純文字投影：作為去閃爍比對 key，同時是 rich 缺席時的 fallback 呈現。
        return tuple(
            "".join(text for text, _ in segs) for segs in self._work_row_segments(active)
        )

    def _work_list_renderables(self, active: PaneRecord | None) -> list:
        return [self._text(segs) for segs in self._work_row_segments(active)]

    def _work_row_pane_ids(self, active: PaneRecord | None) -> tuple[str, ...]:
        """與 _work_list_renderables 同順序的 pane_id 投影（active pane 為首列）。"""
        ids: list[str] = []
        if active is not None:
            ids.append(active.pane_id)
        ids.extend(pane.pane_id for pane in self.state.candidate_section)
        return tuple(ids)

    def _main_widget(self, selector: str, expect_type: type):
        """主畫面的 widget。``App.query_one`` 只查最上層 screen：`m`／`?` 等 modal 開著時
        要改查底層 screen，否則會 NoMatches。"""
        try:
            return self.query_one(selector, expect_type)
        except Exception:
            return self.screen_stack[0].query_one(selector, expect_type)

    def _refresh_widgets(self) -> None:
        # ACTIVE pane 不再另設狀態條——它就是 WORK 清單首列（綠色 ●）；
        # 「無 active」的降級訊號改由 WORK 面板副標的琥珀 ⚠ 呈現，不再重複一條 bar。
        active = self.state.active_pane

        # Only rebuild the work list when its content (labels + selection marker
        # + per-pane status) actually changed, so an idle periodic refresh doesn't
        # visibly flicker the list. The plain-string key mirrors the coloured Text
        # row-for-row.
        items = self._work_list_items(active)
        if items != self._last_work_items:
            work_list = self._main_widget("#work-list", ListView)
            work_list.clear()
            for renderable, pane_id in zip(
                self._work_list_renderables(active), self._work_row_pane_ids(active)
            ):
                work_list.append(
                    WorkItem(
                        Static(renderable),
                        pane_id=pane_id,
                        id=f"row-{pane_id.lstrip('%')}",
                    )
                )
            try:
                work_list.index = self._selected_list_index()
            except Exception:
                pass
            self._set_border(work_list, "WORK · panes", format_work_pane_subtitle(self.state))
            self._last_work_items = items  # 重建成功才記；中途失敗時下一次刷新會重來，不會停在舊清單

        self._refresh_jobs_panel()

        # 破蝦哥 banner + 系統監控：抽成 _refresh_banner，供 widget 全刷與高頻 sysmon tick 共用。
        self._refresh_banner()

    def _refresh_jobs_panel(self) -> None:
        # JOBS 面板是可捲動的 Tree（jobs_panel.JobsPanel）；資料來自背景 poller 的
        # 最新 JobsView（WP-C6），這裡只讀不查，thala 不可用時顯示 degraded。
        jobs_widget = self._main_widget("#global-jobs", JobsPanel)
        view = self.jobs_poller.latest()
        self._last_jobs_view = view
        title, subtitle = jobs_border(view)
        if self._jobs_collapsed:
            self._set_border(jobs_widget, title.replace("JOBS", "JOBS ▸", 1), subtitle)
            try:
                jobs_widget.styles.max_height = 3
            except Exception:
                pass
            jobs_widget.clear()
            return
        try:
            jobs_widget.styles.max_height = 12
        except Exception:
            pass
        self._set_border(jobs_widget, title, subtitle)
        if view.available and view.claims:
            # 推導時間在重畫當下重算；view 到下一輪輪詢前是同一份。
            jobs_widget.set_nodes(lambda width: build_claim_nodes(view.with_ages_at(time.time()), width))
            return
        message, color = jobs_message(view)
        jobs_widget.set_message(message, color)

    def action_toggle_jobs(self) -> None:
        if self._background_actions_blocked():
            return
        self._jobs_collapsed = not self._jobs_collapsed
        self._refresh_jobs_panel()

    def _activate(self, target_pane_id: str, slot_pane_id: str) -> None:
        proceed = True
        record = self._displacement
        if record is not None:
            occupant_id, displaced_id = record
            alive = {pane.pane_id for pane in self.state.panes}
            if occupant_id in alive and displaced_id in alive:
                try:
                    self.actions.swap_selected_with_active(
                        selected_pane_id=displaced_id,
                        active_pane_id=occupant_id,
                    )
                    self._displacement = None
                    if target_pane_id == displaced_id:
                        proceed = False
                    else:
                        slot_pane_id = displaced_id
                except Exception as exc:  # noqa: BLE001
                    self._displacement = None
                    self._notify_soft(f"restore swap failed: {exc}")
                    proceed = False
            else:
                self._displacement = None
        if proceed:
            try:
                self.actions.swap_selected_with_active(
                    selected_pane_id=target_pane_id,
                    active_pane_id=slot_pane_id,
                )
                self._displacement = (target_pane_id, slot_pane_id)
                self.actions.focus_pane(target_pane_id)
            except Exception as exc:  # noqa: BLE001
                self._notify_soft(f"swap failed: {exc}")
        self._reconcile_state()

    def _notify_soft(self, message: str, severity: str = "error") -> None:
        notifier = getattr(self, "notify", None)
        if callable(notifier):
            try:
                notifier(message, severity=severity)
            except TypeError:
                notifier(message)

    @staticmethod
    def _set_border(widget: object, title: str, subtitle: str | None) -> None:
        """設面板邊框標題／副標；``subtitle=None``（或空字串）明確清空副標——避免殘留上一狀態
        的舊摘要（如 DETAIL 由選取態切回無候選態時副標仍顯示前一個 pane；Copilot review PR #168）。
        stub 或未掛載時 fail-soft。"""
        try:
            widget.border_title = title
            widget.border_subtitle = subtitle or ""
        except Exception:
            pass
