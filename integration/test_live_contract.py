"""An ALAS subprocess and a MuMu worker on one node. All device commands are doubles."""

import copy
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from apas import mumu, mumu_backend
from fastapi.testclient import TestClient
from tests.test_agent_alas import fake_driver as fake_driver  # noqa: PLC0414
from tests.test_operator_console import instance as instance  # noqa: PLC0414
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414
from tests.test_operator_console import windows

from autoscript_core import AgentError
from autoscript_host.control import ManagedControls
from autoscript_host.plugins import Registry
from autoscript_host.server import create_app
from autoscript_host.service import Host, configured


@windows
@pytest.mark.parametrize("slots", [1, 2])
@pytest.mark.parametrize("dual", [False, True] if os.getenv("ASC_UI_V2") == "1" else [False])
def test_managed_mix(tmp_path, fake_driver, slots, monkeypatch, dual):
    # The APAS emulator double loads its retained cold-scene fixture relative to the checkout.
    monkeypatch.chdir(Path(mumu.__file__).resolve().parents[1])
    monkeypatch.syspath_prepend(str(Path(mumu.__file__).resolve().parents[1] / "tests"))
    from test_mumu import Emulator

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    vm = Emulator(tmp_path)
    vm.pid = 1990000000
    exists = psutil.pid_exists
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: vm.on if pid == vm.pid else exists(pid))
    monkeypatch.setattr(mumu_backend, "listeners", lambda port: {(vm.pid, "127.0.0.1")} if vm.on else set())
    monkeypatch.setattr(mumu_backend, "process_identity", lambda *_: mumu_backend.Process(vm.pid, vm.born))

    def build(args, index):
        assert args.manage and index == 3
        b = copy.copy(vm)
        b.run = vm.run
        return mumu.MuMuDriver(b, tmp_path / "mumu", manage=True, goal="foreground")

    monkeypatch.setattr(mumu, "build", build)
    config = tmp_path / "local.json"
    config.write_text(
        json.dumps(
            {
                "schema": "alas-headless.node/v1",
                "node": "pc",
                "policy": {"slots": slots, "min_session": 0, "prewarm": 5, "idle_release": 60},
                "profiles": [
                    {
                        "id": "ship",
                        "game": "alas",
                        "account": "private-ship",
                        "enabled": True,
                        "priority": 80,
                        "options": {"bundle": str(fake_driver.bundle.directory)},
                    },
                    {
                        "id": "mumu-3",
                        "game": "apas",
                        "account": "private-home",
                        "enabled": True,
                        "options": {"index": 3},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    args = SimpleNamespace(
        node=config,
        sdk_v2=("alas", "apas") if dual else (),
        repo=fake_driver.instance.repo,
        settings_dir=None,
        manage_mumu=[],
        manager="unused",
        adb="unused",
        timeout=180,
        null_render=False,
        resume=[],
    )
    with pytest.raises(AgentError):
        configured(args)
    args.manage_mumu = [3]
    node, homes = configured(args)
    host = Host(node, homes, registry=Registry(tmp_path / "plugins", v2=args.sdk_v2))
    if dual:
        host.controls = ManagedControls(host, args.manage_mumu)
    slot = node.drivers["mumu-3"]
    with (
        node.open(),
        TestClient(create_app(host, 25570, api_only=True), base_url="http://127.0.0.1:25570") as c,
    ):
        node.tick()
        child = node.drivers["ship"]._process
        try:
            assert node.used == slots
            if slots == 1:
                assert not vm.mutations() and slot.driver.worker is None
            until = time.monotonic() + 10
            while time.monotonic() < until:
                node.tick()
                assert not slot.driver.failure, slot.driver.failure
                assert not any(r.phase in {"failed", "blocked"} for r in node.records.values()), (
                    node.status()
                )
                if slot.driver.worker and slots == 1:
                    assert child.poll() == 0
                if slot.driver.ready and node.records["ship"].phase == "sleeping":
                    break
                time.sleep(0.05)
            assert slot.driver.ready and node.records["ship"].phase == "sleeping"
            assert vm.on and node.used == 1
            view = c.get("/api/overview", headers={"x-alas-client": "1"}).json()
            assert "private-" not in json.dumps(view)
            assert not view["demo"] and len(view["profiles"]) == 2
            assert (
                c.post(
                    "/api/demo",
                    headers={"x-alas-client": "1", "x-alas-session": view["session"]},
                    json={},
                ).status_code
                == 403
            )
            if dual:
                assert view["native"] == {} and view["plugin_api"] == {"alas": 2, "apas": 2}
                for key in ("ship", "mumu-3"):
                    response = c.get(f"/api/instance/{key}/workspace", headers={"x-alas-client": "1"})
                    assert response.status_code == 200, response.text
                    assert "private-" not in response.text
                    workspace = response.json()
                    assert workspace["api"] == 2
                    if key == "ship":
                        assert {action["id"] for action in workspace["actions"]} == {"pause", "resume"}
                    else:
                        assert not workspace["actions"]
                        assert (
                            next(p for p in workspace["pages"] if p["id"] == "home")["status"]
                            == "unavailable"
                        )
                assert all(r.get("queue_control") for r in view["profiles"])
                headers = {"x-alas-client": "1", "x-alas-session": view["session"]}
                for key in ("ship", "mumu-3"):
                    review = c.get(f"/api/instance/{key}/control", headers=headers)
                    assert review.status_code == 200, review.text
                    command = review.json()
                    assert command.pop("confirmation") and command["action"] == "pause"
                    command["confirmed"] = True
                    assert (
                        c.post("/api/control", json=command, headers={"x-alas-client": "1"}).status_code
                        == 403
                    )
                    assert (
                        c.post(
                            "/api/control", json={**command, "confirmed": False}, headers=headers
                        ).status_code
                        == 422
                    )
                    for invalid in (
                        {"action": "resume"},
                        {"revision": "stale"},
                        {"command": "start"},
                        {"id": "missing"},
                    ):
                        assert (
                            c.post("/api/control", json={**command, **invalid}, headers=headers).status_code
                            == 409
                        )
                    reply = c.post("/api/control", json=command, headers=headers)
                    assert reply.status_code == 200, reply.text
                    assert c.post("/api/control", json=command, headers=headers).status_code == 409
                assert node.records["ship"].phase == "paused"
                assert node.records["mumu-3"].phase == "draining"
            else:
                assert (
                    c.get("/alas/api/state/0", headers={"x-alas-client": "1"}).json()["view"]["queue"][
                        "used"
                    ]
                    == 1
                )
                home = c.get("/apas/api/state/0", headers={"x-console-client": "1"}).json()
                assert home["view"]["payload"]["runtime"]["goal"] == "foreground"
                assert "nodes" not in home and view["used"] == 1
            if dual:
                slot.driver.worker.join(4)
                node.tick()
                assert not vm.on and node.used == 0
                for key in ("ship", "mumu-3"):
                    review = c.get(f"/api/instance/{key}/control", headers=headers)
                    assert review.status_code == 200, review.text
                    command = review.json()
                    assert command.pop("confirmation") and command["action"] == "resume"
                    reply = c.post("/api/control", json={**command, "confirmed": True}, headers=headers)
                    assert reply.status_code == 200, reply.text
                    assert node.records[key].phase == "queued"
                    node.pause(key)
            node.shutdown()
            slot.driver.worker.join(4)
            node.tick()
            assert node.used == 0 and not vm.on
        finally:
            slot.driver.cancel.set()
            if slot.driver.worker:
                slot.driver.worker.join(5)
            if child.poll() is None:
                child.wait(timeout=15)
