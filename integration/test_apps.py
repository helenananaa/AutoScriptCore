"""SDK 3 packaging, sandbox delivery, process lifecycle and cluster ownership."""

import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from autoscript_core import AgentError
from autoscript_host.cluster.__main__ import init_master, init_node
from autoscript_host.cluster.agent import Agent
from autoscript_host.cluster.master import Master, pair
from autoscript_host.cluster.transport import digest
from autoscript_host.plugins import Registry
from autoscript_host.server import create_app
from autoscript_host.service import serve_host

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/orchard_v3"
START = {"op": "start", "method": "harvest.plan", "params": {"hours": 3, "exclude": []}}


def install(root, source=EXAMPLE):
    registry = Registry(root)
    registry.update("install", source)
    registry.update("enable", "orchard3")
    for key in ("alas", "apas"):
        registry.update("disable", key)
    return registry


def demo(root):
    return serve_host(SimpleNamespace(demo=True, slots=1, plugins_dir=root))


def test_package_integrity(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(EXAMPLE, source)
    manifest = source / "plugin.json"
    original = json.loads(manifest.read_text())
    reg = Registry(tmp_path / "plugins")
    for bad in ("../plugin.py", "x:data", "/file", "Plugin.py"):
        manifest.write_text(json.dumps(dict(original, files=original["files"] + [bad])))
        with pytest.raises(AgentError):
            reg.update("install", source)
    reg = install(reg.root)
    package = reg.package("orchard3")
    (package.root / "index.html").write_text("<script>bad()</script>")
    with pytest.raises(AgentError):
        reg.load("orchard3")


def test_service_reuse_and_replace(tmp_path):
    root = tmp_path / "plugins"
    reg = install(root)
    src = tmp_path / "service"
    shutil.copytree(EXAMPLE, src)
    manifest = src / "plugin.json"
    meta = json.loads(manifest.read_text())
    meta["backend"]["mode"] = "service"
    manifest.write_text(json.dumps(meta))
    (src / "engine.py").write_text(
        "import sys,json\nfor i,line in enumerate(sys.stdin):\n"
        "    print(json.dumps({'result':i}), flush=True)\n"
    )
    reg.update("replace", src)
    with pytest.raises(AgentError):
        reg.load("orchard3")
    reg.update("enable", "orchard3")
    with demo(root) as host:
        for i in (0, 1):
            task = host.compute("garden", host.application("garden").digest, START)
            worker = host.workers.jobs[task["job"]]
            worker.thread.join(4)
            assert worker.read()["result"] == i
        proc = worker.process
    assert proc.poll() is not None
    reg.update("remove", "orchard3")
    assert "orchard3" not in reg.entries


@pytest.mark.skipif(os.getenv("ASC_UI_V2") != "1", reason="needs ALAS and APAS v2 adapters")
def test_two_v2_adapters_with_custom_frontends(tmp_path):
    root = tmp_path / "plugins"
    reg = Registry(root, v2=("alas", "apas"))
    for key, module in (("alas", "alas_headless"), ("apas", "apas")):
        src = tmp_path / key
        src.mkdir()
        meta = json.loads((EXAMPLE / "plugin.json").read_text())
        meta.update(id=key, backend=None, files=["index.html", "plugin.py"])
        (src / "plugin.json").write_text(json.dumps(meta))
        (src / "index.html").write_text(f"<h1>{key}</h1>")
        (src / "plugin.py").write_text(
            f"from {module}.core_plugin_v2 import plugin as original\n"
            "from autoscript_host.sdk_v3 import GamePlugin\nplugin = GamePlugin.from_v2(original)\n"
        )
        reg.update("install", src)
        reg.update("enable", key)
    with demo(root) as host:
        assert set(host.apps) == {"A", "B", "C"}
        for key, pkg in host.apps.items():
            assert pkg.meta["id"] == host.node.profiles[key].game
            assert host.instance(key, "workspace")["pages"]
            with pytest.raises(AgentError):
                host.compute(key, pkg.digest, START)
    reg.update("remove", "apas")
    reg.update("enable", "apas")
    assert reg.load("apas").version_api == 2


def test_public_api_and_job(tmp_path):
    root = tmp_path / "registry"
    install(root)
    with (
        demo(root) as host,
        TestClient(
            create_app(host, 25570), base_url="http://127.0.0.1:25570", headers={"X-ALAS-Client": "1"}
        ) as c,
    ):
        view = c.get("/api/overview").json()
        assert view["plugin_api"] == {"orchard3": 3}
        rev = view["profiles"][0]["app"]["revision"]
        assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]
        doc = c.get("/_apps/garden/" + rev)
        assert "sandbox allow-scripts;" in doc.headers["content-security-policy"]
        assert "window.AutoScript" in doc.text and "采摘计划" in doc.text
        assert c.get("/api/overview", headers={"Origin": "null"}).status_code == 403
        assert c.get("/_apps/garden/invalid").status_code == 409

        def send(request, **kw):
            return c.post(
                "/api/compute",
                json=dict(dict(id="garden", revision=rev, confirmed=True, request=request), **kw),
            )

        assert send(START).status_code == 403
        c.headers["X-ALAS-Session"] = view["session"]
        assert send(START, revision="stale").status_code == 409
        assert send(dict(START, method="pause")).status_code == 409
        assert send(dict(START, id="other")).status_code == 409
        assert send(START, confirmed=False).status_code == 422
        task = send(START).json()
        for _ in range(100):
            if task["state"] != "running":
                break
            time.sleep(0.04)
            task = send({"op": "poll", "job": task["job"]}).json()
        assert task["result"] == {"kg": 9, "plots": [0], "hours": 3}
        assert host.node.used == 0
        assert host.instance("garden", "workspace")["api"] == 2
        with pytest.raises(AgentError):
            host.workers.request("another", host.application("garden"), {"op": "poll", "job": task["job"]})


