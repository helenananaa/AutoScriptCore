"""Local trusted Python extensions. Only the operator CLI can install executable code."""

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import re
from pathlib import Path

from autoscript_core import AgentError
from autoscript_core.agent.model import require
from autoscript_core.agent.state import atomic_json, fingerprint, lease

from . import assets, sdk_v2, sdk_v3
from .sdk import API, GamePlugin

SUPPORTED = {API: GamePlugin, sdk_v2.API: sdk_v2.GamePlugin, sdk_v3.API: sdk_v3.GamePlugin}

BUNDLED = Path(__file__).with_name("bundled.json")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复字段")
    return result


def read(path, limit=262144):
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit, "文件过大")
    return data


def document(path):
    return json.loads(read(path).decode("utf-8-sig"), object_pairs_hook=unique)


def manifest(meta):
    require(
        type(meta) is dict and type(meta.get("api")) is int and meta["api"] in SUPPORTED,
        "需要插件 API 1、2 或 3",
    )
    fields = {"id", "name", "version", "api"}
    if meta["api"] == 3:
        fields.update(("frontend", "backend", "files"))
    require(set(meta) == fields, "清单格式错误")
    if meta["api"] == 3:
        sdk_v3.validate(meta)
    key = meta["id"]
    require(
        isinstance(key, str)
        and re.fullmatch("[a-z][a-z0-9_-]{1,31}", key)
        and key not in {"api", "plugins", "assets", "all"},
        "插件 ID 不合法或已保留",
    )
    name = meta["name"]
    require(isinstance(name, str) and name.strip() and name.isprintable() and len(name) <= 32, "名称无效")
    require(
        isinstance(meta["version"], str)
        and re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", meta["version"], re.ASCII),
        "版本须为 x.y.z",
    )
    return meta


