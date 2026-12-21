"""Run against isolated, patched clients only. Never starts an emulator or a game."""

import os
import time
from pathlib import Path

from alas_headless.agent.model import Observation as AlasObservation
from alas_headless.agent.node import LocalAgent
from alas_headless.runtime_command import RuntimeCommandExecutor as AlasExecutor
from apas.demo import mixed
from apas.preferences import configure
from autoscript.agent.demo import Clock, example
from autoscript.agent.model import Observation, Policy, Profile
from autoscript.agent.node import LocalAgent as ApasAgent
from autoscript.agent.state import Journal
from autoscript.hub import ConsoleHub
from autoscript.runtime_command import RuntimeCommandExecutor as ApasExecutor
from tests.test_agent_alas import fake_driver as fake_driver  # noqa: PLC0414
from tests.test_operator_console import instance as instance  # noqa: PLC0414
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414
from tests.test_operator_console import windows

import autoscript_core


def test_one_class_identity():
    assert Path(autoscript_core.__file__).resolve().is_relative_to(Path(os.environ["CORE_LIB"]))
    assert LocalAgent is ApasAgent is autoscript_core.LocalAgent
    assert Observation is AlasObservation is autoscript_core.Observation
    assert ApasExecutor is AlasExecutor


def test_read_original_alas_journal():
    node = example(Path(os.environ["OLD_JOURNAL"]))
    with node.open():
        assert node.records["C"].phase == "paused"
        assert node.records["A"].token == os.environ["OLD_TOKEN"]
        assert node.used == 1


@windows
def test_alas_worker_then_apas_inspections(tmp_path, fake_driver):
    clock = Clock(int(time.time()))
    instances, sample = mixed(tmp_path / "demo", clock=clock)
    home = sample.drivers["A"]
    entries = [
        (Profile("C", "alas", "ship", "queued", priority=70, enabled=True), fake_driver),
        (sample.profiles["A"], home),
    ]
    policy = Policy(slots=1, min_session=0, idle_release=30, prewarm=5)
    node = LocalAgent(Journal(tmp_path / "shared", "shared"), policy, entries, clock=clock)
    hub = configure(ConsoleHub([instances[0], instances[2]], node=node, demo=True))
    with node.open():
        node.tick()
        assert node.records["C"].phase == "starting"
        child = fake_driver._process
        try:
            assert not home.starts
            until = time.monotonic() + 10
            while time.monotonic() < until and not home.starts:
                node.tick()
                assert node.used <= 1
                time.sleep(0.05)
            assert home.starts and child.poll() == 0
            assert node.records["C"].phase == "sleeping"
            for _ in range(15):
                clock.now += 1
                node.tick()
                assert node.used <= 1
            assert len(hub.read(0)["view"]["schedule"]["history"]) >= 3
            assert node.records["A"].phase == "sleeping" and node.used == 0
        finally:
            if child.poll() is None:
                child.wait(timeout=15)