def test_cancel_timeout_and_crash(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(EXAMPLE, src)
    manifest = src / "plugin.json"
    meta = json.loads(manifest.read_text())
    meta["backend"]["timeout"] = 1
    manifest.write_text(json.dumps(meta))
    (src / "engine.py").write_text(
        "import json,sys,time\nif json.load(sys.stdin)['params']: time.sleep(30)\nraise RuntimeError('private')\n"
    )
    root = tmp_path / "plugins"
    install(root, src)
    with demo(root) as host:

        def compute(request):
            return host.compute("garden", host.application("garden").digest, request)

        job = compute(START)["job"]
        queued = compute(START)
        assert queued["state"] == "queued" and queued["position"] == 1
        assert compute(dict(op="cancel", job=queued["job"]))["state"] == "cancelled"
        assert compute(dict(op="cancel", job=job))["state"] == "cancelled"
        host.workers.jobs[job].thread.join(3)
        for request, expected in [(START, "timeout"), (dict(START, params={}), "failed")]:
            job = compute(request)["job"]
            host.workers.jobs[job].thread.join(4)
            assert compute(dict(op="poll", job=job)) == dict(job=job, state=expected)
        job = compute(START)["job"]
        worker = host.workers.jobs[job]
    assert worker.read()["state"] == "cancelled" and not worker.thread.is_alive()


def test_master_and_node(tmp_path):
    master_dir, node_dir = tmp_path / "master", tmp_path / "node"
    store = init_master(master_dir, 1)
    init_node(node_dir, (master_dir / "identity.crt").read_text(), name="west", games=["orchard3"])
    cert = (node_dir / "identity.crt").read_text()
    pair(store, "west", cert, 1)
    install(node_dir / "plugins")
    pin = digest(cert)
    key = "west.garden"
    with Agent(node_dir).opened() as agent, ThreadPoolExecutor() as pool:
        master = Master(master_dir)

        def sync():
            agent.accept(master.exchange(pin, agent.packet()))

        sync()
        sync()
        with pytest.raises(AgentError):
            master.application(key)
        install(master_dir / "plugins")
        master = Master(master_dir)
        sync()
        app = master.public()["profiles"][0]["app"]
        assert master.application(key).digest == app["revision"]
        with pytest.raises(AgentError):
            master.compute(key, "stale", START)

        def invoke(request):
            call = pool.submit(master.compute, key, app["binding"], request)
            for _ in range(50):
                sync()
                if call.done():
                    break
                time.sleep(0.04)
            return call.result()

        task = invoke(START)
        for _ in range(10):
            if task["state"] != "running":
                break
            task = invoke(dict(op="poll", job=task["job"]))
        assert task["result"]["kg"] == 9
        (node_dir / "PAUSE").touch()
        sync()
        with pytest.raises(AgentError):
            master.compute(key, app["binding"], START)
        assert not agent.host.workers.jobs
