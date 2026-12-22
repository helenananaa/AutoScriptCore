"""Single controller. Only a matched, durable release advances account ownership."""

import json
import re
import secrets
import time
from uuid import uuid4

from autoscript_core.agent.model import AgentError, identifier, require
from autoscript_core.agent.state import fingerprint
from autoscript_host.plugins import Registry
from autoscript_host.sdk import validate_changes
from autoscript_host.sdk_v3 import check_request

from .storage import Store, encode
from .transport import PROTOCOL, digest

TIMEOUT = 6


def online(peer):
    return not peer["revoked"] and 0 <= time.time() - peer.get("seen", 0) < TIMEOUT


def app_binding(peer, item, owner):
    return fingerprint([peer["boot"], item["claim"], owner["epoch"], item["row"]["app"]["revision"]])


def locate(doc, identifier):
    name, sep, key = identifier.partition(".")
    peer = doc["peers"].get(name)
    require(sep and peer and key in peer.get("items", {}), "节点或实例不存在")
    item = peer["items"][key]
    return peer, item, doc["owners"][item["claim"]]


def pair(store, name, cert, slots):
    require(
        identifier(name) and name == name.lower() and type(slots) is int and 1 <= slots <= 64,
        "节点名或额度无效",
    )
    pin = digest(cert)
    with store.transaction() as (s, _):
        peers = s["peers"]
        require(name not in peers and all(n["pin"] != pin for n in peers.values()), "节点身份已使用")
        require(
            sum(p["slots"] for p in peers.values()) + slots <= s["capacity"],
            "已超过全局容量，失联节点仍保留额度",
        )
        peers[name] = dict(cert=cert, pin=pin, slots=slots, revoked=False, counter=0, items={}, cursor=0)


def revoke(store, name):
    with store.transaction() as (s, _):
        require(name in s["peers"], "未知节点")
        s["peers"][name]["revoked"] = True
        for cmd in s["commands"].values():
            if cmd["node"] == name and cmd["status"] == "pending":
                cmd.update(status="uncertain", error="身份已撤销，结果须现场核实")


def _targets(doc, origin, item):
    for name, peer in doc["peers"].items():
        if online(peer) and not peer.get("maintenance"):
            for key, other in peer["items"].items():
                if (
                    name + "." + key != origin
                    and item["claim"] == other["claim"]
                    and item["game"] == other["game"]
                    and item["api"] == other["api"]
                    and item["row"].get("app") == other["row"].get("app")
                    and item["plugin_version"] == other["plugin_version"]
                    and item["simulation"] == other["simulation"]
                    and other["phase"] == "paused"
                    and not other["occupied"]
                    and not other.get("fault")
                    and not other["granted"]
                    and other["controllable"]
                ):
                    yield name + "." + key


def migrate(store, source, target, epoch):
    with store.transaction() as (s, _):
        peer, item, owner = locate(s, source)
        require(
            online(peer)
            and owner["holder"] == source
            and owner["epoch"] == epoch
            and not owner["target"]
            and item["granted"]
            and item["epoch"] == epoch,
            "归属已变化或源节点失联",
        )
        require(target in _targets(s, source, item), "目标未就绪或账号及插件不匹配")
        owner["target"] = target
        owner["transfer"] = uuid4().hex
        for cmd in s["commands"].values():
            if cmd["instance"] == source and cmd["status"] == "pending":
                cmd.update(status="uncertain", error="迁移已冻结操作，请核实执行结果")
        return {"message": "已冻结源实例，等待交接回执。目标接收后默认暂停。"}


