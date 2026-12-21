"""Read the existing node format without importing any particular game package."""

import os
from pathlib import Path
from uuid import uuid4

from autoscript_core import AgentError, LocalAgent
from autoscript_core.agent.model import Policy, Profile, require
from autoscript_core.agent.state import Journal

from .plugins import Registry, document


def state_directory():
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "ALAS-Headless" / "agent"
    return Path.home() / ".local" / "state" / "alas-headless" / "agent"


def configured(args, plugins=None):
    if plugins is None:
        plugins = Registry(getattr(args, "plugins_dir", None), v2=getattr(args, "sdk_v2", ())).active()
    try:
        doc = document(Path(args.node))
        require(
            set(doc) == {"schema", "node", "policy", "profiles"}
            and doc["schema"] == "alas-headless.node/v1",
            "节点配置版本或字段不兼容",
        )
        journal = Journal(state_directory(), doc["node"])
        policy = Policy(**doc["policy"])
        require(type(doc["profiles"]) is list and 1 <= len(doc["profiles"]) <= 128, "实例列表无效")
        rows = []
        for item in doc["profiles"]:
            require(type(item) is dict and type(item.get("options")) is dict, "实例配置错误")
            profile = Profile(**{k: v for k, v in item.items() if k != "options"})
            require(
                profile.game in plugins and plugins[profile.game].factory is not None,
                f"{profile.id} 缺少已启用的托管插件",
            )
            rows.append((profile, item["options"]))
        require(not args.manage_mumu or "apas" in plugins, "MuMu 授权需要启用 APAS")
        factories = {}
        for game, plugin in plugins.items():
            profiles = [p for p, _ in rows if p.game == game]
            plugin.validate(args, profiles)
            if profiles:
                factories[game] = plugin.factory(args)
        node = LocalAgent(journal, policy, [(p, factories[p.game](p, opts)) for p, opts in rows])
        require(set(args.resume) <= set(node.profiles), "指定恢复的实例不存在")
        # Preserve the v0.1 caller's return shape. New consumers bind directly to node.drivers.
        return node, [node.drivers[p.id].instance for p, _ in rows if p.game == "apas"]
    except AgentError:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise AgentError("节点、实例或托管运行包参数无效，请核对版本和字段") from None


def preflight(node):
    rows = []
    for key, profile in node.profiles.items():
        driver = node.drivers[key]
        error = ""
        try:
            if hasattr(driver, "plan"):
                driver.plan(uuid4().hex)
        except Exception:
            error = "无法核对原生启动计划"
        rows.append(
            {
                "id": key,
                "game": profile.game,
                "mode": profile.mode,
                "priority": profile.priority,
                "enabled": profile.enabled,
                "ready": not error,
                "error": error,
            }
        )
    return {"node": node.journal.node, "slots": node.policy.slots, "executes_game": False, "profiles": rows}
