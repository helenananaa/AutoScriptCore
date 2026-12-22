"""Trusted application packages. The scheduling adapter keeps the SDK 2 contract."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from autoscript_core.agent.model import require

from . import assets, sdk_v2

API = 3
VERSION = "3.1.0"
MAX_PACKAGE = 16 * 1024 * 1024


@dataclass
class GamePlugin(sdk_v2.GamePlugin):
    version_api: int = field(default=API, init=False)

    @classmethod
    def from_v2(cls, adapter):
        """Keep the client's existing driver, queue authorizations and terminal projections."""
        require(isinstance(adapter, sdk_v2.GamePlugin) and adapter.version_api == 2, "需要 v2 适配器")
        return cls(
            adapter.id, adapter.bind, adapter.demo, adapter.factory, adapter.observe, adapter.validate
        )


def validate(meta):
    ui = meta["frontend"]
    engine = meta["backend"]
    require(
        type(ui) is dict
        and set(ui) - {"root"} == {"mode", "entry"}
        and ui["mode"] in ("components", "custom"),
        "应用前端声明无效",
    )
    files = meta["files"]
    require(type(files) is list and 1 <= len(files) <= 128, "应用文件列表无效")
    for name in files:
        require(
            type(name) is str
            and len(name) <= 128
            and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name)
            and not name.endswith(".")
            and not Path(name).is_reserved()
            and name.lower() != "plugin.json",
            "应用文件须为独立文件名",
        )
    require(len(set(f.lower() for f in files)) == len(files), "重复的应用文件")
    if "root" in ui:
        assets.relative(ui["root"])
        assets.relative(ui["entry"])
        require("/" not in ui["entry"], "HTML 入口须在构建目录顶层")
    else:
        require(ui["entry"] in files, "缺少应用入口")
    require("plugin.py" in files and ui["entry"].endswith(".html"), "缺少应用入口")
    if engine is not None:
        require(
            type(engine) is dict
            and set(engine) - {"mode"} == {"entry", "methods", "timeout"}
            and engine.get("mode", "process") in ("process", "service")
            and engine["entry"] in files
            and engine["entry"].endswith(".py")
            and engine["entry"] != "plugin.py"
            and type(engine["timeout"]) is int
            and 1 <= engine["timeout"] <= 600,
            "计算进程声明无效",
        )
        methods = engine["methods"]
        require(
            type(methods) is list
            and 1 <= len(methods) <= 64
            and all(type(m) is str and re.fullmatch("[a-z][a-z0-9_.-]{0,63}", m) for m in methods)
            and len(set(methods)) == len(methods),
            "计算方法无效",
        )


def snapshot(root, meta):
    """Only declared, regular files are part of a package. Bind its manifest to the content."""
    files = {}
    remaining = MAX_PACKAGE
    digest = hashlib.sha256(json.dumps(meta, sort_keys=True).encode())
    for name in sorted(meta["files"]):
        path = root / name
        require(
            path.is_file() and not path.is_symlink() and path.resolve().parent == root.resolve(),
            "应用文件无效",
        )
        with path.open("rb") as stream:
            data = stream.read(remaining + 1)
        remaining -= len(data)
        require(remaining >= 0, "应用包超过 16 MiB")
        digest.update(hashlib.sha256(data).digest())
        files[name] = data
    if "root" not in meta["frontend"]:
        files[meta["frontend"]["entry"]].decode("utf-8-sig")
    return digest.hexdigest(), files


@dataclass(frozen=True)
class Package:
    meta: dict
    digest: str
    root: Path

    @cached_property
    def index(self):
        require("root" in self.meta["frontend"], "应用未声明静态目录")
        code_digest, _ = snapshot(self.root, self.meta)
        return assets.load_index(self.root, code_digest, self.digest)

    def verify(self):
        expected = set(self.meta["files"])
        bundled = "root" in self.meta["frontend"]
        if bundled:
            expected.update((".web", ".index"))
        require(
            self.root.resolve().parent == self.root.parent
            and not self.root.is_symlink()
            and {p.name for p in self.root.iterdir()} == expected,
            "应用包目录与清单不一致",
        )
        digest, files = snapshot(self.root, self.meta)
        if bundled:
            assets.load_index(self.root, digest, self.digest)
        else:
            require(digest == self.digest, "应用包校验失败")
        return files

    def describe(self):
        return dict(
            mode=self.meta["frontend"]["mode"],
            revision=self.digest,
            methods=(self.meta["backend"] or {}).get("methods", []),
        )


def check_request(app, revision, request):
    require(app and revision == app["revision"], "应用版本已变更，请重新加载")
    require(type(request) is dict, "应用请求无效")
    if request.get("op") == "start":
        require(
            set(request) == {"op", "method", "params"}
            and request["method"] in app["methods"]
            and type(request["params"]) is dict,
            "未声明的应用方法或参数无效",
        )
    else:
        require(
            set(request) == {"op", "job"}
            and request["op"] in ("poll", "cancel")
            and type(request["job"]) is str
            and re.fullmatch("[0-9a-f]{32}", request["job"]),
            "计算任务无效",
        )
    require(len(json.dumps(request, allow_nan=False, ensure_ascii=False).encode()) <= 65536, "应用参数过大")
