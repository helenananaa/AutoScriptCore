"""Confirmed queue changes on a configured local node. No game commands or paths."""

import secrets
import time
from threading import Lock

from autoscript_core.agent.model import require

from . import sdk_v2


class ManagedControls:
    def __init__(self, host, mumu):
        self.host = host
        self.node = host.node
        self.locks = {}
        self.slots = set()
        self.tickets = {}
        require(not host.demo and host.node is not None, "需要托管节点")
        authorized = {f"mumu-{index}" for index in mumu}
        for key, console in host.consoles.items():
            game = self.node.profiles[key].game
            if host.plugins[game].version_api != sdk_v2.API or not isinstance(console, sdk_v2.Console):
                continue
            if game == "apas":
                if key not in authorized:
                    continue
                # The CLI already verified the exact MuMu IDs in configured().
                # This controls the host-owned slot only, never APAS game inputs.
                self.slots.add(key)
            elif not callable(console.control):
                continue
            self.locks[key] = Lock()

    def __contains__(self, key):
        return key in self.locks

    def _state(self, key):
        record = self.node.records[key]
        require(not self.node.closing, "节点正在退出")
        if record.phase in ("paused", "failed") and not record.token:
            action = "resume"
        else:
            require(
                record.phase in ("queued", "starting", "busy", "idle", "sleeping"),
                "当前状态不允许操作，请等待交接或核实占用",
            )
            action = "pause"
        plan = self.node.drivers[key].revision() if key in self.slots else None
        return action, (
            record.phase,
            record.token,
            record.since,
            record.next_run,
            record.reason,
            record.revision,
            plan,
        )

    def _review(self, key):
        with self.node.synchronized():
            action, stamp = self._state(key)
        if key in self.slots:
            message = (
                "恢复本机队列，获得槽位后将启动已授权的 MuMu 和游戏。"
                if action == "resume"
                else "暂停本机队列，若正在运行，将等待交接并关闭本轮托管的 MuMu。"
            )
            return action, stamp, "", message
        # Native channels take their own locks before the node lock.
        workspace = self.host.instance(key, "workspace")
        item = next((a for a in workspace["actions"] if a["id"] == action), None)
        require(item is not None, "插件未提供此操作")
        require(item["enabled"], item["reason"])
        return action, stamp, item["revision"], item["confirmation"]

    def prepare(self, key):
        require(key in self.locks, "此实例不支持托管控制")
        with self.locks[key]:
            review = self._review(key)
            action, _, _, message = review
            old, ticket, expires = self.tickets.get(key, (None, None, 0))
            if review != old or time.monotonic() >= expires:
                ticket = secrets.token_urlsafe(24)
                self.tickets[key] = (review, ticket, time.monotonic() + 90)
            return {"id": key, "action": action, "revision": ticket, "confirmation": message}

    def execute(self, key, action, revision):
        require(key in self.locks and action in ("resume", "pause"), "未授权的队列操作")
        with self.locks[key]:
            review, ticket, expires = self.tickets.get(key, (None, None, 0))
            require(
                ticket and ticket == revision and review[0] == action and time.monotonic() < expires,
                "确认已过期或已使用，请重新核对",
            )
            del self.tickets[key]
            if key in self.slots:
                with self.node.synchronized():
                    require(self._state(key) == review[:2], "队列已变化，请重新确认")
                    if action == "resume":
                        self.node.wake(key)
                        return {"message": "已加入队列，等待空闲槽位"}
                    self.node.pause(key)
                    return {"message": "已请求暂停，等待安全交接"}
            require(self._review(key) == review, "队列或操作权限已变化，请重新确认")
            message = self.host.consoles[key].control(action, review[2])
            return {"message": message}
