"""Construct the execution side from local policy only. No network-provided modules or driver options."""

import time
from pathlib import Path
from types import SimpleNamespace

from autoscript_core import Journal, LocalAgent
from autoscript_core.agent.demo import ExampleGame
from autoscript_core.agent.model import Policy, Profile, require
from autoscript_core.agent.state import atomic_json
from autoscript_host import sdk_v2 as sdk
from autoscript_host.control import ManagedControls
from autoscript_host.node_config import configured
from autoscript_host.plugins import Registry, document
from autoscript_host.service import Host

PATH = "Inspect.Plan.Amount"


def orchard(account):
    """Portable fixture. Restarting never needs access to the sample from the source checkout."""

    def demo(clock):
        return [
            (
                Profile("farm", "orchard", account, enabled=True),
                ExampleGame("farm", clock, duration=3, period=12),
            )
        ]

    def bind(node, keys, views, demo, settings):
        path = settings / "orchard.json"
        initial = document(path)["amount"] if path.exists() else 3
        store = sdk.Settings(
            [
                {
                    "name": "Inspect",
                    "title": "果园巡检",
                    "category": "果园",
                    "groups": [
                        {
                            "group_name": "Plan",
                            "group_title": "采摘计划",
                            "items": [
                                {
                                    "path": PATH,
                                    "title": "预计采摘数",
                                    "type": "integer",
                                    "min": 0,
                                    "max": 9,
                                    "value": initial,
                                }
                            ],
                        }
                    ],
                }
            ],
            note="保存在执行节点",
        )

        def save(rev, changes):
            sdk.validate_changes(store.describe(), rev, changes)
            atomic_json(path, {"amount": changes[0]["value"]})
            return store.save(rev, changes)

        def metrics():
            return [
                sdk.Resource("ripe", "成熟", 9, "颗", "Sprout"),
                sdk.Resource("amount", "计划采摘", store[PATH], "颗", "Wheat"),
                sdk.Resource("left", "剩余", 9 - store[PATH], "颗", "Leaf"),
                sdk.Resource(
                    "runs", "本次进程启动任务", len(node.drivers["farm"].starts), "次", "Activity"
                ),
            ]

        def workspace():
            return sdk.Workspace(
                metrics(),
                [sdk.Page("orchard", "果园", [sdk.Facts("crop", "采摘计划", metrics())], "Sprout")],
                preview=True,
            )

        def preview(revision, changes):
            value = changes[0]["value"] if changes else store[PATH]
            return sdk.Page(
                "plan",
                "试算结果",
                [sdk.Facts("crop", "产量", [sdk.Resource("left", "剩余", 9 - value, "颗")])],
            )

        def read():
            with node.synchronized():
                starts = list(node.drivers["farm"].starts)
                phase = node.records["farm"].phase
            history = [
                time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + " · 开始巡检" for t in starts[-60:]
            ]
            task = {
                "name": "Inspect",
                "title": "果园巡检",
                "enabled": phase != "paused",
                "state": "running" if phase == "busy" else "waiting",
                "nextRun": "",
            }
            return dict(
                tasks=[task],
                note="离线果园",
                logs=[dict(level="INFO", text=line) for line in history],
                history=history[::-1],
            )

        return sdk.Group(
            {
                "farm": sdk.Console(
                    "演示果园",
                    read,
                    store.describe,
                    save,
                    device_label="模拟设备",
                    workspace=workspace,
                    preview=preview,
                )
            }
        )

    return sdk.GamePlugin("orchard", bind, demo)


def build(folder, conf):
    games = conf["games"]
    registry = Registry(folder / "plugins", v2=[g for g in games if g in ("alas", "apas")])
    plugins = {g: orchard(conf["account"]) if g == "orchard" else registry.load(g) for g in games}
    require(all(p.version_api in (2, 3) for p in plugins.values()), "节点仅支持 SDK v2 或 v3")
    config = conf.get("config")
    if config:
        args = SimpleNamespace(
            node=Path(config),
            repo=Path(conf["repo"]) if conf["repo"] else None,
            settings_dir=folder / "settings",
            manage_mumu=conf["mumu"],
            manager=conf["manager"],
            adb=conf["adb"],
            null_render=conf["null_render"],
            timeout=180,
            resume=[],
        )
        (folder / "settings").mkdir(exist_ok=True)
        node, homes = configured(args, plugins)
        require(
            node.journal.node == conf["name"] and node.policy.slots == conf["slots"],
            "本机节点标识或容量不一致",
        )
        host = Host(node, homes, registry=registry, plugins=plugins, settings=args.settings_dir)
        host.controls = ManagedControls(host, args.manage_mumu)
    else:
        bindings = []
        for game, plugin in plugins.items():
            for profile, driver in plugin.demo(time.time):
                require(profile.game == game, "插件注册了其他游戏的实例")
                bindings.append((profile, driver))
        policy = Policy(slots=conf["slots"], idle_release=4, prewarm=1, min_session=1, max_session=18)
        node = LocalAgent(Journal(folder / "queue", conf["name"]), policy, bindings)
        host = Host(node, demo=True, registry=registry, plugins=plugins, settings=folder)
    return host
