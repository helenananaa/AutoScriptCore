"""Deterministic no-device example. It exercises the real dispatch and persistence code."""

from __future__ import annotations

from pathlib import Path

from .model import Observation, Policy, Profile, StartRefused
from .node import LocalAgent
from .state import Journal


class Clock:
    def __init__(self, start=1_800_000_000):
        self.now = start

    def __call__(self):
        return self.now


class ExampleGame:
    """One bounded task followed by a native wait. The process needs two seconds to exit."""

    def __init__(self, name, clock, *, duration=20, period=180):
        self.resources = ("instance:" + name,)
        self.clock = clock
        self.duration, self.period = duration, period
        self.config = "v1"
        self.stop_at = None
        self.token = None
        self.request = None
        self.release_at = None
        self.next_run = None
        self.starts = []

    def revision(self):
        return self.config

    def cutoff(self, now):
        return self.stop_at

    def start(self, token):
        if self.token:
            raise StartRefused("演示实例已被占用")
        self.starts.append(self.clock())
        self.token, self.request, self.release_at = token, None, None
        self.busy_until = max(self.next_run or 0, self.clock()) + self.duration
        self.next_run = self.busy_until + self.period

    def request_yield(self, token, reason):
        if self.token != token:
            raise ValueError
        if not self.request:
            self.request = reason
            self.release_at = max(self.clock(), self.busy_until) + 2

    def observe(self, token):
        if self.token != token:
            return Observation("unknown")
        if self.release_at is not None:
            if self.clock() < self.release_at:
                return Observation("draining")
            self.token = None
            return Observation("released", self.next_run, self.config)
        if self.clock() < self.busy_until:
            return Observation("busy")
        return Observation("idle", self.next_run, self.config)


def example(directory: Path, slots=1, *, clock=None):
    clock = clock or Clock()
    bindings = [
        (
            Profile("A", "alas-example", "first", "queued", enabled=True),
            ExampleGame("one", clock),
        ),
        (
            Profile("B", "alas-example", "second", "queued", enabled=True),
            ExampleGame("two", clock, duration=30),
        ),
        (
            Profile("C", "other-example", "third", "elastic", enabled=True),
            ExampleGame("three", clock, period=240),
        ),
    ]
    policy = Policy(
        slots=slots,
        idle_release=60,
        min_session=10,
        max_session=90,
        prewarm=10,
        urgent_window=10,
    )
    return LocalAgent(Journal(directory, "example"), policy, bindings, clock=clock)


def timeline(directory, slots, seconds):
    agent = example(directory, slots)
    with agent.open():
        last = None
        for offset in range(seconds + 1):
            agent.tick()
            view = agent.status()
            if view != last:
                yield {"elapsed": offset, **view}
                last = view
            agent.clock.now += 1
