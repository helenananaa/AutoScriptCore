"""Bind game-specific views to a single node. No device operations in request handlers."""

from __future__ import annotations

import secrets
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from alas_headless.agent.config import alas_factory, load_node
from alas_headless.console.agent import AgentEndpoint
from alas_headless.console.hub import ConsoleHub as AlasHub
from apas.console import device_views
from apas.demo import mixed
from apas.observer import from_file
from apas.preferences import configure
from apas.shared import factory_for
from autoscript.hub import ConsoleHub as ApasHub

from autoscript_core import AgentError, LocalAgent
from autoscript_core.agent.model import require
from autoscript_core.agent.runtime import background


class Host:
    def __init__(self, node: LocalAgent, homes, *, demo=False, settings=None):
        self.node = node
        self.demo = demo
        self.session = secrets.token_urlsafe(32)
        self.hubs = {}
        self.links = {}
        self._revisions = {}
        ships = [name for name, p in node.profiles.items() if p.game == "alas"]
        if ships:
            endpoint = AgentEndpoint(node, demo=demo, names=ships)
            self.hubs["alas"] = AlasHub.from_agents([endpoint], demo=demo)
            for index, name in enumerate(ships):
                label = "碧蓝航线 · 日用" if demo else name
                self.links[name] = (index, label)
        if homes:
            apas = ApasHub(homes, node=node, demo=demo, shared=True)
            self.hubs["apas"] = configure(apas, settings)
            for index, view in enumerate(homes):
                self.links[view.key] = (index, view.label)
        require(set(self.links) == set(node.profiles), "实例与调度节点不匹配")

    def overview(self):
        with self.node.synchronized():
            view = self.node.status()
            view.update(demo=self.demo, version=1)
            for row in view["profiles"]:
                name = row["id"]
                row["index"], row["name"] = self.links[name]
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
            channel = self.hubs[row["game"]].channels[row["index"]]
            if row["game"] == "alas":
                summary = channel.summary()
                row["task"] = summary["currentTask"] or "原生调度中"
            elif channel.plan:
                state = channel.plan.status()
                current = state["current"]
                row["task"] = channel.plan.titles.get(current, "") if current else ""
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


class Observer:
    """Read existing game instances without reserving a slot or issuing any lifecycle operation."""

    demo = False

    def __init__(self, ships, homes):
        self.hubs = {}
        self.session = secrets.token_urlsafe(32)
        if ships:
            self.hubs["alas"] = AlasHub(ships)
        if homes:
            self.hubs["apas"] = configure(ApasHub(homes))

    def public(self):
        rows = []
        for game, hub in self.hubs.items():
            for index, channel in enumerate(hub.channels):
                view = channel.instance.snapshot()
                if game == "alas":
                    status, detail = view.report.state, view.report.detail
                else:
                    status, detail = view.status, view.detail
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
                        "id": f"{game}-{index}",
                        "index": index,
                        "name": channel.instance.label,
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


def configured(args):
    authorized = set(args.manage_mumu)
    factories = {
        "alas": alas_factory,
        "apas": factory_for(
            authorized,
            manager=args.manager,
            adb=args.adb,
            settings_dir=args.settings_dir,
            null_render=args.null_render,
            timeout=args.timeout,
        ),
    }
    node = load_node(args.node, repo=args.repo, registry=factories)
    require(set(args.resume) <= set(node.profiles), "指定恢复的实例不存在")
    homes = [node.drivers[k].instance for k, p in node.profiles.items() if p.game == "apas"]
    require(
        {f"mumu-{n}" for n in authorized} == {v.key for v in homes}, "授权编号与节点内的 MuMu 不匹配"
    )
    return node, homes


@contextmanager
def serve_host(args):
    if args.demo:
        with TemporaryDirectory(prefix="autoscript-demo-") as tmp:
            views, node = mixed(Path(tmp), slots=args.slots or 1)
            host = Host(node, [v for v in views if v.game == "apas"], demo=True)
            with background(node, demo=True):
                yield host
    elif args.observe:
        with ExitStack() as stack:
            try:
                homes = (
                    [from_file(args.file)] if args.file else device_views(args.serial or [], args.adb)
                )
            except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
                raise AgentError("请核对 APAS 设备或离线快照") from None
            host = Observer(args.ships, homes)
            if args.serial:
                for home in homes:
                    stack.enter_context(home)
            yield host
    else:
        node, homes = configured(args)
        host = Host(node, homes, settings=args.settings_dir)
        with background(node):
            with node.synchronized():
                for key in args.resume:
                    if node.records[key].phase in {"paused", "sleeping", "failed"}:
                        node.wake(key)
            yield host
