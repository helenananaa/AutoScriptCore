"""Hosting a node is explicit. Closing a browser or TUI client cannot stop its server."""

from __future__ import annotations

import time
from contextlib import contextmanager
from threading import Event, Thread

from .model import AgentError


def drain(node):
    node.shutdown()
    until = time.monotonic() + node.policy.drain_timeout
    while node.used:
        node.tick()
        if node.used and (
            time.monotonic() >= until
            or all(not r.token or r.phase == "blocked" for r in node.records.values())
        ):
            raise AgentError("仍有会话未确认释放。已保留占用记录，请核对原生进程和容器后用同一节点恢复")
        if node.used:
            time.sleep(0.5)


@contextmanager
def background(node, *, demo=False):
    """For a local Hub. Exactly one writer per host, regardless of number of clients."""
    done = Event()
    errors = []

    def run():
        try:
            while not done.wait(0.5):
                node.tick()
        except Exception as exc:  # noqa: BLE001 - forward background failures to the owning context
            errors.append(exc)
            node.closing = True

    with node.open():
        node.tick()
        thread = Thread(target=run, name="alas-agent")
        thread.start()
        try:
            yield node
        finally:
            done.set()
            thread.join()
            if not demo:
                drain(node)
            if errors:
                raise AgentError("节点调度异常，已停止分配新会话，请核对状态目录") from errors[0]
