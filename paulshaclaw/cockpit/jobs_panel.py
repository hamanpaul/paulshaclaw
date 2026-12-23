"""JOBS 面板：Tree 為底的節點模型與 widget。

M6 起 JOBS 以 claim 為中心、資料來自 thala monitor（見 ``thala_jobs.py``）；
本模組只放與資料來源無關的部分：狀態配色、顯示寬度工具、節點描述
``JobsNodeSpec`` 與保留展開／游標／捲動狀態的 Tree widget。
不 import .app（避免循環）。
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Callable

try:
    from textual.widgets import Tree

    _HAS_TEXTUAL = True
except Exception:  # pragma: no cover - fallback when textual not installed
    _HAS_TEXTUAL = False


# 語意狀態樣式（#308 owner 裁決）：glyph 統一「•」，狀態靠顏色五桶區分——
# wait-for-start 白、working 綠、broke 紅、wait-confirm 橘、finished 灰。
# 純函式，供工作清單／DETAIL／JOBS 上色與單測共用；未知狀態退回中性藍灰
# （不猜語意，寧可視覺上退到「非五桶」）。
_WAIT_START = ""  # 白＝終端預設前景（與 banner 一致，#317：指定 #E2E8F0 會有色差）
_WORKING = "#22C55E"
_BROKE = "#EF4444"
_WAIT_CONFIRM = "#F97316"
_FINISHED = "#94A3B8"  # 與白色 name 並排仍可辨；#64748B 太暗（#311）

_STATUS_STYLE: dict[str, tuple[str, str]] = {
    # wait for start（白）：還沒輪到它動（含依賴未滿足的 blocked/held）
    "ready": ("•", _WAIT_START),
    "queued": ("•", _WAIT_START),
    "pending": ("•", _WAIT_START),
    "blocked": ("•", _WAIT_START),
    "held": ("•", _WAIT_START),
    "dispatched": ("•", _WAIT_START),
    # working（綠）
    "running": ("•", _WORKING),
    "active": ("•", _WORKING),
    "reviewing": ("•", _WORKING),
    # broke（紅）
    "failed": ("•", _BROKE),
    "error": ("•", _BROKE),
    "dead": ("•", _BROKE),
    "degraded": ("•", _BROKE),
    # wait confirm（橘）
    "needs_human": ("•", _WAIT_CONFIRM),
    "attention": ("•", _WAIT_CONFIRM),
    # finished（灰）
    "passed": ("•", _FINISHED),
    "verified": ("•", _FINISHED),
    "success": ("•", _FINISHED),
    "ok": ("•", _FINISHED),
    "done": ("•", _FINISHED),
    "completed": ("•", _FINISHED),
    "exited": ("•", _FINISHED),
    "workflow-tracked": ("•", _FINISHED),
    "superseded": ("•", _FINISHED),
}
_STATUS_DEFAULT: tuple[str, str] = ("•", "#64748B")  # 未知狀態退更暗，讓 #94A3B8 給 finished（#311）


def status_style(status: str) -> tuple[str, str]:
    """狀態字串 → (glyph, rich 顏色)。大小寫不敏感；未知狀態退回中性點。"""
    return _STATUS_STYLE.get((status or "").strip().lower(), _STATUS_DEFAULT)


def _display_width(text: str) -> int:
    """終端顯示寬度：CJK 全形字佔兩欄，用 len() 排版會整欄歪掉。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad_display(text: str, width: int) -> str:
    """依顯示寬度補到定寬（`f"{s:<18}"` 會把全形字當一欄，中文欄位對不齊）。"""
    return text + " " * max(0, width - _display_width(text))


def _ellipsize_middle(text: str, width: int) -> str:
    """過長的 slice 名從中間省略：頭（work 名）與尾（phase）都是辨識關鍵，不能只砍一端。"""
    if _display_width(text) <= width or width < 3:
        return text
    head: list[str] = []
    tail: list[str] = []
    used = 1  # 省略號本身
    chars = list(text)
    while chars:
        ch = chars.pop(0) if len(head) <= len(tail) else chars.pop()
        cost = _display_width(ch)
        if used + cost > width:
            break
        used += cost
        (head if len(head) <= len(tail) else tail).append(ch)
    return "".join(head) + "…" + "".join(reversed(tail))


