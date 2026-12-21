"""Contract boundaries without any native client dependency."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from autoscript_core import AgentError
from autoscript_host import plugins
from autoscript_host.plugins import Registry
from autoscript_host.sdk_v2 import (
    Action,
    Column,
    Console,
    Facts,
    GamePlugin,
    Group,
    Page,
    Resource,
    Table,
    Workspace,
    page_payload,
    preview_payload,
    validate_group,
    workspace_payload,
)
from autoscript_host.server import create_app
from autoscript_host.service import serve_host

SAMPLE = Path(__file__).resolve().parents[1] / "examples/orchard_v2"


@pytest.mark.parametrize(
    "workspace",
    [
        Workspace([Resource("gold", "物资", float("nan"))]),
        Workspace([Resource("x", "资源", None)]),
        Workspace([Resource("x", "资源", 1, status="unavailable", hint="无数据")]),
        Workspace([Resource("x", "资源", 2), Resource("x", "资源", 3)]),
        Workspace(
            pages=[
                Page(
                    "home",
                    "首页",
                    [Table("t", "表", [Column("key", "名称")], [{"key": "x", "token": "y"}])],
                )
            ]
        ),
        Workspace(pages=[Page("home", "首页", [Facts("x", "提示", []), Facts("x", "重复", [])])]),
        Workspace(pages=[Page("../root", "路径", [])]),
        Workspace(actions=[Action("purchase", "r", "", reason="禁止")]),
        Workspace(actions=[Action("resume", "r", "", True)]),
        Workspace(actions=[Action("pause", "r", "确认暂停", True)]),
        Workspace(preview=True),
    ],
)
def test_invalid_workspace(workspace):
    with pytest.raises(AgentError):
        workspace_payload(Console("模拟", dict, workspace=lambda: workspace))


def test_observer_and_read_only_preview():
    action = Action("resume", "r", "确认加入队列", True)
    console = Console(
        "模拟", dict, workspace=lambda: Workspace(actions=[action]), control=lambda *_: "unexpected"
    )
    assert workspace_payload(console)["actions"][0]["enabled"]
    with pytest.raises(AgentError):
        workspace_payload(console, observe=True)
    with pytest.raises(AgentError):
        workspace_payload(console, demo=True)
    result = Page("planner", "试算", [], status="unavailable", hint="缺少已核验快照")
    assert page_payload(result)["components"] == []
    rev = ["r"]

    def changed(*_):
        rev[0] = "new"
        return result

    preview = replace(
        console,
        control=None,
        preview=changed,
        workspace=lambda: Workspace(preview=True),
        settings=lambda: {"revision": rev[0], "writable": False, "panels": []},
    )
    with pytest.raises(AgentError, match="声明"):
        preview_payload(replace(preview, workspace=Workspace), "r", [])
    with pytest.raises(AgentError):
        preview_payload(preview, "r", ())
    with pytest.raises(AgentError, match="试算期间"):
        preview_payload(preview, "r", [])


def test_read_only_group():
    console = Console(
        "模拟", dict, device_label="模拟设备", workspace=Workspace, observed=lambda: ("idle", "就绪")
    )
    validate_group(Group({"a": console}), ["a"], observe=True)
    for invalid in (
        replace(console, save=lambda *_: "拒绝"),
        replace(console, observed=None),
        replace(console, device_label=" "),
    ):
        with pytest.raises(AgentError):
            validate_group(Group({"a": invalid}), ["a"], observe=True)


def test_selected_builtin_never_falls_back(tmp_path, monkeypatch):
    registry = Registry(tmp_path, v2=["apas"])
    monkeypatch.setattr(registry, "available", lambda key: key != "apas")
    with pytest.raises(AgentError, match="缺少 v2"):
        registry.active()


@pytest.mark.parametrize("selected", [("alas",), ("apas",), ("alas", "apas")])
def test_builtin_selection(tmp_path, monkeypatch, selected):
    # Isolate mock module names from the separately installed game packages.
    metadata = []
    for game in ("alas", "apas"):
        package = f"fake_{game}_{'_'.join(selected)}"
        folder = tmp_path / package
        folder.mkdir()
        (folder / "__init__.py").touch()
        metadata.append(
            {"id": game, "name": game, "api": 1, "version": "1.0.0", "module": package + ".core_plugin"}
        )
        for suffix in ("", "_v2"):
            (folder / f"core_plugin{suffix}.py").write_text(
                f"from autoscript_host.sdk{suffix} import GamePlugin\nplugin=GamePlugin('{game}',dict)\n"
            )
    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps(metadata))
    monkeypatch.setattr(plugins, "BUNDLED", bundled)
    monkeypatch.syspath_prepend(str(tmp_path))
    registry = Registry(tmp_path / "registry", v2=selected)
    assert {k: v.version_api for k, v in registry.active().items()} == {
        k: 2 if k in selected else 1 for k in ("alas", "apas")
    }


def test_registry_versions(tmp_path):
    reg = Registry(tmp_path / "store")
    (tmp_path / "plugin.py").write_bytes((SAMPLE / "plugin.py").read_bytes())
    meta = json.loads((SAMPLE / "plugin.json").read_text())
    (tmp_path / "plugin.json").write_text(json.dumps({**meta, "api": 1}))
    reg.update("install", tmp_path)
    reg.update("enable", "orchard2")
    with pytest.raises(AgentError, match="协议"):
        reg.load("orchard2")
    assert Registry(tmp_path, v2=["apas"]).entries["apas"]["module"] == "apas.core_plugin_v2"
    assert Registry(tmp_path, v2=["alas"]).entries["alas"]["module"] == "alas_headless.core_plugin_v2"
    assert Registry(tmp_path).entries["alas"]["api"] == 1


def test_mixed_versions_and_read_only_preview(tmp_path):
    registry = Registry(tmp_path)
    for name in ("alas", "apas"):
        registry.update("disable", name)
    for name, folder in (("orchard", "orchard"), ("orchard2", "orchard_v2")):
        registry.update("install", SAMPLE.parent / folder)
        registry.update("enable", name)
    args = SimpleNamespace(demo=True, slots=1, plugins_dir=tmp_path)
    with (
        serve_host(args) as host,
        TestClient(
            create_app(host, 25570, api_only=True),
            base_url="http://127.0.0.1:25570",
            headers={"x-alas-client": "1"},
        ) as c,
    ):
        overview = c.get("/api/overview").json()
        assert overview["plugin_api"] == {"orchard": 1, "orchard2": 2}
        assert isinstance(host.plugins["orchard2"], GamePlugin)
        assert c.get("/api/instance/orchard-1/workspace").status_code == 409
        assert c.get("/api/instance/demo-v2/workspace").json()["preview"]
        assert c.get("/orchard2/").status_code == 404
        url = "/api/instance/demo-v2/settings"
        doc = c.get(url).json()
        command = {
            "id": "demo-v2",
            "revision": doc["revision"],
            "confirmed": True,
            "changes": [{"path": "Check.Plan.Amount", "value": 7}],
        }
        assert c.post("/api/preview", json=command).status_code == 403
        c.headers["x-alas-session"] = overview["session"]
        assert c.post("/api/control", json=command).status_code == 404
        assert c.post("/api/preview", json={**command, "revision": "stale"}).status_code == 409
        assert c.post("/api/preview", json={**command, "command": "start"}).status_code == 409
        assert c.post("/api/preview", json={**command, "confirmed": False}).status_code == 422
        assert (
            c.post("/api/preview", json={**command, "changes": command["changes"] * 2}).status_code == 409
        )
        output = c.post("/api/preview", json=command).json()
        assert output["components"][0]["items"][0]["value"] == 2
        assert c.get(url).json() == doc
