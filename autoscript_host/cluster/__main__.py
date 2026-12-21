"""Explicit cluster roles. The original autoscript_host --node mode is unchanged."""

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from autoscript_core.agent.model import AgentError, identifier, require
from autoscript_core.agent.state import atomic_json, lease
from autoscript_host.plugins import document

from .agent import Agent
from .master import Master, migrate, pair, revoke
from .storage import Store
from .transport import certificate, digest, listen


def init(folder, role):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not any(folder.iterdir()), "新身份需要空目录")
    certificate(folder, role == "master")
    store = Store(folder, create=True)
    with store.transaction() as (s, _):
        s.update(role=role)
    return store


def init_master(folder, capacity):
    require(1 <= capacity <= 4096, "全局容量无效")
    store = init(folder, "master")
    with store.transaction() as (s, _):
        s.update(capacity=capacity, peers={}, owners={}, commands={}, history=[])
    return store


def init_node(
    folder,
    cert,
    *,
    name,
    address="127.0.0.1",
    port=25671,
    slots=1,
    account="orchard",
    realm="default",
    games=("orchard",),
    config=None,
    repo=None,
    mumu=(),
    manager="MuMuManager.exe",
    adb="adb",
    null_render=False,
):
    require(
        identifier(name)
        and name == name.lower()
        and identifier(realm)
        and identifier(account)
        and 1 <= slots <= 64,
        "节点标识、区服、账号或容量无效",
    )
    require(config or not (mumu or null_render or repo), "演示节点不得配置实机参数")
    if config:
        raw = document(config)
        require(
            raw["node"] == name and raw["policy"].get("slots", 1) == slots, "节点名或槽位与本机配置不一致"
        )
        games = sorted({p["game"] for p in raw["profiles"]})
        require("orchard" not in games, "果园仅供演示")
    digest(cert)
    store = init(folder, "node")
    (folder / "master.crt").write_text(cert, encoding="ascii")
    atomic_json(
        folder / "node.json",
        dict(
            name=name,
            address=address,
            port=port,
            slots=slots,
            account=account,
            realm=realm,
            games=list(games),
            config=str(config.resolve()) if config else None,
            repo=str(repo.resolve()) if repo else None,
            mumu=list(mumu),
            manager=manager,
            adb=adb,
            null_render=null_render,
        ),
    )
    with store.transaction() as (s, _):
        s.update(counter=0, applied=0, seq=0, cursor=0, plans={}, out={}, pauses={}, inflight=[])
    return store


def serve(master, bind, port, web, stop):
    import uvicorn

    from autoscript_host.server import create_app

    server = uvicorn.Server(
        uvicorn.Config(
            create_app(master, web),
            host="127.0.0.1",
            port=web,
            access_log=False,
            proxy_headers=False,
            ws="none",
            log_level="warning",
        )
    )
    with listen(master, bind, port):

        def monitor():
            stop.wait()
            server.should_exit = True

        threading.Thread(target=monitor, daemon=True).start()
        print(f"Master http://127.0.0.1:{web}   TLS {bind}:{port}", flush=True)
        server.run()


def run_role(folder, role, bind, port, web, allow_run):
    require(Store(folder).read()["role"] == role, "目录与服务角色不符")
    stop = threading.Event()

    def stopping(*_):
        stop.set()

    def watch():
        while not stop.wait(0.4):
            if (folder / "STOP").exists():
                stopping()

    with lease(folder / "service.lock"):
        (folder / "STOP").unlink(missing_ok=True)
        signal.signal(signal.SIGTERM, stopping)
        signal.signal(signal.SIGINT, stopping)
        threading.Thread(target=watch, daemon=True).start()
        try:
            if role == "node":
                require(
                    allow_run or not document(folder / "node.json")["config"], "实机节点需显式 --allow-run"
                )
                Agent(folder).run(stop)
            else:
                serve(Master(folder), bind, port, web, stop)
        finally:
            stopping()


