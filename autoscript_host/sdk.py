"""Public host API v1. Plugins supply Python data and lifecycle callbacks, never HTML."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import RLock
from typing import Callable

from autoscript_core.agent.model import GameDriver, Profile, require

API = 1


@dataclass
class Console:
    """An instance's public projection. No device identifiers or unfiltered game state."""

    label: str
    read: Callable[[], dict]
    settings: Callable[[], dict] | None = None
    save: Callable[[str, list[dict]], str] | None = None
    current: Callable[[], str] = lambda: ""
    observed: Callable[[], tuple[str, str]] | None = None
    # Optional public alias, shared by profiles on the same device. Never a serial or address.
    device_label: str = ""


@dataclass
class Group:
    instances: dict[str, Console]
    native_hub: object = None
    native_server: object = None


@dataclass
class GamePlugin:
    """One group per game. Drivers implement the core's existing GameDriver contract."""

    id: str
    bind: Callable[..., Group]
    demo: Callable[..., list[tuple[Profile, GameDriver]]] = lambda clock: []
    factory: Callable | None = None
    observe: Callable | None = None
    validate: Callable = lambda args, profiles: None
    terminal: Callable | None = None
    version_api: int = API


def validate_changes(document, revision, changes):
    require(document.get("writable") is True, "当前实例只读")
    require(revision == document["revision"], "配置或运行状态已变化，请重新载入")
    require(type(changes) is list and 1 <= len(changes) <= 32, "一次请提交 1–32 项修改")
    items = {}
    for panel in document["panels"]:
        for group in panel["groups"]:
            for item in group["items"]:
                require(item["path"] not in items, "插件字段路径重复")
                items[item["path"]] = item
    for change in changes:
        require(type(change) is dict and set(change) == {"path", "value"}, "配置格式错误")
        path, value = change["path"], change["value"]
        require(type(path) is str and path in items, "未知或重复的配置项")
        item = items.pop(path)
        require(item["editable"] is True, "字段只读")
        kind = item["type"]
        allowed = (
            kind == "checkbox"
            and type(value) is bool
            or kind == "select"
            and type(value) is str
            and value in dict(item["options"])
            or kind == "integer"
            and type(value) is int
            and item["min"] <= value <= item["max"]
            or kind == "text"
            and type(value) is str
            and len(value) <= item.get("maxLength", 256)
        )
        require(allowed, "配置类型、范围或选项不正确")


class Settings:
    """Optional in-memory store for plugins with no native configuration system."""

    def __init__(self, panels, *, note="仅本次会话有效"):
        self._lock = RLock()
        self._data = {
            "panels": deepcopy(panels),
            "revision": token_urlsafe(18),
            "writable": True,
            "note": note,
        }
        self._items = {}
        for panel in self._data["panels"]:
            for group in panel["groups"]:
                for item in group["items"]:
                    path = item["path"]
                    require(path not in self._items, "字段路径重复")
                    self._items[path] = item
                    if item.setdefault("editable", True):
                        validate_changes(
                            self._data, self._data["revision"], [{"path": path, "value": item["value"]}]
                        )

    def __getitem__(self, key):
        with self._lock:
            return self._items[key]["value"]

    def describe(self):
        with self._lock:
            return deepcopy(self._data)

    def save(self, revision, changes):
        with self._lock:
            validate_changes(self._data, revision, changes)
            for change in changes:
                self._items[change["path"]]["value"] = change["value"]
            self._data["revision"] = token_urlsafe(18)
            return "已保存配置"
