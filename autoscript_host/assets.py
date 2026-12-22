"""Immutable, content-addressed browser bundles. Only public build output belongs here."""

import hashlib
import json
import re
import stat
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from autoscript_core.agent.model import require

MAX_FILES = 32768
MAX_BYTES = 1024**3
MAX_FILE = 64 * 1024**2
MAX_INDEX = 16 * 1024**2
TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".apng": "image/apng",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".gif": "image/gif",
    ".avif": "image/avif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".txt": "text/plain",
}


def relative(name):
    require(
        isinstance(name, str)
        and 0 < len(name) <= 512
        and len(name.split("/")) <= 24
        and all(
            re.fullmatch(r"[\w@+-][\w@+., -]*", part)
            and not part.endswith((".", " "))
            and not re.fullmatch(r"(con|nul|aux|prn|com[1-9]|lpt[1-9])(\..*)?", part, re.I)
            for part in name.split("/")
        ),
        "静态资源须使用无隐藏文件的相对路径",
    )


def checked(root, name):
    relative(name)
    path = root
    for part in name.split("/"):
        path = path / part
        info = path.lstat()
        require(
            not stat.S_ISLNK(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "静态目录禁止链接或重解析点",
        )
    require(path.resolve().is_relative_to(root.resolve()), "静态文件越界")
    return path


def revision(code_digest, index):
    return hashlib.sha256(bytes.fromhex(code_digest) + index).hexdigest()


def install(folder, ui, code_digest, files, registry):
    """Stream the bundle into a fresh directory. Publish only a complete verified tree."""
    source = checked(folder, ui["root"])
    require(source.is_dir(), "缺少前端构建目录")
    index = {}
    names = set()
    remaining = MAX_BYTES
    with TemporaryDirectory(dir=registry, prefix=".install-") as work:
        stage = Path(work) / "package"
        stage.mkdir()
        for name, data in files.items():
            (stage / name).write_bytes(data)
        public = stage / ".web"
        pending = [""]
        while pending:
            prefix = pending.pop()
            for child in (source / prefix).iterdir():
                name = prefix + child.name
                path = checked(source, name)
                require(name.casefold() not in names and len(names) < MAX_FILES, "静态资源重名或过多")
                names.add(name.casefold())
                if path.is_dir():
                    pending.append(name + "/")
                    continue
                require(
                    path.is_file() and (name == ui["entry"] or path.suffix.lower() in TYPES),
                    "构建目录包含未支持的文件，请只发布浏览器资源",
                )
                target = public / name
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                size = 0
                with path.open("rb") as src, target.open("xb") as dst:
                    while block := src.read(1024**2):
                        size += len(block)
                        remaining -= len(block)
                        require(size <= MAX_FILE and remaining >= 0, "静态文件超过 64 MiB 或目录超过 1 GiB")
                        digest.update(block)
                        dst.write(block)
                index[name] = [size, digest.hexdigest()]
        require(ui["entry"] in index, "构建目录缺少 HTML 入口")
        (public / ui["entry"]).read_text(encoding="utf-8-sig")
        raw = json.dumps(index, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        require(len(raw) <= MAX_INDEX, "静态资源索引过大")
        (stage / ".index").write_bytes(raw)
        digest = revision(code_digest, raw)
        dest = registry / digest
        if not dest.exists():
            stage.rename(dest)
        else:
            # A repeated install must not bless a damaged copy.
            require(dest.resolve() == dest and not dest.is_symlink(), "应用目录无效")
            require((dest / ".index").read_bytes() == raw, "静态资源索引不匹配")
            for name in index:
                read(dest, index, name)
        return digest


@lru_cache(maxsize=8)
def load_index(root, code_digest, digest):
    with (root / ".index").open("rb") as stream:
        raw = stream.read(MAX_INDEX + 1)
    require(len(raw) <= MAX_INDEX and revision(code_digest, raw) == digest, "静态资源索引校验失败")
    return json.loads(raw)


def _file(root, index, name):
    require(name in index, "未知静态资源")
    public = root / ".web"
    require(public.resolve() == public and not public.is_symlink(), "静态资源目录无效")
    path = checked(public, name)
    require(path.is_file(), "缺少静态资源")
    return path


def _verified(path, size, expected):
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    require(len(data) == size and hashlib.sha256(data).hexdigest() == expected, "静态资源校验失败")
    return data


def read(root, index, name):
    return _verified(_file(root, index, name), *index[name])


class AssetCache:
    """Browsers may bypass HTTP cache for opaque origins. Keep verified bytes local to this host."""

    def __init__(self, limit=64 * 1024**2):
        self.limit = limit
        self.size = 0
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, package, name):
        path = _file(package.root, package.index, name)
        info = path.stat()
        stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        key = (package.digest, name)
        with self.lock:
            cached = self.entries.get(key)
            if cached and cached[0] == stamp:
                self.entries.move_to_end(key)
                return cached[1], "HIT"
        data = _verified(path, *package.index[name])
        if len(data) <= self.limit:
            with self.lock:
                old = self.entries.pop(key, None)
                if old:
                    self.size -= len(old[1])
                self.entries[key] = (stamp, data)
                self.size += len(data)
                while self.size > self.limit or len(self.entries) > 4096:
                    self.size -= len(self.entries.popitem(last=False)[1][1])
        return data, "MISS"
