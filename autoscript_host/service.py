"""Plugins own native task semantics. The host owns slots, lifecycle and the common UI."""

import secrets
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from autoscript_core import AgentError, LocalAgent
from autoscript_core.agent.model import Policy, require
from autoscript_core.agent.runtime import background
from autoscript_core.agent.state import Journal

from . import sdk_v2, sdk_v3
from .computation import Workers
from .control import ManagedControls
from .node_config import configured
from .plugins import Registry
from .sdk import validate_changes


class Workspace:
    def __init__(self, registry, plugins):
        self.registry = registry or Registry()
        self.plugins = self.registry.active() if plugins is None else plugins
        self.session = secrets.token_urlsafe(32)
        self.groups, self.links, self.consoles, self.hubs = {}, {}, {}, {}
        self.manage_plugins = False
        self.controls = None
        self.apps = {}
        self.workers = Workers(self.registry.root)

    def attach(self, game, keys, views=None, settings=None):
        group = self.plugins[game].bind(self.node, keys, views, self.demo, settings)
        if self.plugins[game].version_api >= sdk_v2.API:
            sdk_v2.validate_group(group, keys, observe=self.node is None, demo=self.demo)
        if self.plugins[game].version_api == 3:
            package = self.registry.package(game)
            self.apps.update(dict.fromkeys(keys, package))
        require(list(group.instances) == keys, "插件实例与队列不匹配")
        self.groups[game] = group
        if group.native_hub:
            self.hubs[game] = group.native_hub
        for index, (key, console) in enumerate(group.instances.items()):
            self.links[key] = (index, console.label)
            self.consoles[key] = console

    def application(self, key):
        require(key in self.apps, "实例没有独立应用")
        return self.apps[key]

    def compute(self, key, revision, request):
        package = self.application(key)
        require(self.node is not None and not self.node.closing, "当前节点未开放计算")
        sdk_v3.check_request(package.describe(), revision, request)
        snapshot = self.instance(key, "state") if request["op"] == "start" else None
        return self.workers.request(key, package, request, snapshot)

    def devices(self):
        # Do not send driver resources, ADB serials or native account keys to the browser.
        devices = {}
        for game, group in self.groups.items():
            meta = self.registry.builtins.get(game, {})
            for i, (key, console) in enumerate(group.instances.items(), 1):
                label = console.device_label
                if not label:
                    prefix = meta.get("demo_device") if self.demo else None
                    label = f"{prefix} {i:02}" if prefix else f"实例设备 {len(devices) + 1:02}"
                devices[key] = label
        return devices

    def instance(self, key, section):
        require(key in self.consoles, "实例不存在")
        console = self.consoles[key]
        if section == "control":
            require(self.controls is not None, "当前服务未授权实机队列控制")
            return self.controls.prepare(key)
        if section == "workspace":
            return sdk_v2.workspace_payload(console, observe=self.node is None, demo=self.demo)
        if section == "state":
            return console.read()
        require(section == "settings", "视图不存在")
        if not console.settings:
            return {"writable": False, "panels": [], "note": "当前实例没有可用配置"}
        doc = console.settings()
        return {**doc, "writable": bool(doc["writable"] and console.save)}

    def preview(self, key, revision, changes):
        console = self.consoles.get(key)
        require(isinstance(console, sdk_v2.Console), "实例不支持 v2 试算")
        return sdk_v2.preview_payload(console, revision, changes, observe=self.node is None, demo=self.demo)

    def save(self, key, revision, changes):
        doc = self.instance(key, "settings")
        validate_changes(doc, revision, changes)
        message = self.consoles[key].save(revision, changes)
        return {"message": message}


