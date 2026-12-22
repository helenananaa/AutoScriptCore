"""Terminal navigation over the very same loopback service used by the browser."""

import asyncio
import json
from datetime import datetime
from http.client import HTTPConnection, HTTPException

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Footer, Label

from autoscript_core import AgentError
from autoscript_core.agent.model import require as check

from .dialogs import Confirm
from .panels import Workbench
from .plugins import Registry


class Client:
    def __init__(self, port: int):
        check(1024 <= port <= 65535, "WebUI 端口无效")
        self.port = port
        self.session = ""

    def request(self, path: str, command=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=25 if command else 4)
        try:
            headers = {"X-ALAS-Client": "1"}
            if command:
                headers.update({"Content-Type": "application/json", "X-ALAS-Session": self.session})
            connection.request(
                "POST" if command else "GET",
                "/api/" + path,
                json.dumps(command) if command else None,
                headers,
            )
            response = connection.getresponse()
            data = json.loads(response.read(4 << 20))
        except (OSError, HTTPException, ValueError):
            raise AgentError(f"无法访问本机 WebUI 端口 {self.port}，请检查服务") from None
        finally:
            connection.close()
        check(isinstance(data, dict), "WebUI 响应无效")
        check(response.status == 200, data.get("message", "服务拒绝请求，请重新连接"))
        return data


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
        packet.get("version") == 1 and packet.get("session") and isinstance(packet.get("profiles"), list),
        "请连接统一服务端口",
    )
    client.session = packet.pop("session")
    return packet


def detail(port, row, control=False, directory=None):
    plugin = Registry(directory).load(row["game"])
    check(plugin.terminal, "此插件没有独立终端")
    return plugin.terminal(port, row, control)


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
        Binding("s", "resume", "加入队列"),
        Binding("x", "pause", "暂停托管"),
        Binding("n", "native", "专属终端"),
        Binding("r", "refresh_queue", "刷新"),
        Binding("q", "quit", "退出"),
    )

    def __init__(self, client, selected=0, *, control=False):
        self.control = control
        super().__init__()
        self.client = client
        self.selected = selected
        self.packet = None
        self.native = False
        self.loading = False

    def compose(self) -> ComposeResult:
        yield Label("AutoScript   /   本机总览", id="heading")
        yield Label("连接中…", id="summary", markup=False)
        yield DataTable(id="queue", cursor_type="row", zebra_stripes=True)
        yield Label("↑ ↓ 选择    Enter 打开公共工作台    N 专属终端    Q 返回", id="hint")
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
            mode = "集群" if packet.get("cluster") else "模拟演示" if packet["demo"] else "本机托管"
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
                    datetime.fromtimestamp(row["wake_at"]).strftime("%H:%M:%S") if row["wake_at"] else "—"
                )
                self.table.add_row(
                    Text((row.get("node_id", "") + " · " if row.get("node_id") else "") + row["name"]),
                    row["game"].upper(),
                    "离线" if row.get("online") is False else PHASES[row["phase"]],
                    MODES[row["mode"]],
                    str(row["position"] or "—"),
                    wake,
                    Text(row.get("task") or row["detail"]),
                )
            if self.table.row_count:
                self.table.move_cursor(row=min(self.selected, self.table.row_count - 1))
            self.refresh_bindings()
        except ValueError as exc:
            self.packet = None
            self.table.clear()
            label.update(Text(str(exc)))
        finally:
            self.loading = False

    def action_native(self):
        if self.packet and self.table.row_count:
            row = self.packet["profiles"][self.table.cursor_row]
            if row["game"] not in self.packet.get("native", {}):
                self.notify("该游戏使用公共工作台")
                return
            self.native = True
            self.exit((self.table.cursor_row, row, self.client.session))

    def on_data_table_row_selected(self, event):
        if self.packet and self.table.row_count:
            self.exit((event.cursor_row, self.packet["profiles"][event.cursor_row], self.client.session))

    def check_action(self, action, parameters):
        if action in {"pause", "resume"}:
            return bool(
                self.packet
                and (
                    self.packet["demo"]
                    or (self.control and any(p.get("queue_control") for p in self.packet["profiles"]))
                )
            )
        return True

    async def action_pause(self):
        await self.confirm("pause", "暂停托管")

    async def action_resume(self):
        await self.confirm("resume", "加入队列")

    async def confirm(self, action, label):
        if not self.packet or self.loading or not self.table.row_count or len(self.screen_stack) != 1:
            return
        row = self.packet["profiles"][self.table.cursor_row]
        session = self.client.session
        mode = "demo" if self.packet["demo"] else "control"
        if mode == "demo":
            revision = row["revision"]
            detail = "仅影响本次演示队列。"
        else:
            if not self.control or not row.get("queue_control"):
                self.notify("此实例未授权托管控制", severity="warning")
                return
            self.loading = True
            try:
                review = await asyncio.to_thread(self.client.request, "instance/" + row["id"] + "/control")
                check(review["action"] == action and review["id"] == row["id"], "当前状态不允许此操作")
                revision = review["revision"]
                detail = (
                    self.packet["devices"][row["id"]] + " · " + row["id"] + "\n\n" + review["confirmation"]
                )
            except ValueError as exc:
                self.notify(str(exc), severity="error", markup=False)
                return
            finally:
                self.loading = False
        command = {"id": row["id"], "action": action, "confirmed": True, "revision": revision}

        async def submit(accepted):
            if accepted and self.client.session == session:
                try:
                    await asyncio.to_thread(self.client.request, mode, command)
                except ValueError as exc:
                    self.notify(str(exc), severity="error", markup=False)
                await self.action_refresh_queue()

        self.push_screen(Confirm(label + " · " + row["name"], detail), submit)


def connect(args):
    client = Client(args.port)
    if args.snapshot:
        print(json.dumps(overview(client), ensure_ascii=False, indent=2))
        return 0
    selected = 0
    while True:
        dashboard = Dashboard(client, selected, control=args.control)
        choice = dashboard.run()
        if choice is None:
            return 0
        selected, row, session = choice
        current = overview(client)
        check(session == client.session, "后台已切换，请重新选择实例")
        if dashboard.native:
            detail(
                args.port,
                row,
                args.control and not current["demo"] and not current.get("observe"),
                args.plugins_dir,
            ).run()
        else:
            Workbench(
                client,
                row,
                editable=current["demo"] or args.control or current.get("observe", False),
                sdk_v2=current.get("plugin_api", {}).get(row["game"]) in (2, 3),
            ).run()
