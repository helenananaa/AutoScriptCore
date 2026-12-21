"""python -m autoscript_host --demo"""

import argparse
import json
import socket
import sys
import webbrowser
from pathlib import Path
from threading import Timer

from autoscript_core import AgentError

from .node_config import preflight
from .service import configured, serve_host


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "cluster":
        from .cluster.__main__ import main as cluster_main

        return cluster_main(argv[1:])
    if argv and argv[0] == "plugins":
        from .plugins import main as plugins_main

        return plugins_main(argv[1:])
    parser = argparse.ArgumentParser(description="AutoScript 本机控制台 · 只监听 127.0.0.1")
    parser.add_argument("--plugins-dir", type=Path)
    parser.add_argument(
        "--sdk-v2",
        action="append",
        default=[],
        choices=("alas", "apas"),
        help="显式选择内置插件的 core_plugin_v2 模块，可重复指定",
    )
    parser.add_argument(
        "--manage-plugins", action="store_true", help="允许网页切换已安装插件，下次启动生效"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="两种游戏共享模拟节点")
    source.add_argument("--node", type=Path, help="本机受信任的节点配置，默认只做预检")
    source.add_argument("--tui", action="store_true", help="连接统一控制台")
    source.add_argument("--observe", action="store_true", help="仅观测既有实例，不启动游戏")
    parser.add_argument("--bundle", action="append", help="观测 ALAS 托管包 [别名=]目录")
    observation = parser.add_mutually_exclusive_group()
    observation.add_argument("--file", type=Path, help="观测 APAS 离线家园快照")
    observation.add_argument("--serial", action="append", help="观测已在运行的 APAS [别名=]设备")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--run", action="store_true", help="允许节点执行托管计划")
    action.add_argument("--reconcile", metavar="ID", help="核验并释放遗留占用，不启动游戏")
    parser.add_argument("--port", default=25570, type=int)
    parser.add_argument("--slots", type=int, choices=(1, 2, 3), help="演示并发数")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--api-only", action="store_true", help="无需构建 Web，仍可连接终端")
    parser.add_argument("--control", action="store_true", help="TUI 允许确认后操作托管队列和编辑配置")
    parser.add_argument("--snapshot", action="store_true", help="TUI 读取一次公开状态")
    parser.add_argument("--repo", type=Path)
    parser.add_argument(
        "--manage-mumu",
        action="append",
        type=int,
        default=[],
        metavar="INDEX",
        help="逐个指定已关机的 MuMu，授权按配置启动、交接后停机及到期重启",
    )
    parser.add_argument("--manager", default="MuMuManager.exe")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--settings-dir", type=Path)
    parser.add_argument(
        "--resume", action="append", default=[], metavar="ID", help="启动时恢复已暂停的实例"
    )
    parser.add_argument("--timeout", default=180, type=int)
    parser.add_argument("--null-render", action="store_true", help="授权 APAS 的空渲染与家园导航")
    args = parser.parse_args(argv)
    if args.observe != bool(args.bundle or args.serial or args.file):
        parser.error("--observe 需要 --bundle、--serial 或 --file，不能与托管或演示混用")
    if not 1024 <= args.port <= 65535:
        parser.error("端口范围为 1024–65535")
    if args.resume and not args.run:
        parser.error("--resume 需要 --node 和 --run")
    if args.snapshot:
        # The v2 terminal launcher supplies --control, but a snapshot is always read-only.
        args.control = False
    if args.tui and args.api_only:
        parser.error("请核对终端选项")
    if not args.node and (
        args.manage_mumu or args.null_render or args.run or args.reconcile or args.settings_dir
    ):
        parser.error("设备授权只允许本机节点使用")
    if args.slots and not args.demo or not args.tui and (args.control or args.snapshot):
        parser.error("请核对演示或 TUI 参数")
    if args.open and (args.tui or args.api_only or args.node and not args.run):
        parser.error("只有 Web 服务能打开网页")
    if args.null_render and not args.manage_mumu:
        parser.error("空渲染需要明确授权 MuMu 编号")
    try:
        if args.tui:
            from .terminal import connect

            return connect(args)
        if args.node and not args.run:
            node, _ = configured(args)
            if args.reconcile:
                with node.open(recovery_only=True):
                    node.reconcile(args.reconcile)
                    print(json.dumps(node.status(), ensure_ascii=False))
                return 0
            result = preflight(node)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(any(not r["ready"] for r in result["profiles"]))

        import uvicorn

        from .server import create_app

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", args.port))
            sock.listen()
            with serve_host(args) as host:
                app = create_app(host, args.port, api_only=args.api_only)
                url = f"http://127.0.0.1:{args.port}/"
                print(f"AutoScript · {url} · Ctrl+C 协作退出", flush=True)
                server = uvicorn.Server(
                    uvicorn.Config(
                        app,
                        host="127.0.0.1",
                        port=args.port,
                        proxy_headers=False,
                        access_log=False,
                        ws="websockets-sansio",
                        ws_max_size=16384,
                        timeout_graceful_shutdown=3,
                    )
                )
                if args.open:
                    Timer(0.75, webbrowser.open, args=[url]).start()
                server.run(sockets=[sock])
    except AgentError as exc:
        parser.error(str(exc))
    except (ValueError, TypeError, KeyError, RecursionError):
        parser.error("本机配置或插件注册表无效")
    except OSError:
        parser.error("本机端口或节点文件不可用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
