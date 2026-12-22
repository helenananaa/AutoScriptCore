"""v3.1 assets and compute queue. No client, device or network required."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from autoscript_core import AgentError
from autoscript_host.assets import AssetCache
from autoscript_host.computation import Workers
from autoscript_host.plugins import Registry
from autoscript_host.server import create_app
from autoscript_host.service import serve_host

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/orchard_v3"


def source(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(EXAMPLE, src)
    dist = src / "frontend/dist"
    (dist / "assets/maps").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<html><head></head><script type="module" src="./assets/main.js"></script></html>'
    )
    (dist / "assets/main.js").write_text("import('./lazy.js')")
    (dist / "assets/lazy.js").write_text("export default 42")
    meta = json.loads((src / "plugin.json").read_text())
    meta["files"].remove("index.html")
    meta["frontend"]["root"] = "frontend/dist"
    (src / "plugin.json").write_text(json.dumps(meta))
    return src, dist


def install(tmp_path, src):
    reg = Registry(tmp_path / "registry")
    reg.update("install", src)
    reg.update("enable", "orchard3")
    for key in ("alas", "apas"):
        reg.update("disable", key)
    return reg


def test_static_dist_cache_and_scope(tmp_path):
    src, dist = source(tmp_path)
    for i in range(180):
        (dist / f"assets/maps/{i}.webp").write_bytes(bytes([i]))
    with (dist / "assets/maps/world.png").open("wb") as big:
        big.truncate(17 * 1024**2)
    (dist / "assets/maps/麦田.json").write_text("{}")
    reg = install(tmp_path, src)
    pkg = reg.package("orchard3")
    (dist / "assets/main.js").write_text("new bytes")
    args = SimpleNamespace(demo=True, slots=1, plugins_dir=reg.root)
    with (
        serve_host(args) as host,
        TestClient(create_app(host, 25570), base_url="http://127.0.0.1:25570") as c,
    ):
        frame = c.get("/_apps/garden/" + pkg.digest)
        base = "/_assets/garden/" + pkg.digest + "/"
        assert frame.status_code == 200 and frame.url.path == base + "index.html"
        assert frame.headers["cache-control"] == "no-store"
        assert "sandbox allow-scripts;" in frame.headers["content-security-policy"]
        assert base in frame.headers["content-security-policy"]
        assert frame.text.index("AutoScript") < frame.text.index("main.js")
        headers = {"Origin": "null"}
        js = c.get(base + "assets/main.js", headers=headers)
        assert js.text == "import('./lazy.js')" and "javascript" in js.headers["content-type"]
        assert js.headers["access-control-allow-origin"] == "null"
        assert "immutable" in js.headers["cache-control"]
        assert js.headers["x-autoscript-cache"] == "MISS"
        cached = c.get(
            base + "assets/main.js", headers=dict(headers, **{"If-None-Match": js.headers["etag"]})
        )
        assert cached.status_code == 304 and cached.content == b""
        assert cached.headers["x-autoscript-cache"] == "HIT"
        assert c.get(base + "assets/maps/麦田.json", headers=headers).json() == {}
        assert c.get(base + "assets/maps/123.webp").content == bytes([123])
        for name in ("plugin.py", "engine.py", "plugin.json", ".index", "assets/%2e%2e/plugin.py", "no.js"):
            assert c.get(base + name).status_code == 404
        assert c.get(base.replace(pkg.digest, "old") + "assets/main.js").status_code == 404
        assert c.get(base + "assets/main.js", headers={"Origin": "https://example.org"}).status_code == 403
        assert c.get("/api/overview", headers={"Origin": "null", "X-ALAS-Client": "1"}).status_code == 403
        assert c.get("/host.js", headers=headers).status_code == 403
        assert c.get(base + "assets/lazy.js").status_code == 200
        (pkg.root / ".web/assets/lazy.js").write_text("altered")
        assert c.get(base + "assets/lazy.js").status_code == 409
        assert c.get(base + "assets/main.js").status_code == 200
    reg.update("replace", src)
    assert reg.package("orchard3").digest != pkg.digest


@pytest.mark.parametrize(
    "bad", ["../src", "C:/private", "frontend\\dist", ".git", "dist//assets", "dist/.."]
)
def test_invalid_static_path(tmp_path, bad):
    src, _ = source(tmp_path)
    meta = json.loads((src / "plugin.json").read_text())
    meta["frontend"]["root"] = bad
    (src / "plugin.json").write_text(json.dumps(meta))
    with pytest.raises(AgentError):
        install(tmp_path, src)


def test_cache_eviction_and_reinstall(tmp_path):
    src, _ = source(tmp_path)
    reg = install(tmp_path, src)
    pkg = reg.package("orchard3")
    cache = AssetCache(limit=24)
    assert cache.get(pkg, "assets/main.js")[1] == "MISS"
    assert cache.get(pkg, "assets/main.js")[1] == "HIT"
    assert cache.get(pkg, "assets/lazy.js")[1] == "MISS"
    assert cache.get(pkg, "assets/main.js")[1] == "MISS"
    assert cache.size <= 24
    reg.update("replace", src)
    assert reg.package("orchard3").digest == pkg.digest


def test_not_exposing_sources(tmp_path):
    src, dist = source(tmp_path)
    (dist / "assets/secret.py").write_text("secret")
    with pytest.raises(AgentError):
        install(tmp_path, src)


def pool(tmp_path, timeout=30, **limits):
    src, _ = source(tmp_path)
    manifest = src / "plugin.json"
    meta = json.loads(manifest.read_text())
    meta["backend"]["timeout"] = timeout
    manifest.write_text(json.dumps(meta))
    (src / "engine.py").write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "req=json.load(sys.stdin)\n"
        "while not Path(req['params']['gate']).is_file(): time.sleep(.015)\n"
        "print(json.dumps({'result':req['snapshot']}))\n"
    )
    reg = install(tmp_path, src)
    (reg.root / "compute.json").write_text(json.dumps(limits))
    return Workers(reg.root), reg.package("orchard3")


def submit(workers, package, key, gate):
    return workers.request(
        key, package, dict(op="start", method="harvest.plan", params={"gate": str(gate)}), gate.name
    )


def test_waiting_fairness_and_automatic_dispatch(tmp_path):
    workers, pkg = pool(tmp_path, max_parallel=2, per_instance=1, max_waiting=2)
    try:
        first = submit(workers, pkg, "a", tmp_path / "first")
        second = submit(workers, pkg, "a", tmp_path / "second")
        other = submit(workers, pkg, "b", tmp_path / "other")
        third = submit(workers, pkg, "a", tmp_path / "third")
        assert first["state"] == other["state"] == "running"
        assert second["position"] == 1 and third["position"] == 2
        with pytest.raises(AgentError):
            submit(workers, pkg, "c", tmp_path / "overflow")
        assert workers.jobs[second["job"]].thread is None
        (tmp_path / "first").touch()
        workers.jobs[first["job"]].thread.join(4)
        assert workers.jobs[second["job"]].thread is not None
        assert workers.request("a", pkg, dict(op="poll", job=third["job"]))["position"] == 1
        assert workers.request("a", pkg, dict(op="cancel", job=third["job"]))["state"] == "cancelled"
        (tmp_path / "second").touch()
        workers.jobs[second["job"]].thread.join(4)
        assert workers.jobs[second["job"]].read()["result"] == "second"
        assert workers.jobs[third["job"]].thread is None
        assert workers.jobs[other["job"]].read()["state"] == "running"
    finally:
        workers.close()
    assert not workers.waiting and not workers.running


def test_configured_parallel_and_discard(tmp_path):
    workers, pkg = pool(tmp_path, max_parallel=2, per_instance=2, max_waiting=1)
    try:
        for _ in range(2):
            assert submit(workers, pkg, "a", tmp_path / "gate")["state"] == "running"
        task = submit(workers, pkg, "a", tmp_path / "gate")
        assert task["state"] == "queued"
        queued = workers.jobs[task["job"]]
        workers.discard("a")
        assert queued.thread is None and queued.read()["state"] == "cancelled"
        assert not workers.jobs and not workers.waiting
    finally:
        workers.close()


def test_timeout_releases_slot_and_wait_does_not_use_runtime(tmp_path):
    workers, pkg = pool(tmp_path, timeout=1, max_parallel=1, max_waiting=1)
    try:
        first = submit(workers, pkg, "a", tmp_path / "blocked")
        ready = tmp_path / "ready"
        ready.touch()
        second = submit(workers, pkg, "b", ready)
        assert second["state"] == "queued"
        workers.jobs[first["job"]].thread.join(4)
        workers.jobs[second["job"]].thread.join(4)
        assert workers.jobs[first["job"]].read()["state"] == "timeout"
        assert workers.jobs[second["job"]].read()["state"] == "done"
    finally:
        workers.close()


@pytest.mark.parametrize(
    "limits", [{"per_instance": True}, {"max_parallel": 0}, {"max_waiting": -1}, {"typo": 4}]
)
def test_invalid_config(tmp_path, limits):
    (tmp_path / "compute.json").write_text(json.dumps(limits))
    with pytest.raises(AgentError):
        Workers(tmp_path)
