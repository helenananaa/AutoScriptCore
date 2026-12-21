"""Pure host capacity tests. No game runtime, network or real device."""

import json
from dataclasses import replace

import pytest

from autoscript_core.agent.demo import Clock, ExampleGame, timeline
from autoscript_core.agent.model import (
    AgentError,
    Observation,
    Policy,
    Profile,
    StartRefused,
)
from autoscript_core.agent.node import LocalAgent
from autoscript_core.agent.state import Journal


class Driver(ExampleGame):
    def __init__(self, name, clock):
        super().__init__(name, clock)
        self.observation = Observation("busy")
        self.requests = []
        self.error = None
        self.on_start = None

    def start(self, token):
        if self.on_start:
            self.on_start(token)
        if self.error:
            raise self.error
        super().start(token)

    def request_yield(self, token, reason):
        assert token == self.token
        self.requests.append(reason)

    def observe(self, token):
        assert token == self.token
        if self.observation.phase in ("released", "failed"):
            self.token = None
        return self.observation


def make(tmp_path, names="AB", *, modes=None, priorities=None, node="host", **policy):
    clock = Clock()
    bindings = [
        (
            Profile(
                k,
                "example",
                "key-" + k,
                (modes or {}).get(k, "elastic"),
                (priorities or {}).get(k, 50),
                enabled=True,
            ),
            Driver(k, clock),
        )
        for k in names
    ]
    return LocalAgent(Journal(tmp_path, node), Policy(**policy), bindings, clock=clock)


def step(agent, seconds=0):
    agent.clock.now += seconds
    agent.tick()
    view = agent.status()
    assert view["used"] <= view["slots"]
    return {p["id"]: p["phase"] for p in view["profiles"]}


def test_single_slot_release_wait_and_prewarm(tmp_path):
    with make(tmp_path).open() as node:
        a, b = node.drivers.values()
        now = node.clock()
        assert step(node) == {"A": "starting", "B": "queued"}
        a.observation = Observation("idle", now + 900, "v1")
        assert step(node, 119)["A"] == "idle"
        assert step(node, 1) == {"A": "draining", "B": "queued"}
        assert a.requests == ["idle"] and not b.starts
        assert step(node, 301) == {"A": "blocked", "B": "queued"}
        assert node.used == 1
        a.observation = Observation("released", now + 900, "v1")
        assert step(node) == {"A": "sleeping", "B": "starting"}
        node.pause("B")
        b.observation = Observation("released")
        assert step(node, 418) == {"A": "sleeping", "B": "paused"}
        assert node.used == 0
        assert step(node, 1)["A"] == "starting"
        assert a.starts == [now, now + 840]


def test_resume_while_busy_and_config_change_while_sleeping(tmp_path):
    n = make(tmp_path, "A")
    with n.open():
        step(n)
        a = n.drivers["A"]
        token = a.token
        a.observation = Observation("idle", n.clock() + 7200, "v1")
        with pytest.raises(AgentError):
            n.wake("A")
    with n.open():
        assert step(n, 120)["A"] == "draining"
        assert n.records["A"].token == token and len(a.starts) == 1
        a.observation = Observation("released", n.clock() + 7080, "v1")
        assert step(n, 1)["A"] == "sleeping"
    with n.open():
        assert step(n, 1)["A"] == "sleeping"
        a.config = "v2"
        assert step(n, 1)["A"] == "starting"
        assert a.token != token and len(a.starts) == 2


def test_queued_hands_off_short_wait_elastic_stays(tmp_path):
    with make(tmp_path, "ABC", slots=2, modes={"B": "queued"}).open() as n:
        step(n)
        a, b, c = n.drivers.values()
        a.observation = b.observation = Observation("idle", n.clock() + 310, "v1")
        assert step(n, 120) == {"A": "idle", "B": "draining", "C": "queued"}
        assert b.requests == ["idle"] and not a.requests
        b.observation = Observation("released", n.clock() + 190, "v1")
        assert step(n, 1) == {"A": "idle", "B": "sleeping", "C": "starting"}
        assert len(c.starts) == 1


