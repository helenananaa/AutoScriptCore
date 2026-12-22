"""Independent local schedule, outbound replication and crash-safe command consumption."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from uuid import uuid4

from autoscript_core import AgentError
from autoscript_core.agent.model import require
from autoscript_core.agent.runtime import drain
from autoscript_core.agent.state import Record, fingerprint
from autoscript_host.plugins import document

from .execution import build
from .metrics import Metrics
from .storage import Store
from .transport import PROTOCOL, Link


class Agent:
    def __init__(self, folder):
        self.store = Store(folder)
        self.root = self.store.root
        self.conf = document(self.root / "node.json")
        self.name = self.conf["name"]
        self.boot = uuid4().hex
        self.metrics = Metrics()
        self.host = build(self.root, self.conf)
        self.node = self.host.node
        self.claims = {
            k: fingerprint([p.game.lower(), self.conf["realm"].lower(), p.account.lower()])
            for k, p in self.node.profiles.items()
        }
        self.executor = None
        self.labels = {r["id"]: r["name"] for r in self.host.registry.catalog()}
        self.versions = {r["id"]: r["version"] for r in self.host.registry.catalog()}
        self.lock = threading.RLock()
        self.last_logs = {}
        self.stop = threading.Event()
        self.failed = None

    def event(self, s, db, key, text):
        s["seq"] += 1
        Store.append(db, self.name, dict(seq=s["seq"], at=int(time.time()), instance=key, text=text[:2048]))

    @contextmanager
    def opened(self, *, reconnect=False):
        if self.store.read().get("binding"):
            require(self.node.journal.path.is_file(), "原队列记录丢失，拒绝自动启动")
        elif not self.host.demo:
            previous = self.node.journal.read()
            require(
                not previous or not any(r["token"] for r in previous["records"].values()),
                "首次纳管前须核对并释放旧占用",
            )
        with (
            self.node.open(recovery_only=True),
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="readonly-preview") as self.executor,
            closing(self.host.workers),
        ):
            with self.store.transaction() as (s, db):
                binding = fingerprint(
                    [self.claims, self.node.identities, self.node.policy.slots, self.host.demo, self.name]
                )
                require(
                    s.setdefault("binding", binding) == binding, "本地账号或设备绑定已变化，请核对原节点"
                )
                for key in self.claims:
                    r = self.node.records[key]
                    s["plans"].setdefault(
                        key,
                        dict(
                            granted=False,
                            epoch=0,
                            claim=self.claims[key],
                            release="",
                            paused=True,
                            initial_allowed=r.phase == "queued" and self.node.profiles[key].enabled,
                        ),
                    )
                    if not s["plans"][key]["granted"] and not r.token and r.phase == "queued":
                        self.node.pause(key)
                    if self.host.demo and r.token:
                        # The built-in in-process simulation has no surviving process or device.
                        self.node.records[key] = Record(
                            "paused" if r.reason == "pause" else "queued", time.time()
                        )
                for cid in s["inflight"]:
                    s["out"][cid] = dict(id=cid, status="uncertain", error="节点在操作期间退出，需人工核验")
                s["inflight"] = []
                self.event(s, db, "", "节点进程启动，核验本地记录")
            if reconnect:
                # On restart, give a reachable controller a chance to supply a queued
                # pause before dispatching from the durable offline plan.
                try:
                    self.accept(self.link().exchange(self.packet()))
                except (ValueError, OSError):
                    logging.warning("首次同步未完成，核对本地授权")
            self.enforce()
            yield self

    def enforce(self):
        # Never dispatch during the window between a revoked assignment and durable stop.
        with self.lock, self.node.synchronized(), self.store.transaction() as (s, db):
            maintenance = (self.root / "PAUSE").exists()
            frozen = {k for k in self.host.apps if maintenance or not s["plans"][k]["granted"]}
            if frozen:
                self.host.workers.discard_keys(frozen)
            for key, plan in s["plans"].items():
                r = self.node.records[key]
                if r.phase == "failed" and not r.token and (plan["release"] or key in s["pauses"].values()):
                    self.node.pause(key)
                if maintenance:
                    plan["paused"] = True
                    plan["initial_allowed"] = False
                    plan.pop("initial", None)
                if plan["paused"] or not plan["granted"]:
                    if r.phase not in ("paused", "blocked", "failed") and r.reason != "pause":
                        self.node.pause(key)
            self.node.tick()
            for key, r in self.node.records.items():
                plan = s["plans"][key]
                if r.phase in ("paused", "failed"):
                    plan["paused"] = True
                if plan.get("phase") != r.phase:
                    plan["phase"] = r.phase
                    self.event(s, db, key, "队列状态 · " + r.phase)
                if plan["release"] and r.phase == "paused" and not r.token:
                    if plan.get("released") != plan["release"]:
                        plan["released"] = plan["release"]
                        self.event(s, db, key, "已核实退出并撤销本地归属")
            for cid, key in list(s["pauses"].items()):
                r = self.node.records[key]
                if r.phase == "paused" and not r.token:
                    s["out"][cid] = dict(id=cid, status="done", result={"message": "节点已确认暂停"})
                    del s["pauses"][cid]

    def accept(self, reply):
        require(
            reply["protocol"] == PROTOCOL
            and reply["node"] == self.name
            and set(reply["plans"]) == set(self.claims),
            "分配目标无效",
        )
        with self.lock:
            with self.store.transaction() as (s, db):
                require(
                    reply["counter"] == s["counter"] and reply["counter"] > s["applied"], "过期的主控回复"
                )
                s["applied"] = reply["counter"]
                for key, new in reply["plans"].items():
                    old = s["plans"][key]
                    require(
                        self.claims[key] == new["claim"] and new["epoch"] >= old["epoch"],
                        "账号或归属版本冲突",
                    )
                    if new["granted"]:
                        require(not old["release"] or new["epoch"] > old["epoch"], "拒绝恢复旧归属")
                    if old["epoch"] != new["epoch"] or old["granted"] != new["granted"]:
                        self.event(s, db, key, "生效分配版本 " + str(new["epoch"]))
                    if new["granted"] and not old["granted"]:
                        old["paused"] = True
                        if (
                            new["epoch"] == 1
                            and old.pop("initial_allowed", False)
                            and self.node.profiles[key].enabled
                            and not (self.root / "PAUSE").exists()
                        ):
                            old["initial"] = True
                    if not new["granted"]:
                        old["paused"] = True
                        old.pop("initial", None)
                    old.update(new)
                frozen = {k for k in self.host.apps if not s["plans"][k]["granted"]}
                if frozen:
                    self.host.workers.discard_keys(frozen)
                for cid in reply["ack"]:
                    s["out"].pop(cid, None)
                s["cursor"] = reply["cursor"]
            for command in reply["commands"]:
                self.apply(command)
            # Initial scheduling is consumed before the external effect. A crash can
            # leave an account paused, never rerun the initial grant.
            with self.store.transaction() as (s, _):
                starts = [k for k, p in s["plans"].items() if p.pop("initial", False)]
            for key in starts:
                if self.node.records[key].phase == "paused" and not (self.root / "PAUSE").exists():
                    self.node.wake(key)
                    with self.store.transaction() as (s, _):
                        s["plans"][key]["paused"] = False
            self.enforce()

    def apply(self, cmd):
        cid = cmd["id"]
        key = cmd["instance"].partition(".")[2]
        op = cmd["op"]
        require(
            key in self.claims and cmd["node"] == self.name and cmd["instance"] == self.name + "." + key,
            "指令目标错误",
        )
        with self.store.transaction() as (s, db):
            if db.execute("SELECT 1 FROM receipts WHERE id=?", (cid,)).fetchone():
                return
            db.execute("INSERT INTO receipts VALUES(?,?)", (cid, op))
            s["inflight"].append(cid)
        if op == "preview":
            self.executor.submit(self.finish, cmd, key)
        else:
            self.finish(cmd, key)

    def finish(self, cmd, key):
        cid, op = cmd["id"], cmd["op"]
        plan = self.store.read()["plans"][key]
        try:
            require(plan["granted"] and plan["epoch"] == cmd["epoch"], "账号归属过期")
            if op != "pause":
                require(cmd["boot"] == self.boot and time.time() <= cmd["until"], "操作过期或节点已重启")
            payload = cmd["payload"]
            if op == "pause":
                require(self.host.demo or key in self.host.controls, "此实例未授权控制")
                with self.store.transaction() as (s, db):
                    s["plans"][key].update(paused=True, initial=False)
                    s["pauses"][cid] = key
                    s["inflight"].remove(cid)
                    self.event(s, db, key, "已接收暂停，等待交接")
                return
            require(not (self.root / "PAUSE").exists(), "节点已在本机暂停")
            revision = payload["revision"]
            if op == "compute":
                result = self.host.compute(key, revision, payload["changes"])
            elif op == "resume":
                require(not self.store.read()["pauses"], "节点正在处理暂停")
                if self.host.demo:
                    self.host.demo_action(key, "resume", revision)
                    result = {"message": "已加入模拟队列"}
                else:
                    result = self.host.controls.execute(key, "resume", revision)
            else:
                require(op in ("settings", "preview"), "未知操作")
                handler = self.host.save if op == "settings" else self.host.preview
                result = handler(key, revision, payload["changes"])
            receipt = dict(id=cid, status="done", result=result)
        except AgentError as exc:
            receipt = dict(id=cid, status="error", error=str(exc))
        except Exception:
            receipt = dict(id=cid, status="uncertain", error="插件返回异常，需核实结果")
        with self.store.transaction() as (s, db):
            if op == "resume" and receipt["status"] == "done":
                s["plans"][key]["paused"] = False
                s["plans"][key]["generation"] = cid
            s["inflight"].remove(cid)
            s["out"][cid] = receipt
            self.event(s, db, key, op + " · " + receipt["status"])

    def _item(self, row, plan):
        key = row["id"]
        game = row["game"]
        access = None
        capable = self.host.demo or key in self.host.controls
        if capable:
            if row["phase"] != "paused" and (self.host.demo or row["phase"] != "failed"):
                access = dict(
                    action="pause",
                    revision=fingerprint([self.boot, key, plan["epoch"], plan.get("generation")]),
                    confirmation="暂停本节点上的计划，并等待本轮任务安全交接。",
                )
            elif self.host.demo and row["phase"] == "paused":
                access = dict(
                    action="resume", revision=row["revision"], confirmation="恢复本节点上的模拟任务。"
                )
            elif not self.host.demo and plan["granted"]:
                try:
                    access = self.host.controls.prepare(key)
                except AgentError:
                    pass
        fault = False
        try:
            state = self.host.instance(key, "state")
            workspace = self.host.instance(key, "workspace")
            settings = self.host.instance(key, "settings")
        except Exception:
            fault = True
            state = dict(tasks=[], logs=[], history=[], note="无法读取插件快照")
            settings = dict(panels=[], writable=False)
            workspace = dict(api=2, pages=[], actions=[], resources=[], preview=False)
        row.pop("revision", None)
        return dict(
            game=game,
            api=self.host.plugins[game].version_api,
            plugin_version=self.versions.get(game, "1.0.0"),
            game_name=self.labels.get(game, "演示果园"),
            claim=self.claims[key],
            device=self.host.devices()[key],
            phase=row["phase"],
            occupied=bool(self.node.records[key].token),
            row=row,
            granted=plan["granted"],
            epoch=plan["epoch"],
            released=plan.get("released", ""),
            fault=fault,
            state=state,
            settings=settings,
            workspace=workspace,
            simulation=self.host.demo,
            access=access,
            controllable=capable,
        )

    def packet(self):
        with self.lock:
            s = self.store.read()
            items = {r["id"]: self._item(r, s["plans"][r["id"]]) for r in self.host.public()["profiles"]}
            with self.store.transaction() as (s, db):
                for key, item in items.items():
                    lines = [line["text"] for line in item["state"].get("logs", [])[-60:]]
                    old = self.last_logs.get(key, [])
                    overlap = next(
                        (n for n in range(min(len(old), len(lines)), 0, -1) if old[-n:] == lines[:n]), 0
                    )
                    for line in lines[overlap:]:
                        self.event(s, db, key, line)
                    self.last_logs[key] = lines
                s["counter"] += 1
                events = Store.events(db, self.name, s["cursor"])
                return dict(
                    protocol=PROTOCOL,
                    node=self.name,
                    boot=self.boot,
                    counter=s["counter"],
                    slots=self.node.policy.slots,
                    items=items,
                    maintenance=(self.root / "PAUSE").exists(),
                    metrics=self.metrics.sample(self.root),
                    events=events,
                    receipts=list(s["out"].values())[:8],
                )

    def link(self):
        return Link(self.root, self.conf["address"], self.conf["port"])

    def sync(self):
        link = self.link()
        delay = 0.5
        while not self.stop.is_set():
            try:
                reply = link.exchange(self.packet())
                if self.stop.is_set():
                    return
                self.accept(reply)
                delay = 0.5
            except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
                logging.warning("主控同步失败，继续本地计划 (%s)", type(exc).__name__)
                delay = min(delay * 2, 5)
            except Exception as exc:
                self.failed = exc
                self.stop.set()
                return
            self.stop.wait(delay)

    def run(self, stop):
        with self.opened(reconnect=True):
            worker = threading.Thread(target=self.sync, daemon=True)
            worker.start()
            try:
                while not stop.wait(0.5):
                    if not worker.is_alive():
                        raise RuntimeError("同步线程已退出") from self.failed
                    self.enforce()
            finally:
                self.stop.set()
                worker.join()
                if not self.host.demo:
                    drain(self.node)
