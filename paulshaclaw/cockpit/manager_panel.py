"""`m` 鍵的狀態卡：M6 起顯示 thala monitor 摘要（文字由 paulshaclaw.thala.view 產生）。"""
from __future__ import annotations

try:
    from textual.app import ComposeResult
    from textual.binding import Binding
    from textual.screen import ModalScreen
    from textual.widgets import Static
except Exception:  # pragma: no cover - fallback when textual not installed
    from typing import Any, Generic, Iterable, TypeVar

    T = TypeVar("T")
    ComposeResult = Iterable[Any]

    class Binding:  # pragma: no cover - noop
        def __init__(self, key: str, handler: str, description: str) -> None:
            self.key = key
            self.handler = handler
            self.description = description

    class ModalScreen(Generic[T]):  # pragma: no cover - noop
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def dismiss(self) -> None:
            pass

    class Static:  # pragma: no cover - noop
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass


class ManagerModal(ModalScreen[None]):
    BINDINGS = [Binding("escape", "dismiss_manager", "Close")]

    def __init__(self, text: str) -> None:
        super().__init__()
        self.status_text = text

    def update_text(self, text: str) -> None:
        self.status_text = text
        try:
            self.query_one("#manager-modal", Static).update(self.status_text)
        except Exception:
            pass

    def compose(self) -> ComposeResult:
        # thala 的文字與標記含方括號（例如「[view 落後]」）：原樣顯示，不當 rich markup 解析。
        card = Static(self.status_text, id="manager-modal", markup=False)
        try:
            card.border_title = "🦞 Cockpit · Thala"
            card.border_subtitle = "esc 關閉"
        except Exception:
            pass
        yield card

    def action_dismiss_manager(self) -> None:
        self.dismiss()
