"""Host workflows using a synthetic v2 plugin. Opt in to both client checkouts separately."""

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_host import demo_server
from textual.widgets import Input

from autoscript_core import AgentError
from autoscript_host.dialogs import InfoScreen
from autoscript_host.forms import ConfigModal
from autoscript_host.panels import Workbench, page_lines
from autoscript_host.plugins import Registry
from autoscript_host.service import serve_host
from autoscript_host.terminal import Client, overview


def test_workspace_terminal(tmp_path):
    registry = Registry(tmp_path)
    for game in ("apas", "alas"):
        registry.update("disable", game)
    registry.update("install", Path(__file__).resolve().parents[1] / "examples/orchard_v2")
    registry.update("enable", "orchard2")

    async def exercise(port):
        client = Client(port)
        row = overview(client)["profiles"][0]
        app = Workbench(client, row, editable=True, sdk_v2=True)
        doc = client.request(app.path + "settings")
        async with app.run_test(size=(112, 36)) as pilot:
            await pilot.press("p")
            assert app.page == "page/orchard"
            assert "苹果" in "\n".join(page_lines(app.pages[0]))
            await pilot.press("e")
            await pilot.pause()
            assert isinstance(app.screen, ConfigModal)
            app.screen.query_one(Input).value = "7"
            await pilot.press("f6")
            await pilot.pause()
            assert isinstance(app.screen, InfoScreen)
            assert "剩余    2" in app.screen.body
            assert client.request(app.path + "settings") == doc
            await pilot.press("escape")
            assert app.screen.query_one(Input).value == "7"
            client.request(
                "settings",
                {
                    "id": row["id"],
                    "confirmed": True,
                    "revision": doc["revision"],
                    "changes": [{"path": "Check.Plan.Amount", "value": 1}],
                },
            )
            await pilot.press("ctrl+s", "y")
            await pilot.pause()
            assert isinstance(app.screen, ConfigModal)
            assert app.screen.query_one(Input).value == "7"
            await pilot.press("escape", "escape", "q")

    with demo_server(tmp_path) as port:
        asyncio.run(exercise(port))


@pytest.mark.skipif(os.getenv("ASC_UI_V2") != "1", reason="needs both client v2 modules")
def test_observer_workspaces(tmp_path):
    from alas_headless.console.service import ManagedInstance
    from apas.demo import sample_farm

    snapshot = tmp_path / "sample.json"
    snapshot.write_text(json.dumps(sample_farm(1800000000)), encoding="utf-8")
    args = SimpleNamespace(
        demo=False,
        observe=True,
        ships=[ManagedInstance("未启用", tmp_path / "missing")],
        file=snapshot,
        serial=None,
        adb="unused",
        sdk_v2=("alas", "apas"),
        plugins_dir=tmp_path / "registry",
    )
    with serve_host(args) as host:
        assert host.node is None
        for key, console in host.consoles.items():
            assert console.control is None and console.save is None
            packet = host.instance(key, "workspace")
            doc = host.instance(key, "settings")
            assert not doc["writable"] and not any(a["enabled"] for a in packet["actions"])
            with pytest.raises(AgentError):
                host.save(key, doc.get("revision", ""), [])
            if key.startswith("apas"):
                assert packet["preview"]
                result = host.preview(
                    key, doc["revision"], [{"path": "HomeProduction.Joint.Hours", "value": "4"}]
                )
                assert result["id"] == "planner"
                assert host.instance(key, "settings") == doc
            else:
                assert any(page["status"] == "unavailable" for page in packet["pages"])


@pytest.mark.skipif(os.getenv("ASC_UI_V2") != "1", reason="needs both client v2 modules")
@pytest.mark.parametrize("selected", [("alas",), ("apas",), ("alas", "apas")])
def test_dual_sdk_versions(tmp_path, selected):
    with demo_server(tmp_path, sdk_v2=selected) as port:
        client = Client(port)
        packet = overview(client)
        assert packet["plugin_api"] == {name: 2 if name in selected else 1 for name in ("alas", "apas")}
        assert packet["demo"] and packet["used"] <= packet["slots"] == 1
        for row in packet["profiles"]:
            path = "instance/" + row["id"] + "/"
            assert client.request(path + "state")["tasks"]
            if row["game"] in selected:
                assert row["game"] not in packet["native"]
                data = client.request(path + "workspace")
                assert data["resources"] and data["pages"]
                assert not any(a["enabled"] for a in data["actions"])
                if data["preview"]:
                    original = client.request(path + "settings")
                    result = client.request(
                        "preview",
                        {
                            "id": row["id"],
                            "revision": original["revision"],
                            "changes": [],
                            "confirmed": True,
                        },
                    )
                    assert result["id"] == "planner"
                    assert client.request(path + "settings") == original
            else:
                assert row["game"] in packet["native"]
