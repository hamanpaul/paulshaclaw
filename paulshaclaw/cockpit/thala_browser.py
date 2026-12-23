"""``m``：全畫面 Thala 瀏覽器。一棵樹，展開才查詢；沒有箭頭的列按 enter 看唯讀全文。

- 只經唯讀 consumer socket 查詢。每次查詢各自一條連線、期限 5 秒，在 daemon 執行緒執行，結果以
  message 交回 UI；不用 Textual 的 thread worker，否則離開 cockpit 要等查詢結束。
- 不自動更新：節點上標示取得時間，``r`` 重查游標所在的節點。
- 從 JOBS 選取的 claim 開啟時，該 claim 放在最上面並直接展開，其餘各節照常在下面。

節點內容（查什麼、怎麼列）在 ``thala_entries``；本模組只管畫面。
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from paulshaclaw.thala.monitor import MonitorSession, ThalaMonitorClient

from .jobs_panel import _display_width, _ellipsize_middle
from .thala_entries import SECTIONS, Entry, Loaded, claim_entry, clean_line, clean_text, error_text

try:
    from rich.text import Text
    from textual.app import ComposeResult
    from textual.binding import Binding
    from textual.css.query import NoMatches
    from textual.message import Message
    from textual.screen import ModalScreen
    from textual.widgets import TextArea, Tree

    _HAS_TEXTUAL = True
except Exception:  # pragma: no cover - fallback when textual not installed
    _HAS_TEXTUAL = False

#: 一次查詢（連線加上所有請求）的總期限。
QUERY_DEADLINE_SECONDS = 5.0
#: 同時進行的查詢數（所有瀏覽器合計，含剛關閉的）。重查一節會連帶重查底下所有展開的節點；
#: Thala 每個 socket 只收 32 條連線，而且每次 status 都要重讀全部快照。
MAX_QUERIES = 4
_SLOTS = threading.BoundedSemaphore(MAX_QUERIES)
#: claim 識別碼縮短的下限：68 欄的終端仍放得下最長的標記。
CLAIM_MIN_WIDTH = 20
#: 全文每次載入的字數；一次載入數 MB 會讓 UI 停住好幾秒。
TEXT_CHUNK = 256 * 1024
#: TextArea 每次重畫都要處理整個實體行，單行十幾萬字時每按一鍵要等近一秒，所以過長的行先折開。
TEXT_LINE_LIMIT = 4000

_NOTE_STYLE = "#94A3B8"
_ERROR_STYLE = "#FBBF24"


def _break_long_lines(text: str) -> str:
    return "\n".join(
        "\n".join(line[at : at + TEXT_LINE_LIMIT] for at in range(0, len(line) or 1, TEXT_LINE_LIMIT))
        for line in text.split("\n")
    )


if _HAS_TEXTUAL:

    def _label(label: str, note: str = "", style: str = "") -> Text:
        """一律用 ``Text``：字串會被當成 markup 解析，內容帶 ``[/x]`` 就會當掉。"""
        text = Text(clean_line(label), style=style)
        if note:
            text.append(f"  {clean_line(note)}", style=_NOTE_STYLE)
        return text

    class ThalaTree(Tree):
        """標籤依面板寬度截短的樹（完整內容在全文檢視）。"""

        def __init__(self) -> None:
            super().__init__("thala", id="thala-tree")
            self.show_root = False
            self.guide_depth = 2

        def get_label_width(self, node) -> int:
            return 0  # 標籤不會超出面板，不需要橫向捲動

        def render_label(self, node, base_style, style) -> Text:
            text = super().render_label(node, base_style, style)
            width = self.scrollable_content_region.width
            parent = node.parent
            while parent is not None and not parent.is_root:
                width -= self.guide_depth
                parent = parent.parent
            if node.data is not None and node.data.is_claim:
                name = clean_line(node.data.label)
                room = _display_width(name) + width - text.cell_len
                short = _ellipsize_middle(name, max(room, CLAIM_MIN_WIDTH))
                if short != name:
                    head, _, tail = short.partition("…")
                    at = text.plain.index(name)
                    text = Text.assemble(text[: at + len(head)], ("…", style), text[at + len(name) - len(tail) :])
            text.truncate(max(width, 1), overflow="ellipsis")
            return text

    class FullText(TextArea):
        """唯讀、可在文末追加的全文。"""

        def __init__(self, text: str) -> None:
            super().__init__(text, read_only=True, id="thala-text")
            self.match_cursor_bracket = False  # 會為了找成對括號掃過整份內容

        def append(self, text: str) -> None:
            """不用 ``insert``：它會把畫面捲回游標處，還留下復原紀錄（唯讀時 ctrl+z 仍有效，會拿掉內容）。"""
            end = self.document.end
            result = self.document.replace_range(end, end, text)
            self.wrapped_document.wrap_range(end, end, result.end_location)
            self._refresh_size()

    class TextViewer(ModalScreen[None]):
        """唯讀全文；很長的內容捲到接近結尾時再載入下一段。"""

        BINDINGS = [Binding("escape", "dismiss", "返回")]

        def __init__(self, title: str, text: str) -> None:
            super().__init__()
            self._text = clean_text(text)
            self._shown = 0
            self._area = FullText(self._next_chunk())
            self._area.border_title = Text(f"{clean_line(title)[:60]} · {len(self._text):,} 字")
            self._show_progress()

        def _next_chunk(self) -> str:
            chunk = self._text[self._shown : self._shown + TEXT_CHUNK]
            self._shown += len(chunk)
            return _break_long_lines(chunk)

        def compose(self) -> ComposeResult:
            yield self._area

        def on_mount(self) -> None:
            self.watch(self._area, "scroll_y", self._load_more_near_end, init=False)

        def _load_more_near_end(self) -> None:
            area = self._area
            if self._shown < len(self._text) and area.scroll_y >= area.max_scroll_y - area.size.height:
                area.append(self._next_chunk())
                self._show_progress()

        def _show_progress(self) -> None:
            rest = "" if self._shown >= len(self._text) else f"已載入 {self._shown:,} 字，往下捲繼續載入 · "
            self._area.border_subtitle = f"{rest}↑↓ PgUp PgDn · esc 返回"

    class ThalaBrowser(ModalScreen[None]):
        # ModalScreen 會擋掉 app 層的 j／t／c／q／?，主畫面不會在底下被操作。
        BINDINGS = [Binding("escape", "close", "返回"), Binding("r", "reload", "重查")]

        class NodeLoaded(Message):
            """背景查詢結束；``result`` 是查到的內容，或失敗說明（字串）。"""

            def __init__(self, node, result: Loaded | str) -> None:
                super().__init__()
                self.node = node
                self.result = result

        def __init__(self, client: ThalaMonitorClient, claim: str | None = None) -> None:
            super().__init__()
            self._client = client
            self._claim = claim
            self._loading: set[int] = set()  # 等結果的節點；節點被換掉或瀏覽器關閉時移除，不再查詢
            self._fetched: dict[int, str] = {}  # 已載入的節點 → 取得時間

        def compose(self) -> ComposeResult:
            tree = ThalaTree()
            tree.border_title = "Thala"
            tree.border_subtitle = "enter 展開/看全文 · r 重查 · esc 返回"
            yield tree

        def on_mount(self) -> None:
            tree = self.query_one(ThalaTree)
            selected = (claim_entry(self._claim, expand=True),) if self._claim else ()
            for entry in (*selected, *SECTIONS):
                self._add(tree.root, entry, {})
            tree.cursor_line = 0

        def on_unmount(self) -> None:
            self._loading.clear()

        def action_close(self) -> None:
            self.dismiss()
            # 收起後才更新主畫面：開著的期間漏掉的變化立即補上，不等下一次週期刷新。
            closed = getattr(self.app, "_on_modal_closed", None)
            if callable(closed):
                closed()

        # -- 查詢 -------------------------------------------------------------

        def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
            entry = event.node.data
            if entry is not None and entry.load is not None and event.node.id not in self._fetched:
                self._fetch(event.node)

        def action_reload(self) -> None:
            """重查游標所在的節點；欄位本身不能單獨查詢，往上找到查得到的那一層。"""
            node = self.query_one(ThalaTree).cursor_node
            while node is not None and (node.data is None or (node.data.load or node.data.more) is None):
                node = node.parent
            if node is not None:
                self._fetch(node)
                if node.allow_expand:
                    node.expand()

        def _fetch(self, node) -> None:
            if node.id in self._loading or node not in node.parent.children:
                return  # 已在查詢；或按鍵、展開的 message 處理前，節點已被重查換掉
            self._loading.add(node.id)
            entry = node.data
            if entry.more is not None:
                node.set_label(_label(entry.label, "載入中…"))
            elif node.children:
                node.set_label(_label(entry.label, "重查中…"))  # 新結果到之前保留舊內容
            else:
                node.add_leaf(_label("載入中…", style=_NOTE_STYLE))
            threading.Thread(
                target=self._query, args=(node, entry.load or entry.more), name="thala-browser", daemon=True
            ).start()

        def _query(self, node, load: Callable[[MonitorSession], Loaded]) -> None:
            """背景執行緒：只查詢並送出 message，不碰 widget。"""
            result: Loaded | str
            try:
                with _SLOTS:
                    if node.id not in self._loading:
                        return  # 排隊期間瀏覽器已關閉，或上層已重查
                    with self._client.session(deadline_seconds=QUERY_DEADLINE_SECONDS) as session:
                        result = load(session)
            except Exception as exc:  # noqa: BLE001 - 失敗只顯示在這個節點
                result = error_text(exc)
            try:
                self.post_message(self.NodeLoaded(node, result))
            except Exception:  # noqa: BLE001 - 查詢期間瀏覽器或 app 已關閉，沒有畫面可更新
                pass

        def on_thala_browser_node_loaded(self, event: NodeLoaded) -> None:
            node, result = event.node, event.result
            if node.id not in self._loading:
                return  # 查詢期間瀏覽器已關閉，或上層已重查、這個節點不在樹上了
            self._loading.remove(node.id)
            try:
                tree = self.query_one(ThalaTree)
            except NoMatches:  # 正在關閉：Textual 先拆掉樹，才通知瀏覽器
                return
            tree.last_line  # 讓 Tree 重算行號：前一個回覆可能剛加了列，行號還是舊的
            cursor_shown = 0 <= tree.cursor_line - tree.scroll_offset.y < tree.scrollable_content_region.height
            if node.data.more is not None:
                self._append(node, result)
            elif isinstance(result, str):
                self._fetched.pop(node.id, None)  # 收合再展開也會重試
                node.set_label(_label(node.data.label, node.data.note))
                self._fill(node, (Entry(key="", label=f"⚠ {result}（r 重查）", text=lambda: result),), _ERROR_STYLE)
            else:
                self._show_fetched(node, result.note)
                self._fill(node, result.entries)
            self._show_title(tree.cursor_node)
            if cursor_shown:  # 上方多出來的列不把游標推出畫面；使用者自己捲開時不拉回
                tree.call_after_refresh(lambda: tree.scroll_to_line(tree.cursor_line, animate=False))

        # -- 樹 ---------------------------------------------------------------

        def _show_fetched(self, node, note: str) -> None:
            fetched = self._fetched[node.id] = f"取得 {time.strftime('%H:%M:%S')}"
            node.set_label(_label(node.data.label, f"{note} · {fetched}" if note else fetched))

        def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
            self._show_title(event.node)

        def _show_title(self, node) -> None:
            """標題顯示游標所在內容的取得時間；窄面板上，列尾的取得時間會被截掉。"""
            while node is not None and node.id not in self._fetched:
                node = node.parent
            source = "" if node is None else f" · {self._fetched[node.id]} · {clean_line(node.data.label)}"
            self.query_one(ThalaTree).border_title = Text(f"Thala{source}")

        def _append(self, node, result: Loaded | str) -> None:
            """「載入更早」的結果接在同一層，取代 ``node`` 這一列；失敗時留著這一列供重試。"""
            if isinstance(result, str):
                node.set_label(_label(node.data.label, f"⚠ {result}（enter 重試）", _ERROR_STYLE))
                return
            tree, parent = self.query_one(ThalaTree), node.parent
            at_cursor = tree.cursor_node is node
            first = len(parent.children) - 1
            node.remove()
            for entry in result.entries:
                self._add(parent, entry, {})
            self._show_fetched(parent, result.note)
            if at_cursor:
                tree.last_line  # 讓 Tree 重算行號，同 _fill
                tree.select_node(parent.children[first] if first < len(parent.children) else parent)

        def _add(self, parent, entry: Entry, expanded: dict[tuple[str, ...], bool], style: str = "") -> None:
            label = _label(entry.label, entry.note, style)
            if entry.load is None and not entry.children:
                parent.add_leaf(label, data=entry)
                return
            node = parent.add(label, data=entry)
            for child in entry.children:
                self._add(node, child, expanded)
            if expanded.get(self._path(node), entry.expand):
                node.expand()  # 需要查詢的節點由 on_tree_node_expanded 接手載入

        def _fill(self, node, entries: tuple[Entry, ...], style: str = "") -> None:
            """換掉 ``node`` 的子節點；key 相同的節點保留展開狀態，游標也留在原處。"""
            tree = self.query_one(ThalaTree)
            old = {self._path(item): item for item in self._descendants(node)}
            expanded = {path: item.is_expanded for path, item in old.items()}
            cursor = next((path for path, item in old.items() if item is tree.cursor_node), None)
            if cursor is not None:
                tree.select_node(node)  # 新內容裡找不到原本那一列時，游標停在這個節點
            self._loading.difference_update(item.id for item in old.values())
            node.remove_children()
            for entry in entries:
                self._add(node, entry, expanded, style)
            if cursor is not None:
                tree.last_line  # 讓 Tree 重算行號；剛加入的節點還沒有行號，選不到
                for item in self._descendants(node):
                    if self._path(item) == cursor and item.line >= 0:
                        tree.select_node(item)

        def _descendants(self, node):
            for child in node.children:
                yield child
                yield from self._descendants(child)

        @staticmethod
        def _path(node) -> tuple[str, ...]:
            keys: list[str] = []
            while node is not None and node.data is not None:
                keys.append(node.data.key)
                node = node.parent
            return tuple(reversed(keys))

        def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
            node, entry = event.node, event.node.data
            if node.allow_expand or entry is None:
                return
            if entry.more is not None:
                self._fetch(node)
            elif entry.text is not None:
                self.app.push_screen(TextViewer(entry.label, entry.text()))

else:  # pragma: no cover - fallback when textual not installed
    from .help import ModalScreen

    class ThalaBrowser(ModalScreen):  # type: ignore[no-redef]
        """textual 缺席時的退化 stub，讓 import 不炸。"""

        def __init__(self, client: ThalaMonitorClient, claim: str | None = None) -> None:
            super().__init__()