_TRAILER_ELLIPSIZE_MIN = 8  # 縮到比這還窄只剩無資訊量的碎片，寧可留白


def _fit_trailer(parts: tuple[str, ...], width: int) -> str:
    """次要欄依重要性由高到低排；塞不下時從尾端整項丟棄並標示有省略。

    硬切字元會把 `owner/repo-name` 砍成半個名字，比少顯示一項更難讀。但退讓到
    只剩最重要的一項仍塞不下時（窄面板＋37 字元 branch 是常態），整項丟棄會讓
    trailer 全空、連 wf-hash 都不剩（#299）——這時改用 _ellipsize_middle 縮進
    預算：頭尾都保，branch 的 issue 編號在頭段不會丟。
    """
    kept = [part for part in parts if part]
    dropped = False

    def budget() -> int:
        return width - 2 if dropped else width  # dropped 時預留 " …" 兩欄，結果永不超寬

    while kept and _display_width(" · ".join(kept)) > budget():
        if len(kept) == 1 and budget() >= _TRAILER_ELLIPSIZE_MIN:
            kept[0] = _ellipsize_middle(kept[0], budget())
            break
        kept.pop()
        dropped = True
    text = " · ".join(kept)
    if dropped and kept:
        text = f"{text} …"
    return text


_JOBS_WIDTH_FALLBACK = 88


@dataclass(frozen=True)
class JobsNodeSpec:
    """一個 Tree 節點該長什麼樣的純資料描述（不碰 widget，供單測與 widget 共用）。"""

    key: str
    segments: tuple[tuple[str, str], ...]
    children: tuple["JobsNodeSpec", ...] = ()
    expand: bool = False


def _project_specs(specs: tuple[JobsNodeSpec, ...]) -> tuple[tuple[str, str], ...]:
    """純文字投影（忽略顏色／expand）：去閃爍重建判斷用的 diff key。"""
    flat: list[tuple[str, str]] = []

    def walk(items: tuple[JobsNodeSpec, ...]) -> None:
        for spec in items:
            flat.append((spec.key, "".join(text for text, _ in spec.segments)))
            walk(spec.children)

    walk(specs)
    return tuple(flat)


