"""Single-writer, cooperative account queue. Native games always decide their own tasks."""

from __future__ import annotations

import time
from contextlib import ExitStack, contextmanager
from threading import RLock
from uuid import uuid4

from .model import (
    AgentError,
    GameDriver,
    Observation,
    Policy,
    Profile,
    StartRefused,
    require,
    timestamp,
)
from .state import Journal, Record, fingerprint


class LocalAgent:
    def __init__(
        self,
        journal: Journal,
        policy: Policy,
        bindings: list[tuple[Profile, GameDriver]],
        *,
        clock=time.time,
    ):
        self.journal, self.policy, self.clock = journal, policy, clock
        self.profiles = {}
        self.drivers = {}
        self.identities = {}
        self.resources = set()
        self.records = {}
        self._lock = RLock()
        self.closing = False
        self._open = False
        require(1 <= len(bindings) <= 128, "节点须包含 1–128 个实例")
        for profile, driver in bindings:
            key = profile.id
            claims = {
                "account:" + profile.game.lower() + "/" + profile.account.lower(),
                *driver.resources,
            }
            require(key.lower() not in {k.lower() for k in self.profiles}, "实例标识重复")
            require(not claims & self.resources, f"{key} 与已有实例共用账号或运行资源")
            self.resources.update(claims)
            self.identities[key] = fingerprint(
                sorted(claims) + [profile.game, getattr(driver, "binding", "")]
            )
            self.profiles[key] = profile
            self.drivers[key] = driver
        resident = sum(p.mode == "resident" for p in self.profiles.values())
        require(
            resident <= policy.slots and (resident < policy.slots or len(bindings) == resident),
            "常驻实例会占满槽位，请为轮换账号保留容量",
        )

    @contextmanager
    def open(self, *, recovery_only=False):
        with self.journal.own(self.resources), ExitStack() as guards:
            for driver in self.drivers.values():
                if hasattr(driver, "own"):
                    guards.enter_context(driver.own())
            self.records = self.journal.restore(self.identities)
            require(self.used <= self.policy.slots, "仍有会话占用，不能缩减到此容量")
            self.closing = False
            now = self.clock()
            for k, p in self.profiles.items():
                self.records.setdefault(k, Record("queued" if p.enabled else "paused", now))
            self._open = True
            try:
                for k, p in self.profiles.items():
                    if (
                        not recovery_only
                        and not p.enabled
                        and self.records[k].phase not in ("paused", "failed")
                    ):
                        self.pause(k)
                self._commit()
                yield self
            finally:
                self._open = False

    def reconcile(self, name):
        """Clear only a proven abandoned reservation. A fresh launch still needs the operator."""
        with self.synchronized():
            require(name in self.records and self.records[name].token, "没有待核对的会话")
            probe = getattr(self.drivers[name], "prove_stopped", None)
            require(probe is not None, "此游戏没有独立的退出核验能力")
            require(
                probe(self.records[name].token) is True,
                "未确认实例已停止，继续保留槽位",
            )
            self.records[name] = Record("failed", self.clock(), detail="已核实进程和容器停止，需手动恢复")
            self._commit()

    @property
    def used(self):
        return sum(bool(r.token) for r in self.records.values())

    @contextmanager
    def synchronized(self):
        """Serialize a controller's read/verify/act sequence with scheduling."""
        with self._lock:
            require(self._open, "节点未启动")
            yield

    def _commit(self):
        require(self._open and self.used <= self.policy.slots, "节点未启动或容量异常")
        try:
            self.journal.save(self.identities, self.records)
        except OSError:
            self.closing = True
            raise AgentError("无法持久化队列，已停止分配新会话，请核对状态目录") from None

    def _ready(self, name, now, *, deadline=None, detail=""):
        self.records[name] = Record(
            "queued",
            now,
            cutoff=self.records[name].cutoff,
            deadline=deadline,
            detail=detail,
        )

    def wake(self, name, *, deadline=None):
        """Explicitly resume, or advance a sleeping profile. A deadline is a one-shot priority hint."""
        with self._lock:
            require(
                self._open and not self.closing and name in self.records,
                "节点正在退出或实例不存在",
            )
            r = self.records[name]
            require(not r.token, "会话尚未释放")
            require(deadline is None or timestamp(deadline), "任务期限无效")
            self._ready(
                name,
                r.since if r.phase == "queued" else self.clock(),
                deadline=deadline,
            )
            self.records[name].cutoff = None
            self._commit()

    def pause(self, name):
        with self._lock:
            require(self._open and name in self.records, "实例不存在")
            r = self.records[name]
            if r.token:
                self._drain(name, "pause", self.clock())
            else:
                self.records[name] = Record("paused", self.clock(), detail="手动暂停")
            self._commit()

    def shutdown(self):
        """Persist intent to resume on next explicit Agent startup, without killing children."""
        with self._lock:
            self.closing = True
            now = self.clock()
            for name, r in self.records.items():
                if r.token and not r.reason:
                    self._drain(name, "shutdown", now)
            self._commit()

    def _drain(self, name, reason, now, successor=""):
        r = self.records[name]
        r.reason, r.successor = reason, successor
        if r.requested is None:
            r.requested = now
        r.phase = "draining"
        self._commit()
        self._signal(name)

    def _signal(self, name):
        r = self.records[name]
        try:
            self.drivers[name].request_yield(r.token, r.reason)
        except Exception:  # noqa: BLE001 - a driver fault must retain the slot, even on a partial write
            r.phase, r.detail = "blocked", "无法核验让位目标，保留占用"

    def _finished(self, name, result, now):
        r = self.records[name]
        if result.phase == "failed":
            self.records[name] = Record("failed", now, detail=result.detail or "运行失败，等待检查")
        elif (
            result.phase == "stopped"
            or r.reason in ("pause", "cutoff", "external", "")
            or (r.cutoff is not None and now >= r.cutoff)
        ):
            self.records[name] = Record("paused", now, detail=result.detail or "已停止")
        elif result.next_run is not None and result.next_run - self.policy.prewarm > now:
            self.records[name] = Record(
                "sleeping",
                now,
                cutoff=r.cutoff,
                next_run=result.next_run,
                revision=result.revision,
            )
        else:
            self._ready(name, now, detail="已交还槽位")
        return r.successor

    def _poll(self, name, now):
        r = self.records[name]
        try:
            result = self.drivers[name].observe(r.token)
            require(isinstance(result, Observation), "无效观察")
        except Exception:  # noqa: BLE001 - an unreadable driver cannot prove that the worker exited
            result = Observation("unknown", detail="无法核对进程或收据")
        if result.phase in ("released", "stopped", "failed"):
            return self._finished(name, result, now)
        r.detail = result.detail
        if r.cutoff is not None and now >= r.cutoff and r.reason not in {"pause", "cutoff"}:
            self._drain(name, "cutoff", now)
            return ""
        if result.phase == "unknown":
            r.phase = "blocked"
        elif r.requested is not None:
            r.phase = "draining"
            if now - r.requested >= self.policy.drain_timeout:
                r.phase, r.detail = "blocked", "等待协作退出超时，保留占用"
            elif result.phase != "draining" and r.reason != "external":
                self._signal(name)
        elif result.phase == "draining":
            # A native stop can be requested independently of the queue.
            r.phase, r.reason, r.requested = "draining", "external", now
        elif result.phase == "starting" and now - r.started >= self.policy.start_timeout:
            r.phase, r.detail = "blocked", "启动未确认，保留占用"
        else:
            r.phase, r.next_run, r.revision = (
                result.phase,
                result.next_run,
                result.revision,
            )
        return ""

    def _timers(self, name, now):
        r, driver = self.records[name], self.drivers[name]
        if r.phase not in {"sleeping", "queued"}:
            return
        try:
            cutoff = r.cutoff if r.cutoff is not None else driver.cutoff(now)
            r.cutoff = cutoff
            require(cutoff is None or timestamp(cutoff), "无效截止时间")
            if cutoff is not None and now >= cutoff:
                self.records[name] = Record("paused", now, detail="已到本机截止时间")
            elif r.phase == "sleeping":
                if driver.revision() != r.revision:
                    self._ready(name, now, detail="配置变化，交给原生调度重新计算")
                elif now >= r.next_run - self.policy.prewarm:
                    self._ready(name, now, deadline=r.next_run, detail="原生任务预热")
        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            LookupError,
            AttributeError,
            OverflowError,
        ):
            self.records[name] = Record("failed", now, detail="无法核对配置或截止时间")

    def _urgent(self, name, now, *, records=None):
        deadline = (self.records if records is None else records)[name].deadline
        return deadline is not None and deadline <= now + self.policy.urgent_window

    def _order(self, now, preferred=(), *, records=None):
        rows = self.records if records is None else records

        def rank(name):
            p, r = self.profiles[name], rows[name]
            urgent = self._urgent(name, now, records=rows)
            score = p.priority + int(max(0, now - r.since) / self.policy.aging)
            return (
                name not in preferred,
                p.mode != "resident",
                not urgent,
                r.deadline if urgent else 0,
                -score,
                r.since,
                name,
            )

        return sorted((k for k, r in rows.items() if r.phase == "queued"), key=rank)

    def _start(self, name, now):
        driver = self.drivers[name]
        try:
            cutoff = driver.cutoff(now)
            previous = self.records[name].cutoff
            if previous is not None:
                cutoff = min(previous, cutoff) if cutoff is not None else previous
            require(cutoff is None or (timestamp(cutoff) and cutoff > now), "已过截止时间")
        except (OSError, ValueError, RuntimeError, TypeError, OverflowError):
            self.records[name] = Record("failed", now, detail="无法确认可用时间")
            return
        r = Record("starting", now, uuid4().hex, now, cutoff)
        self.records[name] = r
        self._commit()  # Durably reserve capacity before any possible external effect.
        try:
            driver.start(r.token)
        except StartRefused as exc:
            self.records[name] = Record("failed", now, detail=str(exc))
        except Exception:  # noqa: BLE001 - any failure after dispatch may have created a live worker
            r.phase, r.detail = "blocked", "启动结果不确定，保留占用"

    def _rebalance(self, now):
        # A draining session already promised its slot. Don't evict another for the same waiter.
        pending = [r for r in self.records.values() if r.phase == "draining"]
        waiting = self._order(now)
        for r in pending:
            if r.successor in waiting:
                waiting.remove(r.successor)
            elif waiting:
                waiting.pop(0)
        candidates = []
        for k, r in self.records.items():
            p = self.profiles[k]
            if p.mode == "resident" or r.phase not in {"busy", "idle"}:
                continue
            if now - r.started < self.policy.min_session:
                continue
            if r.phase == "idle" and r.next_run - now >= self.policy.idle_release:
                category = 0  # Long native wait. Return capacity even if nobody is waiting.
            elif r.phase == "idle" and r.next_run - now > self.policy.prewarm and p.mode == "queued":
                category = 1
            elif now - r.started >= self.policy.max_session:
                category = 2
            else:
                category = 3
            candidates.append((category, p.priority, r.started, k))
        for category, _, _, name in sorted(candidates):
            if not waiting and category != 0:
                break
            target = waiting[0] if waiting else ""
            if category == 3 and not (self._urgent(target, now) or self.profiles[target].mode == "resident"):
                break
            if target:
                waiting.pop(0)
            reason = "idle" if category in (0, 1) else "turn" if category == 2 else "urgent"
            self._drain(name, reason, now, target)

    def tick(self):
        with self._lock:
            require(self._open, "节点未启动")
            now = self.clock()
            preferred = set()
            for k, r in self.records.items():
                if r.token:
                    preferred.add(self._poll(k, now))
            if not self.closing:
                for k in self.records:
                    self._timers(k, now)
                for name in self._order(now, preferred):
                    if self.used >= self.policy.slots:
                        break
                    self._start(name, self.clock())
                self._rebalance(now)
            self._commit()

    def status(self, records=None):
        with self._lock:
            rows = self.records if records is None else records
            order = self._order(self.clock(), records=rows)
            return {
                "node": self.journal.node,
                "slots": self.policy.slots,
                "used": sum(bool(r.token) for r in rows.values()),
                "closing": self.closing,
                "profiles": [
                    {
                        "id": k,
                        "game": self.profiles[k].game,
                        "mode": self.profiles[k].mode,
                        "priority": self.profiles[k].priority,
                        "phase": r.phase,
                        "position": order.index(k) + 1 if k in order else None,
                        "next_run": r.next_run,
                        "wake_at": r.next_run - self.policy.prewarm if r.phase == "sleeping" else None,
                        "deadline": r.deadline,
                        "since": r.since,
                        "reason": r.reason,
                        "successor": r.successor,
                        "detail": r.detail,
                    }
                    for k, r in rows.items()
                ],
            }
