"""Read-only details and a confirmation that defaults to cancel."""

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static


class InfoScreen(ModalScreen[bool]):
    AUTO_FOCUS = "#info-content"
    BINDINGS = (Binding("escape", "cancel", "返回", priority=True),)

    def __init__(self, heading: str, body: str):
        super().__init__()
        self.heading = heading
        self.body = body

    def compose(self) -> ComposeResult:
        with Vertical(id="info-card"):
            yield Label(Text(self.heading), id="info-title")
            with VerticalScroll(id="info-content"):
                yield Static(Text(self.body))
            yield from self.bottom()

    def bottom(self):
        yield Label("↑ ↓ 滚动    Esc 返回", id="info-bottom")

    def action_cancel(self):
        self.dismiss(False)


class Confirm(InfoScreen):
    AUTO_FOCUS = "#cancel"
    BINDINGS = (Binding("y", "accept", "确认"), Binding("n", "cancel", "取消"))

    def bottom(self):
        with Horizontal(id="confirm-bar"):
            yield Button("取消 (N)", id="cancel")
            yield Button("确认 (Y)", id="accept", variant="primary")

    def action_accept(self):
        self.dismiss(True)

    def on_button_pressed(self, event: Button.Pressed):
        self.dismiss(event.button.id == "accept")
