"""AutoScript plugin SDK 2.0. See SDK_V2.zh-CN.md for lifecycle and wire semantics."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Callable, Literal, Sequence

from autoscript_core.agent.model import require

from . import sdk as v1
from .sdk import Settings as Settings
from .sdk import validate_changes as validate_changes

API = 2
VERSION = "2.0.0"
Scalar = str | int | float | bool | None
Availability = Literal["ok", "stale", "unavailable"]
Tone = Literal["normal", "ok", "warn", "error"]
Operation = Literal["resume", "pause"]


@dataclass(frozen=True)
class Resource:
    id: str
    label: str
    value: Scalar
    unit: str = ""
    icon: str = "Activity"
    status: Availability = "ok"
    hint: str = ""


@dataclass(frozen=True)
class Column:
    id: str
    label: str


@dataclass(frozen=True)
class Table:
    id: str
    title: str
    columns: Sequence[Column]
    rows: Sequence[dict[str, Scalar]]
    kind: str = field(default="table", init=False)


@dataclass(frozen=True)
class Cell:
    id: str
    label: str
    detail: str = ""
    tone: Tone = "normal"


@dataclass(frozen=True)
class Grid:
    id: str
    title: str
    cells: Sequence[Cell]
    columns: int = 6
    kind: str = field(default="grid", init=False)


@dataclass(frozen=True)
class Facts:
    id: str
    title: str
    items: Sequence[Resource]
    kind: str = field(default="facts", init=False)


@dataclass(frozen=True)
class Event:
    at: int
    text: str
    tone: Tone = "normal"


@dataclass(frozen=True)
class Timeline:
    id: str
    title: str
    events: Sequence[Event]
    kind: str = field(default="timeline", init=False)


@dataclass(frozen=True)
class Page:
    id: str
    title: str
    components: Sequence[Table | Grid | Facts | Timeline]
    icon: str = "LayoutDashboard"
    status: Availability = "ok"
    hint: str = ""


@dataclass(frozen=True)
class Action:
    id: Operation
    revision: str
    confirmation: str
    enabled: bool = False
    reason: str = ""


@dataclass(frozen=True)
class Workspace:
    resources: Sequence[Resource] = ()
    pages: Sequence[Page] = ()
    actions: Sequence[Action] = ()
    preview: bool = False
    api: int = field(default=API, init=False)


@dataclass(kw_only=True)
class Console(v1.Console):
    workspace: Callable[[], Workspace]
    preview: Callable[[str, list[dict]], Page] | None = None
    control: Callable[[Operation, str], str] | None = None


@dataclass(frozen=True)
class Group:
    instances: dict[str, Console]
    # Private migration bridge. No native pages or HTTP services in a v2 group.
    native_hub: object = None
    native_server: None = field(default=None, init=False)


@dataclass
class GamePlugin(v1.GamePlugin):
    bind: Callable[..., Group]
    terminal: None = field(default=None, init=False)
    version_api: int = field(default=API, init=False)


def _text(value, *, empty=False, limit=2048):
    require(
        type(value) is str
        and len(value) <= limit
        and (empty or value.strip())
        and all(c.isprintable() or c in "\n\t" for c in value),
        "SDK v2 文本无效",
    )


def _id(value):
    require(type(value) is str and re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", value), "SDK v2 标识无效")


def _icon(value):
    require(type(value) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,47}", value), "图标名无效")


def _scalar(value):
    if type(value) is str:
        _text(value, empty=True)
    else:
        require(
            value is None
            or type(value) is bool
            or (type(value) is int and abs(value) <= 2**53 - 1)
            or (type(value) is float and math.isfinite(value)),
            "SDK v2 只接受有限 JSON 标量",
        )


def _seq(values, limit):
    require(type(values) in (tuple, list) and len(values) <= limit, "SDK v2 列表类型或数量无效")
    return values


def _named(values, expected, limit):
    seen = set()
    for item in _seq(values, limit):
        require(type(item) in expected, "SDK v2 对象类型错误")
        _id(item.id)
        require(item.id not in seen, "SDK v2 标识重复")
        seen.add(item.id)
        yield item


def _available(item):
    require(item.status in ("ok", "stale", "unavailable"), "可用状态无效")
    _icon(item.icon)
    _text(item.hint, empty=item.status == "ok")


def _resources(values):
    for item in _named(values, (Resource,), 64):
        _available(item)
        _text(item.label)
        _text(item.unit, empty=True, limit=32)
        _scalar(item.value)
        require(
            (item.value is None) == (item.status == "unavailable"), "缺失资源必须为 null 并标注 unavailable"
        )


def _validate_page(page):
    require(type(page) is Page, "试算结果须为 Page")
    _id(page.id)
    _text(page.title)
    _available(page)
    require(page.status != "ok" or page.components, "可用页面需要组件")
    for component in _named(page.components, (Table, Grid, Facts, Timeline), 32):
        _text(component.title)
        if isinstance(component, Table):
            keys = set()
            for col in _named(component.columns, (Column,), 32):
                _text(col.label)
                keys.add(col.id)
            require(keys, "表格缺少列")
            for row in _seq(component.rows, 2000):
                require(type(row) is dict and row.keys() == keys, "行字段与列定义不匹配")
                for value in row.values():
                    _scalar(value)
        elif isinstance(component, Facts):
            _resources(component.items)
        elif isinstance(component, Grid):
            require(type(component.columns) is int and 1 <= component.columns <= 24, "网格列数无效")
            for cell in _named(component.cells, (Cell,), 1000):
                _text(cell.label)
                _text(cell.detail, empty=True)
                require(cell.tone in ("normal", "ok", "warn", "error"), "网格状态无效")
        else:
            for event in _seq(component.events, 500):
                require(
                    type(event) is Event and type(event.at) is int and 0 <= event.at <= 253402214400,
                    "时间线须使用 UTC 秒",
                )
                _text(event.text)
                require(event.tone in ("normal", "ok", "warn", "error"), "事件状态无效")


def _wire(value):
    raw = json.dumps(asdict(value), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    require(len(raw.encode()) <= 1024 * 1024, "SDK v2 响应超过 1 MiB")
    return json.loads(raw)


def page_payload(page: Page) -> dict:
    _validate_page(page)
    return _wire(page)


def workspace_payload(console: Console, *, observe: bool = False, demo: bool = False) -> dict:
    """Validate before serialization. Do not confer authority from a presentation flag."""
    require(isinstance(console, Console) and callable(console.workspace), "实例未提供 v2 工作台")
    workspace = console.workspace()
    require(type(workspace) is Workspace, "workspace() 须返回 Workspace")
    _resources(workspace.resources)
    for page in _named(workspace.pages, (Page,), 32):
        _validate_page(page)
    require(
        type(workspace.preview) is bool and workspace.preview == callable(console.preview),
        "试算能力声明与实现不匹配",
    )
    if workspace.preview:
        require(callable(console.settings), "试算需要配置版本")
    for action in _named(workspace.actions, (Action,), 2):
        require(action.id in ("pause", "resume") and type(action.enabled) is bool, "未注册的调度操作")
        _text(action.reason, empty=action.enabled)
        _text(action.confirmation, empty=not action.enabled)
        _text(action.revision, empty=not action.enabled, limit=128)
        require(
            not action.enabled or (not observe and not demo and callable(console.control)),
            "当前实例无控制权限",
        )
    require(not (observe or demo) or console.control is None, "演示或观测实例不得注册控制回调")
    return _wire(workspace)


def validate_group(group, keys, *, observe=False, demo=False):
    require(
        type(group) is Group and type(group.instances) is dict and list(group.instances) == keys,
        "v2 实例与宿主不匹配",
    )
    for console in group.instances.values():
        require(
            isinstance(console, Console)
            and callable(console.read)
            and callable(console.workspace)
            and callable(console.current),
            "v2 实例接口不完整",
        )
        _text(console.label, limit=128)
        _text(console.device_label, limit=64)
        require(not (observe or demo) or console.control is None, "演示或观测实例不得注册控制回调")
        require(not observe or console.save is None, "观测实例不得注册保存回调")
        require(not observe or callable(console.observed), "观测实例必须可读")


def preview_payload(
    console: Console, revision: str, changes: list[dict], *, observe=False, demo=False
) -> dict:
    require(callable(console.preview) and callable(console.settings), "实例不支持试算")
    require(workspace_payload(console, observe=observe, demo=demo)["preview"], "实例未声明试算")
    doc = console.settings()
    require(type(revision) is str and revision and revision == doc.get("revision"), "试算配置版本已变化")
    require(type(changes) is list and len(changes) <= 32, "试算需要 0–32 项修改")
    if changes:
        # Draft editing and persistence are independent. Per-field editable is still enforced.
        validate_changes({**doc, "writable": True}, revision, changes)
    result = page_payload(console.preview(revision, changes))
    require(console.settings().get("revision") == revision, "试算期间配置已变化")
    return result