if _HAS_TEXTUAL:

    def _label(segments: tuple[tuple[str, str], ...]):
        # Tree.process_label 吃 rich Text；textual 本身硬依賴 rich，這裡不必像
        # app.py 的 _text 那樣 fail-soft（此分支已確定在有 textual 的環境）。
        from rich.text import Text

        text = Text()
        for value, style in segments:
            text.append(value, style=style or "")
        return text

    class JobsPanel(Tree):
        """JOBS 面板：全部鍵盤／滑鼠互動走 Tree 原生（enter/space toggle、方向鍵、
        滾輪、點擊箭頭），這裡只管資料 → 節點的重建，以及重建之間要保留的東西：
        使用者手動展開/收合、cursor 所在 node、scroll 位置。
        """

        def __init__(
            self,
            *,
            name: str | None = None,
            id: str | None = None,
            classes: str | None = None,
            disabled: bool = False,
        ) -> None:
            super().__init__("jobs", name=name, id=id, classes=classes, disabled=disabled)
            self.show_root = False
            self.guide_depth = 2
            # key -> 使用者上次手動設的展開狀態（重建後照舊）。
            self._user_expanded: dict[str, bool] = {}
            self._last_projection: tuple[tuple[str, str], ...] | None = None
            self._builder: Callable[[int], tuple[JobsNodeSpec, ...]] | None = None

        # node.expand()/collapse()（space、enter 觸發 auto_expand、滑鼠點箭頭）
        # 一定會 post 這兩個 message；重建時我們改用 add(expand=...) 直接設
        # _expanded，不會走這條路徑，所以這裡收到的必然是使用者手動動作。
        def on_tree_node_expanded(self, event: "Tree.NodeExpanded") -> None:
            key = event.node.data
            if key is not None:
                self._user_expanded[key] = True

        def on_tree_node_collapsed(self, event: "Tree.NodeCollapsed") -> None:
            key = event.node.data
            if key is not None:
                self._user_expanded[key] = False

        def _panel_width(self) -> int:
            """widget 目前可寫入的顯示寬度；量不到（尚未 layout）時退回保守值。"""
            try:
                width = int(self.size.width) - 2
            except (TypeError, ValueError, AttributeError):
                return _JOBS_WIDTH_FALLBACK
            # 量得到就照實際寬度排（窄面板不再假裝成 88 欄而溢出）；尚未 layout 才退回。
            return width if width > 0 else _JOBS_WIDTH_FALLBACK

        def on_resize(self, event: object) -> None:
            # resize 立即以新寬度重排（#308）；寬度沒實質改變時投影 diff 會判
            # 「沒變」而跳過重建，這裡不必自己防抖。
            if self._builder is not None:
                self.set_nodes(self._builder)

        def set_nodes(self, builder: Callable[[int], tuple[JobsNodeSpec, ...]]) -> None:
            """以「寬度 → 節點描述」重建樹；內容沒變時不重建（去閃爍）。"""
            self._builder = builder
            specs = builder(self._panel_width())
            projection = _project_specs(specs)
            if projection == self._last_projection:
                return

            cursor_key = self.cursor_node.data if self.cursor_node is not None else None
            scroll_offset = self.scroll_offset
            restored: list[object] = [None]
            store = self._user_expanded

            def build(parent, spec: JobsNodeSpec) -> None:
                label = _label(spec.segments)
                if spec.children:
                    expand = store.get(spec.key, spec.expand)
                    node = parent.add(label, data=spec.key, expand=expand)
                    for child in spec.children:
                        build(node, child)
                else:
                    node = parent.add_leaf(label, data=spec.key)
                if spec.key == cursor_key:
                    restored[0] = node

            super().clear()
            self._last_projection = projection
            for spec in specs:
                build(self.root, spec)

            # node._line 要等 Tree 真的跑過一次 _build()（render 或存取 _tree_lines
            # 才會觸發）才有正確值；剛 add() 完就呼叫 select_node 會撿到 stale -1，
            # 被 cursor_line 的 validator clamp 成 0，選到錯的列。延到下一次 refresh
            # 之後再選，這時 _tree_lines 已經重建過。
            self.call_after_refresh(self._restore_selection, restored[0], scroll_offset)

        def _restore_selection(self, node, offset) -> None:
            if node is not None:
                self.select_node(node)
            try:
                target_x = min(max(offset.x, 0), self.max_scroll_x)
                target_y = min(max(offset.y, 0), self.max_scroll_y)
            except Exception:
                return
            self.scroll_to(x=target_x, y=target_y, animate=False)

        def clear(self):
            # 外部（收合分支）直呼 clear() 時投影快取必須一併失效，否則展開後
            # 同一份 groups 會被 diff 判「沒變」而跳過重建，Tree 停留在空白。
            self._last_projection = None
            # 收合本身就會觸發 on_resize；builder 也要忘掉，否則節點立刻被畫回來。
            self._builder = None
            return super().clear()

        def set_message(self, text: str, style: str = "#64748B") -> None:
            """清空並顯示單一 leaf 訊息（degraded／未設定／0 claims 用）。"""
            projection = (("__message__", text),)
            if projection == self._last_projection:
                return
            self.clear()
            self._last_projection = projection
            self.root.add_leaf(_label(((text, style),)), data="__message__")

else:  # pragma: no cover - fallback when textual not installed

    class JobsPanel:  # type: ignore[no-redef]
        """textual 缺席時的退化 stub：純 noop，讓 import 不炸。"""

        def __init__(self, *args, **kwargs) -> None:
            self.border_title = ""
            self.border_subtitle = ""

        def set_nodes(self, builder) -> None:  # pragma: no cover - noop
            return None

        def set_message(self, text: str, style: str = "#64748B") -> None:  # pragma: no cover - noop
            return None

        def clear(self) -> None:  # pragma: no cover - noop
            return None
