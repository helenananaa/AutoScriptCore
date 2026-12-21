# SPDX-License-Identifier: GPL-3.0-only
# Adapted 2026-12-20 from wess09/AzurPilot @ c8ddc0c6f06b55f054742f5deb782e45a4aec0ea.
# See NOTICE.md for source paths and changes.
"""Shared task editor for both plugin APIs."""

from dataclasses import dataclass
from typing import Any

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Switch

from .dialogs import Confirm, InfoScreen


@dataclass
class Document:
    name: str
    revision: str
    note: str
    writable: bool
    rows: list[dict]

    def panels(self):
        return [(p["name"], p["title"]) for p in self.rows]

    def groups(self, task):
        return next(p["groups"] for p in self.rows if p["name"] == task)


class ConfigModal(ModalScreen[list]):
    """托管任务配置模态弹窗。"""

    BINDINGS = (
        Binding("escape", "dismiss_modal", "关闭", priority=True),
        Binding("f6", "preview_draft", "试算", priority=True),
        Binding("ctrl+s", "save_and_exit", "保存", priority=True),
    )

    DEFAULT_CSS = """
    ConfigModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.75);
    }
    #config-dialog {
        width: 96%;
        max-width: 100;
        height: 96%;
        background: #161b22;
        border: round #45a89a;
        padding: 0 1;
    }
    #config-title-box {
        height: 2;
        align: left middle;
        border-bottom: solid $primary-darken-3;
        margin-bottom: 0;
    }
    #config-title {
        text-style: bold;
        color: $accent;
        margin-right: 2;
    }
    #config-help {
        color: $text-muted;
        width: 1fr;
        text-align: right;
        text-overflow: ellipsis;
        text-wrap: nowrap;
    }
    #task-selector-box {
        height: 3;
        margin-bottom: 0;
        align: left middle;
    }
    #select-task {
        width: 100%;
    }
    #form-scroll {
        height: 1fr;
        min-height: 3;
        background: #0d1117;
        border: solid #30363d;
        padding: 0 1;
        margin-bottom: 0;
    }
    .group-header {
        text-style: bold;
        color: #69dfc6;
        background: #21262d;
        padding: 0 1;
        margin-top: 0;
        margin-bottom: 0;
    }
    .field-row {
        height: auto;
        padding: 0 1;
        border-bottom: dashed #21262d;
    }
    .field-label {
        text-style: bold;
        color: #e6edf3;
        text-wrap: wrap;
        height: auto;
        width: 100%;
    }
    .field-help {
        color: #8b949e;
        text-wrap: wrap;
        height: auto;
        width: 100%;
    }
    .field-ctrl { width: auto; min-width: 10; max-width: 100%; }
    .readonly { color: #a8bbcc; height: auto; width: 100%; }
    #config-action-bar {
        height: 3;
        align: right middle;
    }
    .config-btn {
        margin-left: 2;
        min-width: 10;
    }
    """

    def __init__(
        self,
        document: Document,
        initial_task: str | None = None,
        *,
        submit=None,
        preview=False,
    ) -> None:
        super().__init__()
        self.document = document
        self.submit = submit
        self.preview = preview
        self.submitting = False
        self.instance = document.name
        self.configurable_tasks = document.panels()

        # 确定初始选中的任务
        task_codes = [t[0] for t in self.configurable_tasks]
        if initial_task and initial_task in task_codes:
            self.current_task = initial_task
        elif task_codes:
            self.current_task = task_codes[0]
        else:
            raise ValueError("没有任务")

        # 暂存当前正在编辑的表单项信息：{path: metadata}
        self.active_fields: dict[str, dict[str, Any]] = {}
        self.original = {
            i["path"]: i["value"] for p in document.rows for g in p["groups"] for i in g["items"]
        }
        self.drafts = {}
        self.control_ids = {path: f"field_{index}" for index, path in enumerate(self.original)}
        self._confirm_discard = False
        self.ready = False

    def compose(self) -> ComposeResult:
        with Vertical(id="config-dialog"):
            with Horizontal(id="config-title-box"):
                yield Label(
                    f"{self.instance} · {'编辑' if self.document.writable else '仅试算' if self.preview else '只读'}",
                    id="config-title",
                    markup=False,
                )
                yield Label("Esc 返回", id="config-help")

            with Horizontal(id="task-selector-box"):
                # Text 提示不会被当作 Rich markup 解析，避免标题里的方括号被吞掉。
                options = [(Text(f"{title} ({code})"), code) for code, title in self.configurable_tasks]
                yield Select(options=options, value=self.current_task, id="select-task", allow_blank=False)

            yield VerticalScroll(id="form-scroll")

            with Horizontal(id="config-action-bar"):
                if self.preview:
                    yield Button(Text("试算 (F6)"), id="btn-preview", classes="config-btn")
                if self.document.writable:
                    yield Button(
                        Text("保存 (Ctrl+S)"), id="btn-save", variant="success", classes="config-btn"
                    )
                yield Button(Text("返回 (Esc)"), id="btn-cancel", variant="default", classes="config-btn")

    async def on_mount(self) -> None:
        """初次挂载加载当前任务的参数表单。"""
        await self.render_task_form(self.current_task)

    async def on_select_changed(self, event: Select.Changed) -> None:
        """切换任务下拉项时，重绘该任务的配置表单。"""
        # 严格限定：只有顶部的任务选择下拉框能够触发表单重绘，拦截表单内部所有参数字段的冒泡事件
        if getattr(event.select, "id", None) != "select-task":
            return
        if event.value and event.value != self.current_task:
            if not self.ready or self.submitting or any(c["value"] is None for c in self.collect_changes()):
                event.select.value = self.current_task
                self.app.notify("请先检查输入，或等待当前操作完成", severity="warning")
                return
            self.current_task = str(event.value)
            self._confirm_discard = False
            await self.render_task_form(self.current_task)

    # ------------------------------------------------------------------
    # 表单渲染
    # ------------------------------------------------------------------
    async def render_task_form(self, task: str) -> None:
        """根据后端元数据动态生成配置表单控件。

        Args:
            task (str): 任务名称。
        """
        self.ready = False
        scroll = self.query_one("#form-scroll", VerticalScroll)

        try:
            groups = self.document.groups(task)
        except (KeyError, ValueError, AttributeError, TypeError):
            await scroll.remove_children()
            self.active_fields.clear()
            await scroll.mount(Label("配置结构不兼容，已停止编辑", classes="field-help"))
            return

        controls: list[Any] = []
        self.active_fields.clear()

        if not groups:
            controls.append(Label("该任务暂无可修改的配置项", classes="field-help"))
        else:
            for group in groups:
                controls.append(
                    Label(
                        f"── {group['group_title']} ({group['group_name']}) ──",
                        classes="group-header",
                        markup=False,
                    )
                )
                for item in group["items"]:
                    controls.extend(self._build_field(item))

        await scroll.remove_children()
        await scroll.mount_all(controls)
        if self.document.writable:
            self.query_one("#btn-save", Button).disabled = not (self.active_fields or self.drafts)
        scroll.scroll_home(animate=False)
        self.ready = True

    def _build_field(self, item: dict[str, Any]) -> list[Any]:
        path, title, arg = item["path"], item["title"], item.get("arg", "")
        current = self.drafts.get(path, item["value"])
        label = f"{title} ({arg})" if arg and title != arg else title
        if (
            not (self.document.writable or self.preview)
            or not item["editable"]
            or item["type"] not in {"checkbox", "select", "integer", "text"}
        ):
            reason = "系统管理" if item.get("native") else "只读"
            text = f"{label}  ·  {current}  ·  {reason} / {item.get('evidence', '')}"
            return [Label(Text(text), classes="readonly")]
        self.active_fields[path] = item
        children = [Label(Text(label + "  ·  " + item.get("evidence", "")), classes="field-label")]
        if item.get("help"):
            children.append(Label(Text(item["help"]), classes="field-help"))
        if item["type"] == "checkbox":
            children.append(Switch(value=current, id=self._ctrl_id(path), classes="field-ctrl"))
        elif item["type"] in ("integer", "text"):
            children.append(
                Input(
                    value=str(current),
                    id=self._ctrl_id(path),
                    type="integer" if item["type"] == "integer" else "text",
                )
            )
        else:
            children.append(
                Select(
                    options=[(Text(label), opt) for opt, label in item["options"]],
                    value=current,
                    id=self._ctrl_id(path),
                    allow_blank=False,
                )
            )
        return [Vertical(*children, classes="field-row")]

    def _ctrl_id(self, path):
        return self.control_ids[path]

    def collect_changes(self):
        for path, item in self.active_fields.items():
            value = self.query_one("#" + self._ctrl_id(path)).value
            if item["type"] == "integer":
                try:
                    value = int(value)
                except ValueError:
                    value = None
            if value != item["value"]:
                self.drafts[path] = value
            else:
                self.drafts.pop(path, None)
        return [{"path": path, "value": value} for path, value in self.drafts.items()]

    async def _send(self, operation, changes):
        if self.submitting:
            return
        if len(changes) > 32:
            self.app.notify("一次最多处理 32 项修改", severity="error")
            return
        if not self.submit:
            self.dismiss(changes)
            return
        self.submitting = True
        try:
            result = await self.submit(operation, changes)
            if operation == "preview":
                title, body = result
                self.app.push_screen(InfoScreen(title + " · 仅试算", body))
            else:
                self.dismiss(changes)
        except ValueError as exc:
            self.app.notify(str(exc) + " · 草稿已保留", severity="error", markup=False)
        finally:
            self.submitting = False

    async def action_preview_draft(self):
        if not self.preview or not self.ready:
            return
        changes = self.collect_changes()
        if any(c["value"] is None for c in changes):
            self.app.notify("需要填写整数", severity="error")
            return
        await self._send("preview", changes)

    def action_save_and_exit(self) -> None:
        if not self.document.writable or not self.ready:
            return
        changes = self.collect_changes()
        if not changes:
            self.app.notify("没有改动")
            return
        if any(c["value"] is None for c in changes):
            self.app.notify("需要填写整数", severity="error")
            return
        diff = [f"{c['path']}   {self.original[c['path']]} → {c['value']}" for c in changes]
        body = "\n".join(diff) + "\n\n" + self.document.note

        async def confirmed(accepted):
            if accepted:
                await self._send("settings", changes)

        self.app.push_screen(Confirm(f"保存到 {self.instance}？", body), confirmed)

    def action_dismiss_modal(self):
        if self.submitting:
            return
        if self.ready and self.collect_changes() and not self._confirm_discard:
            self._confirm_discard = True
            self.app.notify("有未保存的修改，再按一次 Esc 放弃", severity="warning")
            return
        self.dismiss([])

    async def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "btn-preview":
            await self.action_preview_draft()
        if event.button.id == "btn-save":
            self.action_save_and_exit()
        elif event.button.id == "btn-cancel":
            self.action_dismiss_modal()
