"""An ALAS subprocess and a MuMu worker on one node. All device commands are doubles."""

import copy
import json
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
from autoscript_host.server import create_app
from autoscript_host.service import Host, configured


@windows
@pytest.mark.parametrize("slots", [1, 2])
def test_managed_mix(tmp_path, fake_driver, slots, monkeypatch):
    # The APAS emulator double loads its retained cold-scene fixture relative to the checkout.
    monkeypatch.chdir(Path(mumu.__file__).resolve().parents[1])
    monkeypatch.syspath_prepend(str(Path(mumu.__file__).resolve().parents[1] / "tests"))
    from test_mumu import Emulator

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    vm = Emulator(tmp_path)
    vm.pid = 1990000000
    exists = psutil.pid_exists
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: vm.on if pid == vm.pid else exists(pid))
    monkeypatch.setattr(
        mumu_backend, "listeners", lambda port: {(vm.pid, "127.0.0.1")} if vm.on else set()
    )
    monkeypatch.setattr(
        mumu_backend, "process_identity", lambda *_: mumu_backend.Process(vm.pid, vm.born)
    )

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
    host = Host(node, homes)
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
            assert (
                c.get("/alas/api/state/0", headers={"x-alas-client": "1"}).json()["view"]["queue"][
                    "used"
                ]
                == 1
            )
            home = c.get("/apas/api/state/0", headers={"x-console-client": "1"}).json()
            assert home["view"]["payload"]["runtime"]["goal"] == "foreground"
            assert home["nodes"][0]["used"] == 1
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