def test_resident_never_rotates_but_obeys_cutoff(tmp_path):
    with make(tmp_path, "ABC", slots=2, modes={"C": "resident"}).open() as node:
        a, b, c = node.drivers.values()
        c.stop_at = node.clock() + 1900
        assert step(node) == {"A": "starting", "B": "queued", "C": "starting"}
        c.observation = Observation("idle", node.clock() + 9999, "v1")
        assert step(node, 1801) == {"A": "draining", "B": "queued", "C": "idle"}
        assert a.requests == ["turn"] and not c.requests
        assert step(node, 99)["C"] == "draining"
        assert c.requests == ["cutoff"]
        c.observation = Observation("released", node.clock() + 500, "v1")
        assert step(node)["C"] == "paused" and b.starts


def test_min_session_urgent_deadline_and_no_double_eviction(tmp_path):
    with make(tmp_path, "ABC", slots=2).open() as n:
        step(n)
        a, b, _ = n.drivers.values()
        n.wake("C", deadline=n.clock() + 181)
        assert step(n, 120) == {"A": "busy", "B": "busy", "C": "queued"}
        assert step(n, 1) == {"A": "draining", "B": "busy", "C": "queued"}
        assert a.requests == ["urgent"]
        assert step(n, 1)["B"] == "busy" and not b.requests
        a.observation = Observation("released")
        assert step(n)["C"] == "starting"


def test_time_slice_really_changes_accounts_and_aging(tmp_path):
    with make(tmp_path, "ABC", priorities={"A": 100, "B": 50, "C": 0}, aging=1).open() as n:
        step(n)
        a, b, c = n.drivers.values()
        assert step(n, 1800)["A"] == "draining"
        assert n.records["A"].successor == "B"
        a.observation = Observation("released")
        assert step(n) == {"A": "queued", "B": "starting", "C": "queued"}
        assert step(n, 1800)["B"] == "draining"
        b.observation = Observation("released")
        assert step(n)["C"] == "starting"
        assert len(c.starts) == 1


def test_crash_between_reservation_and_spawn_never_reissues(tmp_path):
    n = make(tmp_path)
    a = n.drivers["A"]

    def crash(token):
        assert n.journal.read()["records"]["A"]["token"] == token
        raise KeyboardInterrupt()

    a.on_start = crash
    with n.open(), pytest.raises(KeyboardInterrupt):
        step(n)
    with n.open():
        assert step(n, 99999) == {"A": "blocked", "B": "queued"}
        assert not any(d.starts for d in n.drivers.values())


def test_clean_failure_does_not_block_peers_unverified_failure_does(tmp_path):
    with make(tmp_path, "ABC").open() as n:
        a, b, c = n.drivers.values()
        a.error = StartRefused("未获批准")
        assert step(n) == {"A": "failed", "B": "starting", "C": "queued"}
        b.observation = Observation("unknown")
        assert step(n, 9999)["B"] == "blocked" and not c.starts
        b.observation = Observation("failed")
        assert step(n) == {"A": "failed", "B": "failed", "C": "starting"}
        assert "key-" not in json.dumps(n.status())
        assert "key-" not in n.journal.path.read_text(encoding="utf-8")


def test_shutdown_drains_without_refilling_then_explicit_restart(tmp_path):
    n = make(tmp_path)
    with n.open():
        step(n)
        n.shutdown()
        assert n.drivers["A"].requests == ["shutdown"]
        n.drivers["A"].observation = Observation("released")
        assert step(n, 1) == {"A": "queued", "B": "queued"} and n.used == 0
        with pytest.raises(AgentError):
            n.wake("B")
    with n.open():
        assert step(n)["B"] == "starting"


def test_external_stop_does_not_trigger_restart_loop(tmp_path):
    with make(tmp_path, "A").open() as n:
        step(n)
        n.drivers["A"].observation = Observation("released")
        assert step(n, 10)["A"] == "paused"
        assert step(n, 7200)["A"] == "paused"
        n.wake("A")
        assert step(n)["A"] == "starting"


