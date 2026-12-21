"""User-session demo: WSL2 hosts the controller and one agent, Windows hosts the other.
Only public certificates cross the OS boundary. No privileged service installation.
"""

import argparse
import json
import os
import subprocess as sp
import sys
import time
import webbrowser
from pathlib import Path
from urllib.request import Request, urlopen

PROJECT = Path(__file__).resolve().parents[1]
WEB = "http://127.0.0.1:25670"
MOD = ["-B", "-m", "autoscript_host.cluster"]


def wait(check):
    for _ in range(100):
        try:
            if check():
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError("等待服务超时，请检查 WSL 用户服务日志和 Windows 节点日志")


def overview():
    with urlopen(Request(WEB + "/api/overview", headers={"X-ALAS-Client": "1"}), timeout=2) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--distro", default="Ubuntu-22.04")
    parser.add_argument("--no-open", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stop", action="store_true")
    group.add_argument("--stop-master", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("请在 Windows 下启动")
    win = Path(os.environ["LOCALAPPDATA"]) / "AutoScript" / "cluster-demo"
    os.environ.update(PYTHONPATH=os.pathsep.join([str(PROJECT), str(PROJECT / "src")]), PYTHONUTF8="1")

    def run(*cmd):
        return sp.check_output(cmd, cwd=PROJECT, encoding="utf-8", timeout=45).strip()

    def linux(*cmd):
        return run("wsl.exe", "-d", args.distro, "--exec", *cmd)

    code = linux("wslpath", "-u", str(PROJECT))
    state = linux("printenv", "HOME") + "/.local/state/autoscript-demo"
    master = state + "/master"
    agent = state + "/wsl"

    def native(*cmd):
        return run(sys.executable, *MOD, *cmd, "--home", str(win))

    def cli(*cmd):
        return linux("env", "PYTHONPATH=" + code + "/src", "/usr/bin/python3", *MOD, *cmd)

    def exists(path):
        return (
            linux("sh", "-c", 'test -f "$1" && echo yes || echo no', "sh", path + "/cluster.sqlite3")
            == "yes"
        )

    def active(path):
        return json.loads(cli("status", "--home", path))["running"]

    if args.stop or args.stop_master:
        for path in [master, agent] if args.stop else [master]:
            if exists(path) and active(path):
                cli("stop", "--home", path)
                wait(lambda path=path: not active(path))
        if args.stop and (win / "cluster.sqlite3").exists():
            native("stop")
            wait(lambda: not json.loads(native("status"))["running"])
        print("已停止所选演示服务")
        return
    linux("/usr/bin/python3", "-c", "import fastapi,uvicorn")
    linux("systemctl", "--user", "is-active", "default.target")
    if not exists(master):
        if (win / "cluster.sqlite3").exists() or exists(agent):
            raise RuntimeError("演示主控状态丢失，拒绝覆盖现有节点身份")
        cli("init-master", "--home", master, "--slots", "2")
    if not (win / "cluster.sqlite3").exists():
        from autoscript_host.plugins import Registry

        reg = Registry(PROJECT / ".cluster-demo-registry", v2=("alas", "apas"))
        games = [k for k in ("apas", "alas") if reg.available(k)]
        pub = win.parent / "cluster-demo-master.crt"
        pub.parent.mkdir(parents=True, exist_ok=True)
        pub.write_text(linux("cat", master + "/identity.crt") + "\n", encoding="ascii")
        native("init-node", "--cert", str(pub), "--name", "windows", "--games", *games, "orchard")
    if not exists(agent):
        cli("init-node", "--home", agent, "--cert", master + "/identity.crt", "--name", "wsl")
    for name, public in (
        ("windows", linux("wslpath", "-u", str(win / "identity.crt"))),
        ("wsl", agent + "/identity.crt"),
    ):
        current = json.loads(cli("status", "--home", master))
        if name not in current["paired"]:
            cli("pair", "--home", master, "--name", name, "--cert", public)

    def start(role, path):
        if not active(path):
            # Keep a real WSL client attached to each service. Idle WSL releases
            # the VM even when a detached systemd unit is still running.
            cmd = [
                "wsl.exe",
                "-d",
                args.distro,
                "--exec",
                "/bin/sh",
                "-c",
                'unit="$1"; shift; systemd-run --user --collect --unit="$unit" "$@" || exit 1; '
                'while systemctl --user show -p ActiveState --value "$unit" | grep -Eq "^(active|activating|deactivating)$"; do sleep 3; done',
                "autoscript-demo",
                "autoscript-demo-" + role,
                "--quiet",
                "--working-directory=" + code,
                "--setenv=PYTHONPATH=" + code + "/src",
                "-p",
                "Restart=on-failure",
                "-p",
                "RestartSec=3",
                "-p",
                "UMask=0077",
                "/usr/bin/python3",
                *MOD,
                role,
                "--home",
                path,
            ]
            with (win / "wsl-services.log").open("ab") as log:
                proc = sp.Popen(
                    cmd,
                    cwd=PROJECT,
                    stdin=sp.DEVNULL,
                    stdout=log,
                    stderr=log,
                    creationflags=sp.CREATE_NO_WINDOW | sp.CREATE_NEW_PROCESS_GROUP,
                )

            def started():
                if proc.poll() is not None:
                    raise RuntimeError("WSL 服务启动失败，请查看 wsl-services.log")
                return active(path)

            wait(started)

    start("master", master)
    wait(lambda: overview().get("cluster"))
    if not json.loads(native("status"))["running"]:
        with (win / "service.log").open("ab") as log:
            sp.Popen(
                [sys.executable, *MOD, "node", "--home", str(win)],
                cwd=PROJECT,
                stdin=sp.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=sp.CREATE_NO_WINDOW | sp.CREATE_NEW_PROCESS_GROUP,
            )
    wait(lambda: any(p["node_id"] == "windows" for p in overview()["profiles"]))
    start("node", agent)
    wait(lambda: len([n for n in overview()["nodes"] if n["online"]]) == 2)
    print(WEB + "/#windows.farm/devices")
    if not args.no_open:
        webbrowser.open(WEB + "/#windows.farm/devices")


if __name__ == "__main__":
    sys.path.insert(0, str(PROJECT))
    main()