class Registry:
    def __init__(self, directory=None, *, v2=()):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share"))
        self.root = (directory or base / "AutoScript" / "plugins").resolve()
        self.path = self.root / "registry.json"
        self.builtins = {v["id"]: v for v in document(BUNDLED)}
        self.v2 = frozenset(v2)
        require(self.v2 <= self.builtins.keys(), "未知内置插件")
        for key in self.v2:
            row = self.builtins[key]
            row["api"] = sdk_v2.API
            row["module"] += "_v2"
        self.reload()

    def reload(self):
        state = document(self.path) if self.path.exists() else {"installed": {}, "disabled": []}
        require(
            isinstance(state, dict)
            and set(state) == {"installed", "disabled"}
            and isinstance(state["installed"], dict)
            and isinstance(state["disabled"], list),
            "插件注册表无效",
        )
        self.state = state
        self.packages = {}
        self.entries = dict(self.builtins)
        for key, item in state["installed"].items():
            meta = manifest(item["meta"])
            require(
                key == meta["id"]
                and (key not in self.entries or meta["api"] == 3)
                and re.fullmatch("[0-9a-f]{64}", item["hash"]),
                "插件记录无效",
            )
            self.entries[key] = meta
        require(set(state["disabled"]) <= self.entries.keys(), "禁用记录无效")
        self.revision = fingerprint(state)

    def available(self, key):
        if self.entries[key]["api"] == 3:
            return (self.package(key).root / "plugin.py").is_file()
        if key not in self.builtins:
            return (self.root / (self.state["installed"][key]["hash"] + ".py")).is_file()
        package, module = self.builtins[key]["module"].split(".")
        spec = importlib.util.find_spec(package)
        return bool(
            spec
            and any(
                (Path(folder) / (module + ".py")).is_file()
                for folder in spec.submodule_search_locations or []
            )
        )

    def package(self, key):
        item = self.state["installed"].get(key)
        require(item and item["meta"]["api"] == 3, "请在本机安装匹配的 v3 应用")
        if key not in self.packages:
            self.packages[key] = sdk_v3.Package(item["meta"], item["hash"], self.root / item["hash"])
        return self.packages[key]

    def catalog(self):
        return [
            {
                **{k: row[k] for k in ("id", "name", "version", "api")},
                "available": self.available(key),
                "bundled": key in self.builtins and row["api"] != 3,
                "enabled": key not in self.state["disabled"],
            }
            for key, row in self.entries.items()
        ]

    def update(self, action, target, revision=None):
        self.root.mkdir(parents=True, exist_ok=True)
        with lease(self.root / "registry.lock"):
            self.reload()
            require(revision is None or self.revision == revision, "插件列表已变化，请刷新")
            disabled = set(self.state["disabled"])
            if action in ("install", "replace"):
                folder = Path(target).resolve(strict=True)
                meta = manifest(document(folder / "plugin.json"))
                key = meta["id"]
                app = meta["api"] == 3
                if action == "replace":
                    require(
                        app and key in self.entries and self.entries[key]["api"] == 3,
                        "仅可替换已安装的 v3 应用",
                    )
                else:
                    require(
                        key not in self.entries
                        or (app and key in self.builtins and key not in self.state["installed"]),
                        "插件已存在，拒绝覆盖",
                    )
                if app:
                    digest, files = sdk_v3.snapshot(folder, meta)
                    source = files["plugin.py"]
                else:
                    source = read(folder / "plugin.py")
                try:
                    compile(source, "plugin.py", "exec")
                    if app and meta["backend"]:
                        entry = meta["backend"]["entry"]
                        compile(files[entry], entry, "exec")
                except (SyntaxError, ValueError):
                    raise AgentError("入口脚本语法错误") from None
                if app:
                    if "root" in meta["frontend"]:
                        digest = assets.install(folder, meta["frontend"], digest, files, self.root)
                    path = self.root / digest
                    path.mkdir(exist_ok=True)
                    require(path.resolve().parent == self.root and not path.is_symlink(), "应用目录无效")
                    for filename, data in files.items():
                        if not (path / filename).exists():
                            with (path / filename).open("xb") as f:
                                f.write(data)
                    sdk_v3.Package(meta, digest, path).verify()
                else:
                    digest = hashlib.sha256(source).hexdigest()
                    path = self.root / (digest + ".py")
                    if not path.exists():
                        with path.open("xb") as f:
                            f.write(source)
                    require(read(path) == source, "插件副本校验失败")
                self.state["installed"][key] = {"meta": meta, "hash": digest}
                disabled.add(key)
            elif action == "remove":
                require(
                    target in self.entries and self.entries[target]["api"] == 3, "仅可移除已安装的 v3 应用"
                )
                del self.state["installed"][target]
                if target in self.builtins:
                    disabled.add(target)
                else:
                    disabled.discard(target)
            else:
                require(action in ("enable", "disable") and target in self.entries, "未知插件或操作")
                if action == "enable":
                    require(self.available(target), "找不到插件，请先安装")
                    disabled.discard(target)
                else:
                    disabled.add(target)
            self.state["disabled"] = sorted(disabled)
            require(
                len(json.dumps(self.state, ensure_ascii=False).encode()) <= 262144, "插件注册表容量已满"
            )
            atomic_json(self.path, self.state)
            self.reload()

    def load(self, key):
        require(key in self.entries and key not in self.state["disabled"], f"插件 {key} 未安装或已禁用")
        row = self.entries[key]
        require(type(row["api"]) is int and row["api"] in SUPPORTED, "插件 API 不兼容")
        try:
            if key in self.builtins and row["api"] != 3:
                module = importlib.import_module(row["module"])
            else:
                digest = self.state["installed"][key]["hash"]
                if row["api"] == 3:
                    package = self.package(key)
                    path = package.root / "plugin.py"
                    source = package.verify()["plugin.py"]
                else:
                    path = self.root / (digest + ".py")
                    source = read(path)
                    require(hashlib.sha256(source).hexdigest() == digest, "插件副本校验失败")
                # Execute exactly the verified snapshot, never .pyc or the mutable source directory.
                spec = importlib.util.spec_from_file_location("autoscript_extension_" + key, path)
                module = importlib.util.module_from_spec(spec)
                exec(compile(source, str(path), "exec"), vars(module))
            plugin = module.plugin
            require(
                isinstance(plugin, SUPPORTED[row["api"]])
                and isinstance(plugin, sdk_v2.GamePlugin) == (row["api"] >= sdk_v2.API)
                and plugin.id == key
                and type(plugin.version_api) is int
                and plugin.version_api == row["api"]
                and (row["api"] < sdk_v2.API or plugin.terminal is None)
                and callable(plugin.bind)
                and callable(plugin.demo),
                "插件入口协议不兼容",
            )
            return plugin
        except AgentError:
            raise
        except Exception as exc:
            raise AgentError(f"{key} 插件加载失败，请检查依赖和入口") from exc

    def active(self):
        for key in self.v2:
            require(key in self.state["disabled"] or self.available(key), f"{key} 缺少 v2 入口")
        return {
            row["id"]: self.load(row["id"])
            for row in self.catalog()
            if row["enabled"] and (not row["bundled"] or row["available"])
        }


def main(argv=None):
    cli = argparse.ArgumentParser(description="管理本机可信插件，变更在下次启动时生效")
    cli.add_argument("--plugins-dir", type=Path)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    for name in ("install", "replace", "remove", "disable", "enable"):
        command = sub.add_parser(name)
        command.add_argument("target", help="可信本地目录" if name in ("install", "replace") else "插件 ID")
    args = cli.parse_args(argv)
    try:
        registry = Registry(args.plugins_dir)
        if args.action != "list":
            registry.update(args.action, args.target)
        print(json.dumps(registry.catalog(), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        cli.error(str(exc) if isinstance(exc, AgentError) else "无法读取或更新插件，请检查目录及清单")


if __name__ == "__main__":
    raise SystemExit(main())
