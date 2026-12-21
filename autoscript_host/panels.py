"""The same public task, status and settings API as the browser."""

import asyncio

from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.widgets import Footer, Label, RichLog

from .forms import ConfigModal, Document


class Workbench(App):
    CSS = """
    Screen {padding: 1 2 0 2;}
    #heading {color: $accent; height: 2; text-style: bold;}
    #content {height: 1fr; border: round $accent;}
    Confirm {align: center middle; background: $background 60%;}
    #info-card {width: 66; max-width: 96%; height: auto; max-height: 90%; padding: 1 2; background: $panel; border: round $accent;}
    #info-title {height: 2; text-style: bold;}
    #info-content {height: auto; min-height: 3;}
    #confirm-bar {height: 3; align: right middle;}
    """
    BINDINGS = [
        Binding("1", "show('overview')", "总览"),
        Binding("2", "show('logs')", "日志"),
        Binding("3", "show('history')", "记录"),
        Binding("e", "edit", "任务配置"),
        Binding("r", "refresh_view", "刷新"),
        Binding("q", "quit", "返回"),
    ]

    def __init__(self, client, row, editable=False):
        super().__init__()
        self.client, self.row, self.editable = client, row, editable
        self.path = "instance/" + row["id"] + "/"
        self.page = "overview"
        self.previous = None
        self.loading = False

    def compose(self):
        yield Label(id="heading")
        yield RichLog(id="content", wrap=True, auto_scroll=False)
        yield Footer()

    async def on_mount(self):
        self.set_interval(2, self.action_refresh_view)
        await self.action_refresh_view()

    async def action_show(self, page):
        self.page = page
        await self.action_refresh_view()

    async def action_refresh_view(self):
        if self.loading or len(self.screen_stack) > 1:
            return
        self.loading = True
        try:
            state = await asyncio.to_thread(self.client.request, self.path + "state")
            if self.previous == (self.page, state):
                return
            self.previous = self.page, state
            title = {"overview": "运行总览", "logs": "运行日志", "history": "运行记录"}[self.page]
            self.query_one("#heading", Label).update(Text(f"{self.row['name']}    /    {title}"))
            log = self.query_one(RichLog)
            log.clear()
            if self.page == "logs":
                lines = [
                    f"{r.get('at', '')}  {r['level']}  {r['text']}" for r in reversed(state.get("logs", []))
                ]
            elif self.page == "history":
                lines = state.get("history", [])
            else:
                lines = [
                    state.get("note", ""),
                    "    ".join(f"{k}  {v}" for k, v in state.get("metrics", [])),
                ]
                lines.append("── 任务计划 ──")
                for task in state.get("tasks", []):
                    lines.append(f"{task['title']}   {task['state']}   {task.get('nextRun') or '—'}")
                if state.get("tiles"):
                    lines.append(state["tiles"]["title"])
                    lines += [f"#{n}   {name}   {status}" for n, name, status, _ in state["tiles"]["rows"]]
                for section in state.get("sections", []):
                    lines.extend([section["title"], *section["rows"]])
            for line in lines or ["暂无记录"]:
                log.write(Text(line))
        except ValueError as exc:
            self.previous = None
            self.query_one("#heading", Label).update(Text(str(exc)))
        finally:
            self.loading = False

    async def action_edit(self):
        if len(self.screen_stack) > 1:
            return
        try:
            schema = await asyncio.to_thread(self.client.request, self.path + "settings")
        except ValueError as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        if not schema["panels"]:
            self.notify(schema.get("note", "没有配置"), markup=False)
            return
        doc = Document(
            self.row["name"],
            schema["revision"],
            schema.get("note", ""),
            bool(self.editable and schema["writable"]),
            schema["panels"],
        )

        async def save(changes):
            if not changes or not doc.writable:
                return
            command = {
                "id": self.row["id"],
                "revision": doc.revision,
                "changes": changes,
                "confirmed": True,
            }
            try:
                result = await asyncio.to_thread(self.client.request, "settings", command)
                self.notify(result["message"], markup=False)
                await self.action_refresh_view()
            except ValueError as exc:
                self.notify(str(exc), severity="error", markup=False)

        self.push_screen(ConfigModal(doc), save)
