"""Cross-client, lifecycle and local-install checks with no game process."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_host import demo_server
from textual.widgets import Input, Switch

from autoscript_core import AgentError
from autoscript_host.forms import ConfigModal
from autoscript_host.panels import Workbench
from autoscript_host.plugins import Registry, main
from autoscript_host.server import create_app
from autoscript_host.service import serve_host
from autoscript_host.terminal import Client, overview

SAMPLE = Path(__file__).resolve().parents[1] / "examples/orchard"
HEADERS = {"x-alas-client": "1"}
URL = "http://127.0.0.1:25570"


def demo(tmp_path, manage=True):
    return SimpleNamespace(demo=True, slots=1, plugins_dir=tmp_path, manage_plugins=manage)


def test_install_offline_two_builtins_disabled(tmp_path):
    path = tmp_path / "registry"

    def cli(*args):
        assert main(["--plugins-dir", str(path), *args]) == 0

    cli("install", str(SAMPLE))
    with pytest.raises(AgentError):
        Registry(path).load("orchard")
    cli("enable", "orchard")
    with serve_host(demo(path)) as host:
        assert list(host.consoles) == ["A", "B", "C", "orchard-1"]
        assert host.node.used <= 1
    for key in ("alas", "apas"):
        cli("disable", key)
    with serve_host(demo(path)) as host:
        assert list(host.consoles) == ["orchard-1"]
        assert host.node.used == 1
        with TestClient(create_app(host, 25570), base_url=URL, headers=HEADERS) as c:
            assert c.get("/alas/api/bootstrap").status_code == 404
            assert c.get("/console.html").status_code == 200
            settings = c.get("/api/instance/orchard-1/settings").json()
            headers = {"x-alas-session": host.session}
            command = {
                "id": "orchard-1",
                "revision": settings["revision"],
                "confirmed": True,
                "changes": [{"path": "Check.Display.Low", "value": 9}],
            }
            for val in (True, "9", -1, 101, 2.5, None):
                bad = {**command, "changes": [{"path": "Check.Display.Low", "value": val}]}
                assert c.post("/api/settings", json=bad, headers=headers).status_code == 409
            assert c.post("/api/settings", json=command, headers=headers).status_code == 200
            assert c.get("/api/instance/orchard-1/state").json()["metrics"][-1][1] == "偏低"
    cli("disable", "orchard")
    with serve_host(demo(path)) as host:
        assert not host.public()["profiles"]
    cli("enable", "alas")
    with serve_host(demo(path)) as host:
        assert list(host.consoles) == ["C"]


def test_manifest_checks_and_snapshot(tmp_path):
    reg = Registry(tmp_path / "installed")
    manifest = json.loads((SAMPLE / "plugin.json").read_text())
    file = tmp_path / "plugin.json"
    script = tmp_path / "plugin.py"
    script.write_text("raise RuntimeError()", encoding="utf8")
    for patch in [
        {"api": 2},
        {"api": True},
        {"version": "latest"},
        {"id": "../xx"},
        {"id": "alas"},
        {"module": "bad"},
        {"id": "api"},
    ]:
        file.write_text(json.dumps({**manifest, **patch}))
        with pytest.raises(AgentError):
            reg.update("install", tmp_path)
        assert not reg.path.exists()
    file.write_text(json.dumps(manifest))
    script.write_bytes((SAMPLE / "plugin.py").read_bytes())
    reg.update("install", tmp_path)
    with pytest.raises(AgentError):
        reg.update("install", tmp_path)
    script.write_text("raise RuntimeError()")
    reg.update("enable", "orchard")
    assert reg.load("orchard").id == "orchard"
    next(reg.root.glob("*.py")).write_text("raise RuntimeError()")
    with pytest.raises(AgentError, match="校验"):
        reg.load("orchard")


def test_staged_management(tmp_path):
    for manage in (False, True):
        with (
            serve_host(demo(tmp_path, manage)) as host,
            TestClient(create_app(host, 25570), base_url=URL, headers=HEADERS) as c,
        ):
            headers = {"x-alas-session": host.session}
            doc = c.get("/api/plugins").json()
            cmd = {"id": "apas", "confirmed": True, "action": "disable", "revision": doc["revision"]}
            assert c.post("/api/plugins", json=cmd).status_code == 403
            result = c.post("/api/plugins", json=cmd, headers=headers)
            assert result.status_code == (200 if manage else 403)
            assert len(host.consoles) == 3
            if manage:
                assert c.post("/api/plugins", json=cmd, headers=headers).status_code == 409
                assert (
                    c.post("/api/plugins", json={**cmd, "action": "install"}, headers=headers).status_code
                    == 409
                )
    with serve_host(demo(tmp_path)) as host:
        assert list(host.consoles) == ["C"]


@pytest.mark.parametrize("key", ["A", "C"])
def test_confirmed_native_save_and_conflict(tmp_path, key):
    with (
        serve_host(demo(tmp_path)) as host,
        TestClient(create_app(host, 25570, api_only=True), base_url=URL, headers=HEADERS) as c,
    ):

        def get():
            return c.get(f"/api/instance/{key}/settings").json()

        if key == "C":
            assert not get()["writable"]
            host.node.pause(key)
            host.hubs["alas"].at(0).state(-1)
            # Original ALAS hub has a short state cache after a queue change.
            import time

            time.sleep(0.7)
        doc = get()
        assert doc["writable"]
        field = next(
            i
            for p in doc["panels"]
            for g in p["groups"]
            for i in g["items"]
            if i["editable"] and i["type"] == "checkbox"
        )
        patch = {"path": field["path"], "value": not field["value"]}
        cmd = {"id": key, "confirmed": True, "revision": doc["revision"], "changes": [patch]}
        headers = {"x-alas-session": host.session}
        assert c.post("/api/settings", json=cmd).status_code == 403
        assert c.post("/api/settings", json={**cmd, "confirmed": 1}, headers=headers).status_code == 422
        for bad in [[patch, patch], [{"path": "Unknown", "value": True}], [{**patch, "value": 1}]]:
            assert c.post("/api/settings", json={**cmd, "changes": bad}, headers=headers).status_code == 409
        assert c.post("/api/settings", json=cmd, headers=headers).status_code == 200
        assert c.post("/api/settings", json=cmd, headers=headers).status_code == 409
        updated = {i["path"]: i["value"] for p in get()["panels"] for g in p["groups"] for i in g["items"]}
        assert updated[field["path"]] == patch["value"]


def test_shared_tui_edits_web_settings(tmp_path):
    async def exercise(port):
        client = Client(port)
        rows = overview(client)["profiles"]
        for row in (rows[0], rows[2], rows[3]):
            app = Workbench(client, row, editable=True)
            async with app.run_test(size=(112, 36)) as pilot:
                await pilot.press("2", "3", "1", "e")
                await pilot.pause(0.2)
                assert isinstance(app.screen, ConfigModal)
                if row["game"] == "alas":
                    assert not app.screen.document.writable
                    await pilot.press("escape")
                else:
                    if row["game"] == "apas":
                        app.screen.query_one(Switch).value = False
                    else:
                        inputs = list(app.screen.query(Input))
                        inputs[0].value = "共享测试"
                        inputs[1].value = "10"
                    await pilot.press("ctrl+s", "y")
                    await pilot.pause(0.3)
                    state = client.request(f"instance/{row['id']}/state")
                    if row["game"] == "apas":
                        assert len(state["tiles"]["rows"]) == 18
                    else:
                        assert state["metrics"][0][1] == "共享测试"
                        assert state["metrics"][-1][1] == "偏低"
                await pilot.press("q")

    registry = Registry(tmp_path)
    registry.update("install", SAMPLE)
    registry.update("enable", "orchard")
    with demo_server(tmp_path) as port:
        asyncio.run(exercise(port))