class Master:
    cluster = True
    node = None
    demo = False
    groups = {}
    plugins = {}
    manage_plugins = False

    def __init__(self, folder):
        self.store = Store(folder)
        self.registry = Registry(self.store.root / "plugins")
        self.session = secrets.token_urlsafe(32)
        self.controls = self
        with self.store.transaction() as (s, _):
            for peer in s["peers"].values():
                peer["seen"] = 0

    def trusted(self):
        return [p["cert"] for p in self.store.read()["peers"].values() if not p["revoked"]]

    def exchange(self, pin, packet):
        name = packet["node"]
        with self.store.transaction() as (s, db):
            peer = s["peers"].get(name)
            require(peer and not peer["revoked"] and peer["pin"] == pin, "未授权节点")
            require(
                packet["protocol"] == PROTOCOL
                and packet["slots"] == peer["slots"]
                and type(packet["counter"]) is int
                and packet["counter"] > peer["counter"],
                "额度或序号不匹配",
            )
            items = packet["items"]
            require(type(items) is dict and 1 <= len(items) <= 128, "节点清单无效")
            require(
                sum(bool(i.get("occupied")) for i in items.values()) <= peer["slots"],
                "节点报告超过授权容量",
            )
            claims = set()
            for key, item in items.items():
                claim = item["claim"]
                require(
                    identifier(key)
                    and identifier(item["game"])
                    and item["api"] in (2, 3)
                    and isinstance(item.get("plugin_version"), str)
                    and item["phase"] == item["row"]["phase"]
                    and item["game"] == item["row"]["game"]
                    and item["row"]["id"] == key
                    and item["phase"]
                    in (
                        "paused",
                        "failed",
                        "queued",
                        "busy",
                        "sleeping",
                        "idle",
                        "blocked",
                        "draining",
                        "starting",
                    )
                    and type(item["occupied"]) is bool
                    and item["occupied"]
                    == (item["phase"] in ("busy", "idle", "blocked", "draining", "starting"))
                    and re.fullmatch("[0-9a-f]{64}", claim)
                    and claim not in claims,
                    "实例或接口无效",
                )
                app = item["row"].get("app")
                if item["api"] == 3:
                    require(
                        type(app) is dict
                        and set(app) == {"mode", "methods", "revision"}
                        and app["mode"] in ("components", "custom")
                        and type(app["methods"]) is list
                        and re.fullmatch("[0-9a-f]{64}", app["revision"]),
                        "节点应用声明无效",
                    )
                else:
                    require(app is None, "v2 实例不能声明应用")
                claims.add(claim)
                identity = name + "." + key
                owner = s["owners"].setdefault(
                    claim, dict(holder=identity, epoch=1, target="", transfer="")
                )
                if (
                    owner["holder"] == identity
                    and owner["target"]
                    and item["released"] == owner["transfer"]
                    and item["epoch"] == owner["epoch"]
                    and item["phase"] == "paused"
                    and not item["occupied"]
                ):
                    s["history"].append(
                        dict(
                            source=identity,
                            target=owner["target"],
                            at=time.time(),
                            epoch=owner["epoch"],
                            transfer=owner["transfer"],
                        )
                    )
                    owner.update(holder=owner["target"], epoch=owner["epoch"] + 1, target="", transfer="")
            identity_map = {k: (i["game"], i["claim"], i["simulation"]) for k, i in items.items()}
            previous = {k: (i["game"], i["claim"], i["simulation"]) for k, i in peer["items"].items()}
            require(not previous or previous == identity_map, "已配对节点的账号绑定已改变")
            peer.update(
                items=items,
                boot=packet["boot"],
                counter=packet["counter"],
                seen=time.time(),
                metrics=packet["metrics"],
                maintenance=packet["maintenance"],
            )
            for event in packet["events"]:
                seq = event["seq"]
                require(
                    type(seq) is int
                    and seq > 0
                    and isinstance(event["text"], str)
                    and len(event["text"]) <= 2048,
                    "事件无效",
                )
                if seq > peer["cursor"]:
                    if seq != peer["cursor"] + 1:
                        peer["gap"] = seq
                    Store.append(db, name, event)
                    peer["cursor"] = seq
            # Keep the hot overview bounded. IDs already accepted by a Node remain
            # in its durable deduplication table.
            old = [
                cid
                for cid, cmd in s["commands"].items()
                if cmd["status"] != "pending" and cmd["created"] < time.time() - 3600
            ]
            for cid in old[:-250]:
                del s["commands"][cid]
                db.execute("DELETE FROM receipts WHERE id=?", (cid,))
            ack = []
            for receipt in packet["receipts"]:
                cid = receipt["id"]
                cmd = s["commands"].get(cid)
                if cmd and cmd["node"] == name and cmd["status"] == "pending":
                    require(receipt["status"] in ("done", "error", "uncertain"), "无效回执")
                    cmd.update(status=receipt["status"], error=receipt.get("error", ""), ended=time.time())
                    cmd.pop("payload", None)
                    db.execute(
                        "INSERT OR REPLACE INTO receipts VALUES(?,?)",
                        (cid, encode(receipt.get("result", {}))),
                    )
                ack.append(cid)
            plans = {}
            for key, item in items.items():
                owner = s["owners"][item["claim"]]
                held = owner["holder"] == name + "." + key
                plans[key] = dict(
                    claim=item["claim"],
                    epoch=owner["epoch"],
                    granted=held and not owner["target"],
                    release=owner["transfer"] if held else "",
                )
            pending = []
            for cmd in s["commands"].values():
                if cmd["node"] != name or cmd["status"] != "pending":
                    continue
                if cmd["until"] and time.time() > cmd["until"]:
                    cmd.update(status="uncertain", error="请求超时，请核实节点回执")
                else:
                    pending.append(cmd)
            pending.sort(key=lambda c: c["op"] != "pause")
            return dict(
                protocol=PROTOCOL,
                node=name,
                counter=packet["counter"],
                plans=plans,
                commands=pending[:8],
                ack=ack,
                cursor=peer["cursor"],
            )

    def public(self):
        s = self.store.read()
        rows, nodes, games, devices = [], [], {}, {}
        versions = {}
        for name, peer in s["peers"].items():
            live = online(peer)
            info = dict(
                id=name,
                online=live,
                revoked=peer["revoked"],
                seen=peer.get("seen"),
                slots=peer["slots"],
                metrics=peer.get("metrics", {}),
                events=peer["cursor"],
                gap=peer.get("gap"),
                used=0,
                maintenance=peer.get("maintenance", False),
                games=[],
                plugin_api={},
            )
            nodes.append(info)
            for key, item in peer["items"].items():
                full = name + "." + key
                game = item["game"]
                games[game] = item["game_name"]
                versions[game] = max(item["api"], versions.get(game, 0))
                info["plugin_api"][game] = item["api"]
                if game not in info["games"]:
                    info["games"].append(game)
                devices[full] = item["device"]
                info["used"] += int(item["occupied"])
                owner = s["owners"][item["claim"]]
                held = owner["holder"] == full
                state = (
                    "待命"
                    if not held
                    else "交接中"
                    if owner["target"]
                    else "已分配"
                    if owner["epoch"] == item["epoch"] and item.get("granted")
                    else "同步中"
                )
                pending = [
                    c["op"]
                    for c in s["commands"].values()
                    if c["instance"] == full and c["status"] == "pending"
                ]
                row = dict(
                    item["row"],
                    id=full,
                    node_id=name,
                    game=game,
                    online=live,
                    ownership=state,
                    owner=owner["holder"],
                    epoch=owner["epoch"],
                    targets=list(_targets(s, full, item)) if live and state == "已分配" else [],
                    pending=pending,
                    simulation=item["simulation"],
                    can_resume=bool(
                        item["access"] and item["access"]["action"] == "resume" and not peer["maintenance"]
                    ),
                    plugin_version=item["plugin_version"],
                    config_version=(item["settings"].get("revision") or "")[:8],
                    fault=item["fault"],
                    queue_control=state == "已分配" and not peer["revoked"] and item["controllable"],
                )
                if item["api"] == 3:
                    row["app"] = dict(row["app"], binding=app_binding(peer, item, owner))
                rows.append(row)
        return dict(
            version=1,
            cluster=True,
            node="Master",
            nodes=nodes,
            profiles=rows,
            slots=s["capacity"],
            used=sum(p["used"] for p in nodes),
            closing=False,
            games=games,
            devices=devices,
            plugin_api=versions,
            native={},
            demo=False,
            policy=None,
            session=self.session,
            migrations=s["history"][-20:],
            operations=[
                {k: c[k] for k in ("id", "instance", "op", "status", "created")}
                for c in list(s["commands"].values())[-25:]
            ],
        )

    def instance(self, key, section):
        s = self.store.read()
        peer, item, owner = locate(s, key)
        writable = (
            online(peer)
            and not peer["maintenance"]
            and owner["holder"] == key
            and not owner["target"]
            and item["granted"]
            and owner["epoch"] == item["epoch"]
        )
        if section == "control":
            require(
                not peer["revoked"] and owner["holder"] == key and not owner["target"] and item["granted"],
                "此账号未分配给该节点",
            )
            access = item["access"]
            require(
                access and ((online(peer) and not peer["maintenance"]) or access["action"] == "pause"),
                "仅支持在线操作或提交暂停意图",
            )
            return dict(
                access,
                id=key,
                confirmation=access["confirmation"]
                if online(peer)
                else "节点失联。暂停将在重连后送达，当前任务可能仍在运行。",
            )
        require(section in ("settings", "workspace", "state"), "视图不存在")
        doc = item[section]
        if section == "settings" and not writable:
            return dict(doc, writable=False, note="离线快照或账号未分配，配置只读")
        if section == "workspace" and not writable:
            return dict(doc, preview=False, actions=[])
        return doc

    def events(self, node, after):
        with self.store.transaction() as (s, db):
            require(node in s["peers"], "节点不存在")
            return dict(events=Store.events(db, node, after), cursor=s["peers"][node]["cursor"])

    def application(self, key):
        peer, item, _ = locate(self.store.read(), key)
        game = item["game"]
        require(item["api"] == 3 and not peer["revoked"], "该节点没有可用应用")
        require(game not in self.registry.state["disabled"], "请在主控启用应用")
        package = self.registry.package(game)
        require(package.describe() == item["row"]["app"], "主控与节点的应用包不一致")
        return package

    def compute(self, key, revision, request):
        self.application(key)
        return self._request(key, "compute", revision, request)

    def _request(self, key, op, revision, changes=None):
        cid = uuid4().hex
        with self.store.transaction() as (s, _):
            peer, item, owner = locate(s, key)
            require(
                not peer["revoked"]
                and owner["holder"] == key
                and owner["epoch"] == item["epoch"]
                and item["granted"]
                and not owner["target"],
                "实例归属已变化",
            )
            live = online(peer)
            require((live and not peer["maintenance"]) or op == "pause", "节点失联，仅允许提交暂停意图")
            if op == "compute":
                require(item["api"] == 3 and revision == app_binding(peer, item, owner), "应用会话已过期")
                app = item["row"]["app"]
                revision = app["revision"]
                check_request(app, revision, changes)
            elif op in ("resume", "pause"):
                access = item["access"]
                require(
                    access and access["action"] == op and access["revision"] == revision,
                    "控件已失效，请重新确认",
                )
            else:
                doc = item["settings"]
                require(revision and revision == doc.get("revision"), "配置已变化，请刷新")
                require(type(changes) is list, "草稿格式错误")
                if op == "settings" or changes:
                    validate_changes(
                        dict(doc, writable=op == "preview" or doc["writable"]), revision, changes
                    )
                require(op == "settings" or item["workspace"]["preview"], "实例不支持试算")
            for c in s["commands"].values():
                if c["instance"] == key and c["status"] == "pending":
                    if op == "pause" and c["op"] == "resume":
                        c.update(status="uncertain", error="收到暂停请求，请核对现场")
                    else:
                        require(op == "pause" and c["op"] != "pause", "已有未完成的请求")
            stamp = time.time()
            s["commands"][cid] = dict(
                id=cid,
                node=peer_id(key),
                instance=key,
                op=op,
                created=stamp,
                payload=dict(revision=revision, changes=changes),
                epoch=owner["epoch"],
                boot=peer["boot"],
                until=0 if op == "pause" else stamp + (6 if op == "compute" else 60),
                status="pending",
            )
        if not live:
            return {"message": "暂停待送达，节点重连并释放后才会显示已暂停", "command": cid}
        until = time.monotonic() + (48 if op == "preview" else 7)
        while time.monotonic() < until:
            time.sleep(0.12)
            with self.store.transaction() as (s, db):
                cmd = s["commands"][cid]
                if cmd["status"] != "pending":
                    require(cmd["status"] == "done", cmd.get("error") or "操作结果待核实")
                    return json.loads(
                        db.execute("SELECT body FROM receipts WHERE id=?", (cid,)).fetchone()[0]
                    )
        if op == "pause":
            return {"message": "正在等待节点确认交接", "command": cid}
        raise AgentError("尚未收到结果，请核对节点状态，勿重复提交")

    def execute(self, key, action, revision):
        require(action in ("resume", "pause"), "不支持该操作")
        return self._request(key, action, revision)

    def preview(self, key, revision, changes):
        return self._request(key, "preview", revision, changes)

    def save(self, key, revision, changes):
        return self._request(key, "settings", revision, changes)


def peer_id(key):
    return key.partition(".")[0]
