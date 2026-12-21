"""Single listener, independent credentials and two native terminal clients."""

import asyncio
import json
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
import uvicorn
from alas_headless.console.client import Client
from apas.demo import mixed
from fastapi.testclient import TestClient
from textual.widgets import DataTable

from autoscript_core import AgentError
from autoscript_core.agent.demo import Clock
from autoscript_host.plugins import Registry
from autoscript_host.server import create_app
from autoscript_host.service import Host, serve_host
from autoscript_host.terminal import Dashboard, detail, overview


def test_observe_both_without_ownership(tmp_path):
    from alas_headless.console.service import ManagedInstance
    from apas.demo import sample_farm

    path = tmp_path / "farm.json"
    path.write_text(json.dumps(sample_farm(1800000000)), encoding="utf-8")
    args = SimpleNamespace(
        demo=False,
        observe=True,
        file=path,
        serial=None,
        adb="unused",
        plugins_dir=tmp_path / "plugins",
        ships=[ManagedInstance("未启用", tmp_path / "missing")],
    )
    with (
        serve_host(args) as host,
        TestClient(create_app(host, 25570, api_only=True), base_url="http://127.0.0.1:25570") as c,
    ):
        headers = {"x-alas-client": "1"}
        data = c.get("/api/overview", headers=headers).json()
        assert data["observe"] and data["slots"] is None
        assert [row["game"] for row in data["profiles"]] == ["alas", "apas"]
        assert data["profiles"][0]["phase"] == "blocked"
        assert not c.get("/alas/api/state/0", headers=headers).json()["view"]["can_start"]
        assert (
            len(
                c.get("/apas/api/state/0", headers={"x-console-client": "1"}).json()["view"]["payload"][
                    "farm"
                ]["plots"]
            )
            == 24
        )
        assert c.post("/api/demo", headers=headers, json={}).status_code == 403
        assert list(tmp_path.iterdir()) == [path]


@contextmanager
def demo_server(plugins_dir=None, *, sdk_v2=()):
    with (
        TemporaryDirectory() as empty,
        socket.socket() as sock,
        serve_host(
            SimpleNamespace(
                demo=True,
                slots=1,
                plugins_dir=plugins_dir or Path(empty),
                manage_plugins=True,
                sdk_v2=sdk_v2,
            )
        ) as host,
    ):
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(host, port),
                host="127.0.0.1",
                port=port,
                ws="websockets-sansio",
                access_log=False,
                log_level="warning",
            )
        )
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started:
                assert worker.is_alive() and time.monotonic() < deadline
                time.sleep(0.03)
            yield port
        finally:
            server.should_exit = True
            worker.join(8)
            assert not worker.is_alive()


def test_shared_permissions_and_capacity(tmp_path):
    clock = Clock()
    views, node = mixed(tmp_path, clock=clock)
    host = Host(node, views[:2], demo=True, registry=Registry(tmp_path / "plugins"))
    app = create_app(host, 25570, api_only=True)
    a, p = {"X-ALAS-Client": "1"}, {"X-Console-Client": "1"}
    with node.open(), TestClient(app, base_url="http://127.0.0.1:25570") as c:
        node.tick()
        for route, headers in (
            ("/alas/api/bootstrap", p),
            ("/apas/api/bootstrap", a),
            ("/api/overview", {}),
        ):
            assert c.get(route, headers=headers).status_code == 403
        assert c.get("/api/overview", headers={**a, "origin": "http://wrong"}).status_code == 403
        aa = c.get("/alas/api/bootstrap", headers=a).json()
        pp = c.get("/apas/api/bootstrap", headers=p).json()
        info = c.get("/api/overview", headers=a).json()
        assert info["devices"] == {"A": "MuMu 01", "B": "MuMu 02", "C": "Redroid 01"}
        assert info["policy"]["max_session"] == node.policy.max_session
        assert len({aa["session"], pp["session"], info["session"]}) == 3
        assert (
            c.post(
                "/alas/api/action/0", headers={**a, "x-alas-session": pp["session"]}, json={}
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/apas/api/settings/0", headers={**p, "x-console-session": aa["session"]}, json={}
            ).status_code
            == 403
        )
        assert c.post("/apas/api/action/0", headers=p, json={}).status_code == 404
        assert not any(s in json.dumps(info) for s in ("mumu1", node.records["A"].token, "account"))
        command = {
            "id": "C",
            "action": "pause",
            "revision": info["profiles"][2]["revision"],
            "confirmed": True,
        }
        hdr = {**a, "x-alas-session": info["session"]}
        assert c.post("/api/demo", headers=a, json=command).status_code == 403
        for changes in [{"confirmed": 1}, {"id": "A"}, {"cmd": "boot"}, {"action": "launch"}]:
            assert c.post("/api/demo", headers=hdr, json={**command, **changes}).status_code in {
                409,
                422,
            }
        assert c.post("/api/demo", headers=hdr, json=command).status_code == 200
        assert c.post("/api/demo", headers=hdr, json=command).status_code == 409
        assert c.get("/alas/api/state/0", headers=a).json()["view"]["report"]["state"] == "paused"
        assert c.get("/apas/api/state/0", headers=p).json()["nodes"][0]["used"] == 1
        host.demo = False
        assert c.post("/api/demo", headers=hdr, json=command).status_code == 403
        with pytest.raises(AgentError):
            host.demo_action("C", "resume", node.records["C"].revision)


def test_native_terminal_drilldown():
    async def run(port):
        client = Client(port)
        app = Dashboard(client)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause(0.35)
            table = app.query_one(DataTable)
            assert table.row_count == 3
            table.move_cursor(row=2)
            await pilot.press("x", "y")
            await pilot.pause(0.4)
            assert overview(client)["profiles"][2]["phase"] == "paused"
            await pilot.press("s", "y")
            await pilot.pause(0.4)
            assert overview(client)["profiles"][2]["phase"] == "queued"
            await pilot.press("enter")
        assert app.return_value[1]["game"] == "alas"
        for i in (0, 2):
            row = overview(client)["profiles"][i]
            native = detail(port, row)
            async with native.run_test(size=(110, 34)) as pilot:
                await pilot.pause(0.65)
                if i == 0:
                    assert native.packet["view"]["game"] == "apas"
                    assert native.query_one(DataTable).row_count == 24
                else:
                    assert native.view.queue["game"] == "alas"
                await pilot.press("q")

    with demo_server() as port:
        asyncio.run(run(port))
