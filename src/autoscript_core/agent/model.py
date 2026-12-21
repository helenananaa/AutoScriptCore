"""The game boundary. All times are UTC epoch seconds. No game task names cross this API."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Protocol


class AgentError(ValueError):
    """An operator-safe error, without account data, paths or raw exceptions."""


def require(condition, message):
    if not condition:
        raise AgentError(message)


def timestamp(value):
    return type(value) in (int, float) and 0 <= value <= 253402214400 and math.isfinite(value)


def identifier(value):
    return isinstance(value, str) and re.fullmatch("[a-zA-Z0-9_-]{1,48}", value)


@dataclass(frozen=True)
class Policy:
    slots: int = 1
    idle_release: int = 300
    prewarm: int = 60
    min_session: int = 120
    max_session: int = 1800
    aging: int = 60
    urgent_window: int = 60
    start_timeout: int = 180
    drain_timeout: int = 300

    def __post_init__(self):
        require(
            all(type(v) is int and 0 <= v <= 604800 for v in vars(self).values()),
            "容量与时间须为非负整数",
        )
        require(1 <= self.slots <= 64, "并发槽位须为 1–64")
        require(
            self.min_session < self.max_session and self.aging > 0,
            "轮换或等待加权间隔无效",
        )
        require(
            self.start_timeout and self.drain_timeout and self.idle_release > self.prewarm,
            "启动和退出超时须大于零，空闲阈值须大于预热时间",
        )


@dataclass(frozen=True)
class Profile:
    id: str
    game: str
    account: str
    mode: str = "elastic"
    priority: int = 50
    enabled: bool = False

    def __post_init__(self):
        require(
            all(identifier(v) for v in (self.id, self.game, self.account)),
            "实例、游戏和账号需要独立的英文短标识",
        )
        require(self.mode in ("resident", "elastic", "queued"), "实例模式无效")
        require(
            type(self.priority) is int and 0 <= self.priority <= 100,
            "优先级范围为 0–100",
        )
        require(type(self.enabled) is bool, "enabled 须为布尔值")


@dataclass(frozen=True)
class Observation:
    """Only released / stopped / failed prove both process exit and runtime cleanup.

    unknown never authorizes slot reuse. The driver must tie reports to the exact
    launch token, even after an Agent crash. An idle hint alone cannot free a slot.
    """

    phase: str
    next_run: float | None = None
    revision: str = ""
    detail: str = ""

    def __post_init__(self):
        require(
            self.phase
            in (
                "starting",
                "busy",
                "idle",
                "draining",
                "released",
                "stopped",
                "failed",
                "unknown",
            ),
            "无效的实例观察状态",
        )
        if self.next_run is not None:
            require(
                self.phase in ("idle", "released") and timestamp(self.next_run) and self.revision,
                "缺少有效的原生唤醒时间或配置版本",
            )
        require(
            self.phase != "idle" or self.next_run is not None,
            "停留时须提供原生下次执行时间",
        )
        require(
            isinstance(self.revision, str) and isinstance(self.detail, str),
            "实例观察字段无效",
        )


class StartRefused(AgentError):
    """A pre-launch rejection. No process was created and the slot is safe to release."""


class GameDriver(Protocol):
    """Each implementation owns one account, including its native scheduling.

    Drivers must not expose credentials, filenames or arbitrary exception strings
    in Observation.detail or StartRefused. No executable comes from a UI request.
    """

    resources: tuple[str, ...]

    def revision(self) -> str:
        """Return the fingerprint invalidating a previously reported wake time."""
        ...

    def cutoff(self, now: float) -> float | None:
        """Local daily stop boundary, or None for a game without one."""
        ...

    def start(self, token: str) -> None:
        """Start once. Any exception other than StartRefused retains the reservation."""
        ...

    def observe(self, token: str) -> Observation:
        """Inspect this launch, including when the previous agent has disappeared."""
        ...

    def request_yield(self, token: str, reason: str) -> None:
        """Idempotent cooperative request. Never kill a game or interrupt a task."""
        ...