def test_ownership_released_on_close_and_busy_binding_is_pinned(tmp_path):
    first = make(tmp_path)
    second = make(tmp_path, node="other")
    with first.open():
        step(first)
        with pytest.raises(AgentError, match="占用"), second.open():
            pytest.fail("duplicate local ownership")
    with pytest.raises(AgentError, match="未释放"), second.open():
        pytest.fail("orphan reused after a node rename")
    with pytest.raises(AgentError, match="未释放"), make(tmp_path, names="B").open():
        pytest.fail("lost running profile")
    first.drivers["A"].observation = Observation("released")
    with first.open():
        first.pause("B")
        step(first)
    with second.open():
        assert second.used == 0
    first.journal.path.write_text("{}", encoding="utf-8")
    with pytest.raises(AgentError, match="损坏"), first.open():
        pytest.fail("reset journal")


def test_distinct_resources_and_accounts_and_policy_validation(tmp_path):
    with pytest.raises(AgentError):
        make(tmp_path, slots=0)
    with pytest.raises(AgentError):
        make(tmp_path, modes={"A": "resident"})
    with pytest.raises(AgentError):
        make(tmp_path, prewarm=300)
    with pytest.raises(AgentError):
        make(tmp_path, max_session=True)
    n = make(tmp_path)
    a, b = n.profiles.values()
    x, y = n.drivers.values()
    with pytest.raises(AgentError, match="共用"):
        LocalAgent(n.journal, n.policy, [(a, x), (replace(b, account=a.account), y)])
    with pytest.raises(AgentError, match="共用"):
        LocalAgent(n.journal, n.policy, [(a, x), (b, x)])
    assert LocalAgent(n.journal, n.policy, [(a, x), (replace(b, game="other", account=a.account), y)])


@pytest.mark.parametrize("slots", [1, 2, 3])
def test_demo_mixes_games_and_wakes_without_overcommit(tmp_path, slots):
    frames = list(timeline(tmp_path, slots, 800))
    assert max(f["used"] for f in frames) == slots
    for i in range(3):
        assert len({f["elapsed"] for f in frames if f["profiles"][i]["phase"] == "starting"}) >= 3
        assert any(f["profiles"][i]["phase"] == "sleeping" for f in frames)


def test_storage_failure_stops_dispatch_before_external_effect(tmp_path, monkeypatch):
    with make(tmp_path).open() as n:

        def fail(*_):
            raise OSError("disk full")

        monkeypatch.setattr(n.journal, "save", fail)
        with pytest.raises(AgentError, match="持久化"):
            n.tick()
        assert n.closing and not any(d.starts for d in n.drivers.values())


def test_native_stop_timeout_cannot_release_capacity(tmp_path):
    with make(tmp_path).open() as n:
        step(n)
        a, b = n.drivers.values()
        a.observation = Observation("draining")
        assert step(n)["A"] == "draining"
        assert step(n, 305)["A"] == "blocked"
        assert not a.requests and not b.starts and n.used == 1
        a.observation = Observation("released", n.clock() + 1800, "v1")
        assert step(n) == {"A": "paused", "B": "starting"}


@pytest.mark.parametrize("slots", [1, 3])
def test_mixed_profiles_hourly_reopen_simulated_day(tmp_path, slots):
    clock = Clock()
    bindings = [
        (
            Profile(f"g{i}", f"game{i % 3}", f"key{i}", ("elastic", "queued")[i % 2], i * 10, True),
            ExampleGame(str(i), clock, duration=30 + i * 10, period=1230 + i * 60),
        )
        for i in range(10)
    ]
    policy = Policy(slots=slots, idle_release=180, prewarm=40, min_session=60, max_session=1200, aging=30)
    n = LocalAgent(Journal(tmp_path, "host"), policy, bindings, clock=clock)
    high = idle = 0
    for _hour in range(24):
        with n.open():
            for _ in range(360):
                n.tick()
                high = max(high, n.used)
                idle += int(n.used == 0)
                assert n.used == sum(d.token is not None for d in n.drivers.values()) <= slots
                assert all(r.phase not in {"blocked", "failed"} for r in n.records.values())
                clock.now += 10
    assert high == slots and idle > 0
    assert all(len(d.starts) > 8 for d in n.drivers.values())
