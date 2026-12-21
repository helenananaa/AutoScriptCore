"""Offline acceptance test. ASC_V2_GAME=alas or apas selects only that adapter."""

import importlib.util
import json
import os
import socket
from pathlib import Path

from autoscript_core import Journal, LocalAgent
from autoscript_core.agent.demo import Clock
from autoscript_core.agent.model import Policy
from autoscript_host.plugins import Registry
from autoscript_host.sdk_v2 import GamePlugin, validate_changes
from autoscript_host.service import Host

REQUIRED = {
    "alas": {"budgets", "records", "instance"},
    "apas": {"home", "inventory", "planner", "device"},
    "orchard2": {"orchard"},
}


def test_plugin_v2_contract(tmp_path, monkeypatch):
    connections = []

    def offline(*args, **kwargs):
        connections.append(True)
        raise AssertionError("插件演示与契约验收必须离线")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr(socket.socket, "connect_ex", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    game = os.environ.get("ASC_V2_GAME", "orchard2")
    assert game in REQUIRED
    registry = Registry(tmp_path / "extensions", v2=() if game == "orchard2" else (game,))
    if game == "orchard2":
        registry.update("install", Path(__file__).resolve().parents[1] / "examples/orchard_v2")
        registry.update("enable", game)
    if game != "orchard2" and os.environ.get("ASC_V2_SOURCE"):
        module = registry.entries[game]["module"]
        target = Path(os.environ["ASC_V2_SOURCE"]) / (module.replace(".", "/") + ".py")
        spec = importlib.util.find_spec(module)
        assert spec and Path(spec.origin).resolve() == target.resolve(), f"检查插件来源 {target}"
    plugin = registry.load(game)
    assert isinstance(plugin, GamePlugin) and plugin.version_api == 2 and plugin.id == game
    clock = Clock()
    bindings = plugin.demo(clock)
    assert bindings and all(p.game == game for p, _ in bindings)
    node = LocalAgent(Journal(tmp_path / "state", "acceptance"), Policy(slots=1), bindings, clock=clock)
    host = Host(node, demo=True, plugins={game: plugin}, registry=registry)
    assert host.groups[game].native_server is None and plugin.terminal is None
    with node.open():
        node.tick()
        assert node.used <= 1
        for key, console in host.consoles.items():
            assert console.device_label
            state = host.instance(key, "state")
            settings = host.instance(key, "settings")
            packet = host.instance(key, "workspace")
            assert packet["api"] == 2 and packet["resources"]
            assert any(r["status"] == "ok" for r in packet["resources"])
            assert any(p["status"] == "ok" for p in packet["pages"])
            assert REQUIRED[game] <= {page["id"] for page in packet["pages"]}
            assert type(settings["writable"]) is bool and settings["revision"]
            assert all(type(line["text"]) is str and type(line["level"]) is str for line in state["logs"])
            assert all(type(text) is str for text in state["history"])
            panels = settings["panels"]
            assert panels and all(
                p["category"] and p["title"] and p["name"] and p["groups"] for p in panels
            )
            assert len({p["name"] for p in panels}) == len(panels)
            names = {p["name"] for p in panels}
            assert state["tasks"]
            for task in state["tasks"]:
                assert task["title"] and task["name"] in names and type(task["nextRun"]) is str
                assert type(task["enabled"]) is bool and task["state"]
            fields = [i for p in panels for g in p["groups"] for i in g["items"]]
            assert fields and len({f["path"] for f in fields}) == len(fields)
            for item in fields:
                assert item["title"] and type(item["editable"]) is bool
                if item["editable"]:
                    validate_changes(
                        {**settings, "writable": True},
                        settings["revision"],
                        [{"path": item["path"], "value": item["value"]}],
                    )
            assert all(not a["enabled"] for a in packet["actions"])
            if game == "alas":
                assert {a["id"] for a in packet["actions"]} == {"pause", "resume"}
            if game == "apas":
                assert not packet["actions"] and packet["preview"]
                assert {"AutoFarm", "HomeProduction"} <= names
                pages = {p["id"]: p for p in packet["pages"]}
                for page_id, kind in (("home", "grid"), ("inventory", "table")):
                    assert any(c["kind"] == kind for c in pages[page_id]["components"])
            if packet["preview"]:
                before = node.status()
                preview = host.preview(key, settings["revision"], [])
                assert preview["id"] and node.status() == before
                assert host.instance(key, "settings") == settings
                if game == "apas":
                    assert preview["id"] == "planner"
                    hours = next(f for f in fields if f["path"] == "HomeProduction.Joint.Hours")
                    other = next(k for k, _ in hours["options"] if k != hours["value"])
                    draft = [{"path": hours["path"], "value": other}]
                    assert host.preview(key, settings["revision"], draft)["id"] == "planner"
                    assert host.instance(key, "settings") == settings and node.status() == before
            json.dumps([state, settings, packet], allow_nan=False)
        for _ in range(8):
            clock.now += 1
            node.tick()
            assert node.used <= 1
    assert not connections
