"""Small crash-safe local journal. Only the Agent writes it. Never store a game config here."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .model import AgentError, identifier, require, timestamp

VERSION = "alas-headless.node-state/v1"
OCCUPIED = {"starting", "busy", "idle", "draining", "blocked"}


@dataclass
class Record:
    phase: str = "paused"
    since: float = 0
    token: str = ""
    started: float = 0
    cutoff: float | None = None
    next_run: float | None = None
    revision: str = ""
    deadline: float | None = None
    reason: str = ""
    requested: float | None = None
    successor: str = ""
    detail: str = ""

    def validate(self):
        require(
            self.phase in OCCUPIED | {"paused", "queued", "sleeping", "failed"},
            "队列状态无效",
        )
        require(
            isinstance(self.token, str)
            and (re.fullmatch("[0-9a-f]{32}", self.token) if self.phase in OCCUPIED else not self.token),
            "队列占用与会话标识不匹配",
        )
        require(
            timestamp(self.since)
            and timestamp(self.started)
            and all(
                t is None or timestamp(t) for t in (self.cutoff, self.next_run, self.deadline, self.requested)
            ),
            "队列时间无效",
        )
        require(
            all(isinstance(x, str) for x in (self.revision, self.reason, self.successor, self.detail)),
            "队列字段无效",
        )
        require(
            self.reason in ("", "pause", "cutoff", "shutdown", "idle", "turn", "urgent", "external")
            and bool(self.reason) == (self.requested is not None)
            and (not self.reason or self.phase in {"draining", "blocked"}),
            "让位记录无效",
        )
        require(
            self.phase not in {"sleeping", "idle"} or (self.next_run is not None and self.revision),
            "队列唤醒条件缺失",
        )


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def atomic_json(path: Path, value):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(value, f, ensure_ascii=False, allow_nan=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.025)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


@contextmanager
def lease(path: Path):
    # Kernel locks, not PID files. A dead process cannot indefinitely block recovery.
    require(path.resolve() == path, "归属锁路径发生重定向")
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AgentError("此节点或其账号、运行资源已被另一个 Agent 占用") from None
        yield


class Journal:
    """One shared directory per host user. Ownership survives shell and UI disconnects."""

    def __init__(self, directory: Path, node: str):
        require(identifier(node), "节点标识无效")
        self.directory = directory.resolve()
        self.node = node
        self.path = self.directory / f"node-{node}.json"
        self._last = None
        self._owned = False
        self._claims = set()

    @contextmanager
    def own(self, resources):
        self.directory.mkdir(parents=True, exist_ok=True)
        with ExitStack() as locks:
            for key in sorted({*resources, "node:" + self.node.lower()}):
                locks.enter_context(lease(self.directory / (fingerprint(key) + ".lock")))
            # An orphan worker can outlive the OS locks of the Agent. Never
            # recycle its account under a different node name on the same host.
            self._claims = {fingerprint(key) for key in resources}
            for path in self.directory.glob("node-*.json"):
                if path == self.path:
                    continue
                previous = Journal(self.directory, path.stem[5:]).read()
                if previous and self._claims.intersection(previous["claims"]):
                    require(
                        not any(r["token"] for r in previous["records"].values()),
                        "其他节点仍有共用资源的未释放会话，请先恢复原节点",
                    )
            self._owned = True
            self._last = None
            try:
                yield
            finally:
                self._owned = False

    def read(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            require(len(raw) <= 2 << 20, "队列记录过大")
            payload = json.loads(raw)
            check = payload.pop("checksum")
            require(
                check == fingerprint(payload)
                and payload["schema"] == VERSION
                and payload["node"] == self.node,
                "队列记录损坏或版本不匹配，请保留现场",
            )
            require(
                isinstance(payload["claims"], list)
                and all(isinstance(c, str) and re.fullmatch("[0-9a-f]{64}", c) for c in payload["claims"])
                and isinstance(payload["records"], dict),
                "队列资源记录无效",
            )
            return payload
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise AgentError("队列记录损坏或版本不匹配，请保留现场") from None

    def restore(self, identities):
        payload = self.read()
        if payload is None:
            return {}
        try:
            records = {k: Record(**v) for k, v in payload["records"].items()}
            require(set(records) == set(payload["identities"]), "实例身份列表不完整")
            for name, record in records.items():
                record.validate()
                if payload["identities"][name] != identities.get(name):
                    require(not record.token, "存在未释放的会话，禁止移除实例或更换资源")
            return {k: r for k, r in records.items() if identities.get(k) == payload["identities"][k]}
        except (KeyError, TypeError, AttributeError):
            raise AgentError("队列字段不兼容，请保留现场") from None

    def save(self, identities, records):
        require(self._owned, "写入前需要节点归属锁")
        payload = {
            "schema": VERSION,
            "node": self.node,
            "identities": identities,
            "claims": sorted(self._claims),
            "records": {k: asdict(r) for k, r in records.items()},
        }
        checksum = fingerprint(payload)
        if self._last != checksum:
            atomic_json(self.path, dict(payload, checksum=checksum))
            self._last = checksum
