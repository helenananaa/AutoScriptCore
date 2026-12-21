"""No game clients, real mutual TLS and disposable state."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest
from fastapi.testclient import TestClient

from autoscript_core import AgentError
from autoscript_host.cluster.__main__ import init_master, init_node
from autoscript_host.cluster.agent import Agent
from autoscript_host.cluster.master import Master, migrate, pair, revoke
from autoscript_host.cluster.transport import Link, digest, listen
from autoscript_host.server import create_app


@pytest.fixture
def cluster(tmp_path):
    controller = tmp_path / "controller"
    store = init_master(controller, 2)
    master = Master(controller)
    with ExitStack() as stack:
        nodes = []
        for name in ("left", "right"):
            path = tmp_path / name
            init_node(path, (controller / "identity.crt").read_text(), name=name)
            pair(store, name, (path / "identity.crt").read_text(), 1)
            nodes.append(stack.enter_context(Agent(path).opened()))
        yield master, *nodes


def send(master, *nodes):
    for node in nodes:
        pin = digest((node.root / "identity.crt").read_text())
        node.accept(master.exchange(pin, node.packet()))


def invoke(master, node, method, *args):
    with ThreadPoolExecutor() as pool:
        call = pool.submit(method, *args)
        for _ in range(30):
            send(master, node)
            if call.done():
                break
            time.sleep(0.04)
        return call.result()


def test_network_and_wrong_identity(cluster):
    master, a, b = cluster
    with listen(master, "127.0.0.1", 0) as port:
        link = Link(a.root, "127.0.0.1", port)
        packet = a.packet()
        for bad in (dict(packet, protocol=2), dict(packet, node=b.name), dict(packet, slots=2)):
            with pytest.raises((ValueError, OSError)):
                link.exchange(bad)
        assert not master.public()["profiles"]
        a.accept(link.exchange(packet))
        with pytest.raises((ValueError, OSError)):
            link.exchange(packet)
        revoke(master.store, "left")
        with pytest.raises((ValueError, OSError)):
            link.exchange(a.packet())
        assert master.public()["nodes"][0]["revoked"]


def test_capacity_and_migration(cluster, tmp_path):
    master, a, b = cluster
    other = tmp_path / "extra"
    init_node(other, (master.store.root / "identity.crt").read_text(), name="extra")
    with pytest.raises(AgentError):
        pair(master.store, "extra", (other / "identity.crt").read_text(), 1)
    assert a.node.used == b.node.used == 0
    send(master, a, b, a, b)
    assert a.node.used == 1 and b.node.used == 0
    migrate(master.store, "left.farm", "right.farm", 1)
    send(master, b, a, b)
    assert a.node.used == 1 and b.node.used == 0
    restarted = Master(master.store.root)
    send(restarted, b)
    assert restarted.public()["profiles"][1]["ownership"] == "待命"
    a.node.drivers["farm"].release_at = 0
    send(restarted, a, a, b, b)
    assert a.node.used == b.node.used == 0
    assert restarted.public()["profiles"][1]["ownership"] == "已分配"
    with pytest.raises(AgentError):
        migrate(master.store, "right.farm", "left.farm", 1)
    with pytest.raises(AgentError):
        restarted.instance("left.farm", "control")
    access = restarted.instance("right.farm", "control")
    invoke(restarted, b, restarted.execute, "right.farm", "resume", access["revision"])
    assert b.node.used == 1 and a.node.used == 0
    a.enforce()
    assert not a.node.used


def test_stale_and_duplicate_commands(cluster):
    master, a, _ = cluster
    send(master, a, a)
    doc = master.instance("left.farm", "settings")
    draft = [dict(path="Inspect.Plan.Amount", value=6)]
    page = invoke(master, a, master.preview, "left.farm", doc["revision"], draft)
    assert page["components"][0]["items"][0]["value"] == 3
    assert master.instance("left.farm", "settings") == doc
    invoke(master, a, master.save, "left.farm", doc["revision"], draft)
    with pytest.raises(AgentError):
        master.save("left.farm", doc["revision"], draft)
    last = list(master.store.read()["commands"].values())[-1]
    a.apply(last)
    assert len(master.public()["operations"]) == 2
    assert a.host.instance("farm", "workspace")["resources"][1]["value"] == 6
    packet = a.packet()
    reply = master.exchange(digest((a.root / "identity.crt").read_text()), packet)
    a.accept(reply)
    with pytest.raises(AgentError):
        a.accept(reply)


def test_offline_pause_and_events(cluster):
    master, a, b = cluster
    send(master, a, b, a, b)
    cursor = master.events("left", 0)["cursor"]
    with master.store.transaction() as (s, _):
        s["peers"]["left"]["seen"] = 0
    assert not master.instance("left.farm", "settings")["writable"]
    with pytest.raises(AgentError):
        migrate(master.store, "left.farm", "right.farm", 1)
    access = master.instance("left.farm", "control")
    result = master.execute("left.farm", "pause", access["revision"])
    assert "待送达" in result["message"]
    send(master, b, b)
    assert a.node.used == 1 and b.node.used == 0
    send(master, a)
    assert a.node.records["farm"].phase == "draining"
    assert master.public()["operations"][-1]["status"] == "pending"
    a.node.drivers["farm"].release_at = 0
    send(master, a, a)
    assert master.public()["operations"][-1]["status"] == "done"
    events = master.events("left", cursor)["events"]
    assert events and len({e["seq"] for e in events}) == len(events)
    assert master.public()["profiles"][0]["phase"] == "paused"


def test_loopback_master_and_untrusted_operations(cluster):
    master, a, b = cluster
    send(master, a, b, a, b)
    with TestClient(create_app(master, 25570), base_url="http://127.0.0.1:25570") as client:
        assert client.get("/api/overview").status_code == 403
        client.headers["x-alas-client"] = "1"
        overview = client.get("/api/overview").json()
        assert len(overview["nodes"]) == len(overview["profiles"]) == 2
        assert "PRIVATE KEY" not in json.dumps(overview)
        move = dict(source="left.farm", target="right.farm", epoch="1", confirmed=True)
        assert client.post("/api/move", json=move).status_code == 403
        client.headers["x-alas-session"] = overview["session"]
        assert client.post("/api/move", json=dict(move, command="launch")).status_code == 409
        assert client.post("/api/move", json=move).status_code == 200
        assert client.post("/api/move", json=move).status_code == 409
        assert client.get("/api/events/left").json()["events"]


def test_inflight_restart_never_replays(tmp_path):
    store = init_master(tmp_path / "master", 1)
    path = tmp_path / "local"
    home = init_node(path, (store.root / "identity.crt").read_text(), name="local")
    with home.transaction() as (s, db):
        s["inflight"].append("lost")
        db.execute("insert into receipts values('lost','resume')")
    with Agent(path).opened() as a:
        assert a.packet()["receipts"][0]["status"] == "uncertain"
        a.apply(dict(id="lost", node="local", instance="local.farm", op="resume"))
        assert not a.node.used
