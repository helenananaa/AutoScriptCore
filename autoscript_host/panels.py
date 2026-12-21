"""The same public task, status and settings API as the browser."""

import asyncio
from datetime import datetime

from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.widgets import Footer, Label, RichLog

from .forms import ConfigModal, Document


def _scalar(value):
    if value is None:
        return "—"
    if type(value) is bool:
        return "是" if value else "否"
    return str(value)


def resources(items):
    for item in items:
        value = _scalar(item["value"])
        status = {"stale": "过期", "unavailable": "暂无数据"}.get(item["status"], "")
        detail = " · ".join(filter(None, (status, item["hint"])))
        unit = item["unit"] if item["value"] is not None else ""
        yield f"{item['label']}    {value}{unit}" + (f"    {detail}" if detail else "")


def page_lines(page):
    if page["hint"]:
        yield page["hint"]
    for c in page["components"]:
        yield "── " + c["title"] + " ──"
        if c["kind"] == "facts":
            yield from resources(c["items"])
        elif c["kind"] == "table":
            yield "  │  ".join(col["label"] for col in c["columns"])
            for row in c["rows"]:
                yield "  │  ".join(_scalar(row[col["id"]]) for col in c["columns"])
            if not c["rows"]:
                yield "暂无记录"
        elif c["kind"] == "grid":
            for cell in c["cells"]:
                yield f"{cell['label']}    {cell['detail']}"
            if not c["cells"]:
                yield "暂无数据"
        elif c["kind"] == "timeline":
            for event in c["events"]:
                when = datetime.fromtimestamp(event["at"]).strftime("%Y-%m-%d %H:%M:%S")
                yield f"{when}    {event['text']}"
            if not c["events"]:
                yield "暂无运行记录"


class Workbench(App):
    CSS = """
    Screen {padding: 1 2 0 2;}
    #heading {color: $accent; height: 2; text-style: bold;}
    #content {height: 1fr; border: round $accent;}
    InfoScreen {align: center middle; background: $background 60%;}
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
        Binding("p", "next_page", "插件页面"),
        Binding("e", "edit", "任务配置"),
        Binding("r", "refresh_view", "刷新"),
        Binding("q", "quit", "返回"),
    ]

    def __init__(self, client, row, editable=False, *, sdk_v2=False):
        super().__init__()
        self.client, self.row, self.editable = client, row, editable
        self.path = "instance/" + row["id"] + "/"
        self.page = "overview"
        self.previous = None
        self.loading = False
        self.sdk_v2 = sdk_v2
        self.pages = []
        self.preview = False

    def compose(self):
        yield Label(id="heading")
        yield RichLog(id="content", wrap=True, auto_scroll=False)
        yield Footer()

    async def on_mount(self):
        self.set_interval(2, self.action_refresh_view)
        await self.action_refresh_view()

    def check_action(self, action, parameters):
        return bool(self.pages) if action == "next_page" else True

    async def action_next_page(self):
        ids = ["page/" + page["id"] for page in self.pages]
        if ids:
            index = ids.index(self.page) + 1 if self.page in ids else 0
            await self.action_show(ids[index % len(ids)])

    async def action_show(self, page):
        self.page = page
        await self.action_refresh_view()

    async def action_refresh_view(self):
        if self.loading or len(self.screen_stack) > 1:
            return
        self.loading = True
        try:
            packet = {}
            if self.sdk_v2:
                packet = await asyncio.to_thread(self.client.request, self.path + "workspace")
                self.pages = packet["pages"]
                self.preview = packet["preview"]
                self.refresh_bindings()
            state = await asyncio.to_thread(self.client.request, self.path + "state")
            page = next((p for p in self.pages if "page/" + p["id"] == self.page), None)
            if self.page.startswith("page/") and not page:
                self.page = "overview"
            current = (self.page, page or (state, packet))
            if self.previous == current:
                return
            self.previous = current
            title = (
                page["title"]
                if page
                else {"overview": "运行总览", "logs": "运行日志", "history": "运行记录"}[self.page]
            )
            self.query_one("#heading", Label).update(Text(f"{self.row['name']}    /    {title}"))
            log = self.query_one(RichLog)
            log.clear()
            if page:
                lines = list(page_lines(page))
            elif self.page == "logs":
                lines = [
                    f"{r.get('at', '')}  {r['level']}  {r['text']}" for r in reversed(state.get("logs", []))
                ]
            elif self.page == "history":
                lines = state.get("history", [])
            else:
                lines = [state.get("note", "")]
                if self.pages:
                    lines.append("P 切换页面    " + "  /  ".join(p["title"] for p in self.pages))
                if packet.get("resources"):
                    lines.extend(resources(packet["resources"]))
                else:
                    lines.append("    ".join(f"{k}  {v}" for k, v in state.get("metrics", [])))
                for action in packet.get("actions", []):
                    if action["reason"]:
                        label = "加入队列" if action["id"] == "resume" else "暂停托管"
                        lines.append(label + " · " + action["reason"])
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

        async def submit(operation, changes):
            command = {
                "id": self.row["id"],
                "revision": doc.revision,
                "changes": changes,
                "confirmed": True,
            }
            result = await asyncio.to_thread(self.client.request, operation, command)
            if operation == "preview":
                return result["title"], "\n".join(page_lines(result))
            self.notify(result["message"], markup=False)

        self.push_screen(
            ConfigModal(doc, submit=submit, preview=self.preview), lambda _: self.action_refresh_view()
        )