class Host(Workspace):
    def __init__(self, node, homes=None, *, demo=False, settings=None, registry=None, plugins=None):
        super().__init__(registry, plugins)
        self.node, self.demo = node, demo
        self._revisions = {}
        for game in dict.fromkeys(p.game for p in node.profiles.values()):
            require(game in self.plugins, "节点需要已禁用的插件")
            keys = [k for k, p in node.profiles.items() if p.game == game]
            self.attach(game, keys, homes if game == "apas" else None, settings)
        require(set(self.links) == set(node.profiles), "实例与调度节点不匹配")

    def overview(self):
        with self.node.synchronized():
            view = self.node.status()
            view.update(demo=self.demo, version=1)
            for row in view["profiles"]:
                name = row["id"]
                row["index"], row["name"] = self.links[name]
                if name in self.apps:
                    row["app"] = self.apps[name].describe()
                if self.controls and name in self.controls:
                    row["queue_control"] = True
                if self.demo:
                    record = self.node.records[name]
                    old, revision = self._revisions.get(name, (None, ""))
                    stamp = (record.token, record.phase, record.since, record.next_run)
                    if stamp != old:
                        revision = secrets.token_urlsafe(16)
                        self._revisions[name] = stamp, revision
                    row["revision"] = revision
            return view

    def public(self):
        # Leave the node lock before entering the per-game locks. Commands
        # acquire those locks in the opposite order.
        view = self.overview()
        for row in view["profiles"]:
            if row["phase"] != "busy":
                continue
            row["task"] = self.consoles[row["id"]].current() or row.get("detail", "")
        return view

    def demo_action(self, key, action, revision):
        # Live ALAS commands require its reviewed native confirmation.
        # APAS VM authority only comes from the local host command line.
        with self.node.synchronized():
            require(self.demo and not self.node.closing, "本接口只允许演示操作")
            row = next((r for r in self.overview()["profiles"] if r["id"] == key), None)
            require(row and row["revision"] == revision, "队列已更新，请刷新后重新确认")
            if action == "pause" and row["phase"] in {"queued", "busy", "idle", "starting", "sleeping"}:
                self.node.pause(key)
            elif action == "resume" and row["phase"] == "paused":
                self.node.wake(key)
            else:
                raise AgentError("当前状态不允许此操作")
            self._revisions.pop(key, None)
            return self.overview()


class Observer(Workspace):
    demo = False
    node = None

    def public(self):
        rows = []
        for game, group in self.groups.items():
            for index, (key, console) in enumerate(group.instances.items()):
                status, detail = console.observed()
                phase = {
                    "running": "busy",
                    "starting": "starting",
                    "idle": "idle",
                    "stopping": "draining",
                    "stopped": "paused",
                    "failed": "failed",
                }.get(status, "blocked")
                rows.append(
                    {
                        "id": key,
                        "index": index,
                        "name": console.label,
                        "app": self.apps[key].describe() if key in self.apps else None,
                        "game": game,
                        "phase": phase,
                        "detail": detail,
                        "mode": "observe",
                        "position": None,
                        "wake_at": None,
                        "successor": "",
                        "priority": None,
                    }
                )
        return {
            "version": 1,
            "demo": False,
            "observe": True,
            "node": "local",
            "profiles": rows,
            "closing": False,
            "slots": None,
            "used": None,
        }


@contextmanager
def serve_host(args):
    registry = Registry(getattr(args, "plugins_dir", None), v2=getattr(args, "sdk_v2", ()))
    plugins = registry.active()
    with ExitStack() as stack:
        if args.demo:
            tmp = stack.enter_context(TemporaryDirectory(prefix="autoscript-demo-"))
            bindings = []
            for game, plugin in plugins.items():
                for profile, driver in plugin.demo(time.time):
                    require(profile.game == game, "插件注册了其他游戏的实例")
                    bindings.append((profile, driver))
            if bindings:
                policy = Policy(
                    slots=args.slots or 1, min_session=5, max_session=60, idle_release=30, prewarm=5
                )
                node = LocalAgent(Journal(Path(tmp), "demo"), policy, bindings)
                host = Host(node, demo=True, registry=registry, plugins=plugins)
                stack.enter_context(background(node, demo=True))
            else:
                host = Observer(registry, plugins)
        elif args.observe:
            host = Observer(registry, plugins)
            require(
                not (getattr(args, "ships", None) or getattr(args, "bundle", None)) or "alas" in plugins,
                "观测运行包需要启用 ALAS",
            )
            require(not (args.serial or args.file) or "apas" in plugins, "观测家园需要启用 APAS")
            for game, plugin in sorted(plugins.items()):
                views = plugin.observe(args, stack) if plugin.observe else []
                if views:
                    host.attach(game, [f"{game}-{i}" for i in range(len(views))], views)
            require(host.links, "没有可用的观测实例")
        else:
            node, _ = configured(args, plugins)
            host = Host(node, settings=args.settings_dir, registry=registry, plugins=plugins)
            if getattr(args, "run", False):
                host.controls = ManagedControls(host, args.manage_mumu)
            stack.enter_context(background(node))
            with node.synchronized():
                for key in args.resume:
                    if node.records[key].phase in {"paused", "sleeping", "failed"}:
                        node.wake(key)
        host.manage_plugins = getattr(args, "manage_plugins", False)
        stack.callback(host.workers.discard)
        yield host
