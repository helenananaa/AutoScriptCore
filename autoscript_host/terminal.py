"""Terminal navigation over the very same loopback service used by the browser."""

import asyncio
import json
from datetime import datetime

from alas_headless.console.client import Client
from alas_headless.console.client import connect as connect_alas
from alas_headless.console.files import ConsoleError, check
from alas_headless.tui.app import HeadlessTUI
from alas_headless.tui.dialogs import Confirm
from apas.tui.app import ConsoleTUI
from autoscript.client import Client as HomeClient
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Footer, Label

PHASES = {
    "busy": "运行中",
    "idle": "等待中",
    "starting": "启动中",
    "paused": "已暂停",
    "draining": "交接中",
    "queued": "排队中",
    "sleeping": "休眠中",
    "blocked": "待核实",
    "failed": "异常",
}
MODES = {"resident": "常驻", "elastic": "弹性", "queued": "轮换", "observe": "观测"}


def overview(client):
    packet = client.request("overview")
    check(
        packet.get("version") == 1 and packet.get("session") and packet.get("profiles"),
        "请连接统一服务端口",
    )
    client.session = packet.pop("session")
    return packet


def detail(port, row, control=False):
    i = row["index"]
    if row["game"] == "alas":
        views, demo = connect_alas(port, control, shared=True)
        check(0 <= i < len(views) and views[i].label in {row["id"], row["name"]}, "ALAS 实例已切换")
        app = HeadlessTUI(views, demo=demo)
        app.index = i
        return app
    client = HomeClient(port, shared=True).connect()
    check(0 <= i < len(client.labels) and client.labels[i] == row["name"], "APAS 实例已切换")
    return ConsoleTUI(client, i)


class Dashboard(App):
    CSS = """
    Screen {padding: 1 2 0 2;}
    #heading {color: $accent; text-style: bold; height: 2;}
    #summary {height: 2;}
    DataTable {height: 1fr; border: round $accent;}
    #hint {height: 2; color: $text-muted; margin-top: 1;}
    Confirm {align: center middle; background: $background 60%;}
    #info-card {width: 66; max-width: 96%; height: auto; max-height: 90%; padding: 1 2; background: $panel; border: round $accent;}
    #info-title {height: 2; text-style: bold;}
    #info-content {height: auto; min-height: 3;}
    #confirm-bar {height: 3; align: right middle;}
    """
    BINDINGS = (
        Binding("s", "resume", "演示入队"),
        Binding("x", "pause", "演示暂停"),
        Binding("r", "refresh_queue", "刷新"),
        Binding("q", "quit", "退出"),
    )

    def __init__(self, client, selected=0):
        super().__init__()
        self.client = client
        self.selected = selected
        self.packet = None
        self.loading = False

    def compose(self) -> ComposeResult:
        yield Label("AutoScript   /   本机总览", id="heading")
        yield Label("连接中…", id="summary", markup=False)
        yield DataTable(id="queue", cursor_type="row", zebra_stripes=True)
        yield Label("↑ ↓ 选择    Enter 进入游戏控制台    实例内按 Q 返回总览", id="hint")
        yield Footer()

    async def on_mount(self):
        self.table = self.query_one(DataTable)
        self.table.add_columns("实例", "游戏", "状态", "模式", "排位", "唤醒", "进度")
        self.table.focus()
        self.set_interval(1, self.action_refresh_queue)
        await self.action_refresh_queue()

    async def action_refresh_queue(self):
        if self.loading or len(self.screen_stack) != 1:
            return
        self.loading = True
        label = self.query_one("#summary", Label)
        try:
            packet = await asyncio.to_thread(overview, self.client)
            if self.packet == packet:
                return
            if self.packet:
                self.selected = self.table.cursor_row
            self.packet = packet
            mode = "模拟演示" if packet["demo"] else "本机托管"
            label.update(
                Text(
                    (
                        "本机观测 · 不接管游戏"
                        if packet.get("observe")
                        else f"{packet['node']}    {mode}    槽位 {packet['used']}/{packet['slots']}"
                    )
                    + ("    已停止分配" if packet["closing"] else "")
                )
            )
            self.table.clear()
            for row in packet["profiles"]:
                wake = (
                    datetime.fromtimestamp(row["wake_at"]).strftime("%H:%M:%S")
                    if row["wake_at"]
                    else "—"
                )
                self.table.add_row(
                    Text(row["name"]),
                    row["game"].upper(),
                    PHASES[row["phase"]],
                    MODES[row["mode"]],
                    str(row["position"] or "—"),
                    wake,
                    Text(row.get("task") or row["detail"]),
                )
            self.table.move_cursor(row=min(self.selected, self.table.row_count - 1))
            self.refresh_bindings()
        except ConsoleError as exc:
            self.packet = None
            self.table.clear()
            label.update(Text(str(exc)))
        finally:
            self.loading = False

    def on_data_table_row_selected(self, event):
        if self.packet:
            self.exit((event.cursor_row, self.packet["profiles"][event.cursor_row], self.client.session))

    def check_action(self, action, parameters):
        if action in {"pause", "resume"}:
            return bool(self.packet and self.packet["demo"])
        return True

    def action_pause(self):
        self.confirm("pause", "暂停托管")

    def action_resume(self):
        self.confirm("resume", "加入队列")

    def confirm(self, action, label):
        if not self.packet or not self.packet["demo"] or self.loading:
            return
        row = self.packet["profiles"][self.table.cursor_row]
        command = {"id": row["id"], "action": action, "confirmed": True, "revision": row["revision"]}
        session = self.client.session

        async def submit(accepted):
            if accepted and self.client.session == session:
                try:
                    await asyncio.to_thread(self.client.request, "demo", command)
                except ConsoleError as exc:
                    self.notify(str(exc), severity="error", markup=False)
                await self.action_refresh_queue()

        self.push_screen(Confirm(label + " · " + row["name"], "仅影响本次演示队列。"), submit)


def connect(args):
    client = Client(args.port)
    if args.snapshot:
        print(json.dumps(overview(client), ensure_ascii=False, indent=2))
        return 0
    selected = 0
    while True:
        choice = Dashboard(client, selected).run()
        if choice is None:
            return 0
        selected, row, session = choice
        current = overview(client)
        check(session == client.session, "后台已切换，请重新选择实例")
        detail(args.port, row, args.control and not current["demo"] and not current.get("observe")).run()