def standalone(folder, args):
    master, node = folder / "master", folder / "node"
    if not master.exists():
        store = init_master(master, args.slots)
        init_node(
            node,
            (master / "identity.crt").read_text(),
            name="local",
            port=args.port,
            slots=args.slots,
            games=args.games,
        )
        pair(store, "local", (node / "identity.crt").read_text(), args.slots)
    require(document(node / "node.json")["port"] == args.port, "请使用首次启动时的节点通信端口")
    if not running(node):
        kw = (
            {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
            if os.name == "nt"
            else {"start_new_session": True}
        )
        with (node / "service.log").open("ab") as log:
            child = subprocess.Popen(
                [sys.executable, "-m", "autoscript_host.cluster", "node", "--home", str(node)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                **kw,
            )
        for _ in range(50):
            if running(node):
                break
            require(child.poll() is None, "节点未启动，请查看 service.log")
            time.sleep(0.1)
        require(running(node), "等待节点启动超时")
    print("关闭 Master 后节点继续运行。停止节点使用 cluster stop --home", node, flush=True)
    run_role(master, "master", "127.0.0.1", args.port, args.web, False)


def running(folder):
    try:
        with lease(folder / "service.lock"):
            return False
    except AgentError:
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="AutoScript Master / 自治节点")
    parser.add_argument(
        "role",
        choices=[
            "init-master",
            "init-node",
            "pair",
            "revoke",
            "node",
            "master",
            "standalone",
            "status",
            "stop",
            "pause",
            "unlock",
            "move",
        ],
    )
    parser.add_argument("--home", type=Path, required=True, help="此角色独占的本机状态目录")
    parser.add_argument("--name")
    parser.add_argument("--cert", type=Path, help="对端公开的 identity.crt")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--address", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=25671, help="节点 mTLS 端口")
    parser.add_argument("--web", type=int, default=25670)
    parser.add_argument("--slots", type=int, default=1)
    parser.add_argument("--account", default="orchard", help="果园示例的稳定账号别名")
    parser.add_argument("--realm", default="default", help="同账号在不同执行机必须使用相同区服标识")
    parser.add_argument("--games", nargs="+", default=["orchard"])
    parser.add_argument("--config", type=Path, help="本地托管节点文件，省略则使用模拟驱动")
    parser.add_argument("--allow-run", action="store_true", help="允许执行本地配置的托管计划")
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--manage-mumu", action="append", type=int, default=[])
    parser.add_argument("--manager", default="MuMuManager.exe")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--null-render", action="store_true")
    parser.add_argument("--source")
    parser.add_argument("--target")
    parser.add_argument("--epoch", type=int)
    args = parser.parse_args(argv)
    folder = args.home.expanduser().resolve()
    role = args.role
    try:
        require(
            1024 <= args.web <= 65535 and 1024 <= args.port <= 65535 and args.web != args.port, "端口无效"
        )
        if role == "standalone":
            require(not args.config, "standalone 仅支持模拟插件，托管请独立启动 node")
            standalone(folder, args)
            return
        if role in ("node", "master"):
            run_role(folder, role, args.bind, args.port, args.web, args.allow_run)
            return
        if role in ("pair", "init-node"):
            require(args.name and args.cert, "需要 --name 和 --cert")
            cert = args.cert.read_text(encoding="ascii")
        if role == "init-master":
            init_master(folder, args.slots)
        elif role == "init-node":
            init_node(
                folder,
                cert,
                name=args.name,
                address=args.address,
                port=args.port,
                slots=args.slots,
                account=args.account,
                realm=args.realm,
                games=args.games,
                config=args.config,
                repo=args.repo,
                mumu=args.manage_mumu,
                manager=args.manager,
                adb=args.adb,
                null_render=args.null_render,
            )
        else:
            store = Store(folder)
            state = store.read()
            kind = state["role"]
            if role == "status":
                keys = (
                    ("seq", "applied", "cursor", "plans", "pauses")
                    if kind == "node"
                    else ("capacity", "owners", "history")
                )
                print(
                    json.dumps(
                        dict(
                            role=kind,
                            running=running(folder),
                            paired=list(state.get("peers", {})),
                            **{k: state[k] for k in keys},
                        ),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            elif role == "stop":
                (folder / "STOP").touch()
            elif role in ("pause", "unlock"):
                require(kind == "node", "请指定执行节点")
                if role == "pause":
                    (folder / "PAUSE").touch()
                else:
                    (folder / "PAUSE").unlink(missing_ok=True)
            else:
                require(kind == "master", "请指定主控")
                if role == "pair":
                    pair(store, args.name, cert, args.slots)
                elif role == "revoke":
                    revoke(store, args.name)
                elif role == "move":
                    require(args.source and args.target and args.epoch, "需要源、目标和当前分配版本")
                    print(migrate(store, args.source, args.target, args.epoch)["message"])
            return
        print("身份已建立，公开证书指纹", digest((folder / "identity.crt").read_text()))
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
