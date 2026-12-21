"""Windows + Ubuntu WSL2 NAT rehearsal. Runs only disposable orchard fixtures."""

import json
import os
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[1]
WSL = ["wsl.exe", "-d", "Ubuntu-22.04", "--exec"]
MODULE = ["-B", "-m", "autoscript_host.cluster"]


def run(*cmd):
    return sp.check_output(cmd, cwd=PROJECT, text=True, encoding="utf8", timeout=30).strip()


def linux(*cmd):
    return run(*WSL, *cmd)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(fn, seconds=25):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            value = fn()
            if value:
                return value
        except OSError:
            pass
        time.sleep(0.3)
    raise AssertionError(f"timeout waiting at line {fn.__code__.co_firstlineno}")


def exercise(root):
    base = linux("wslpath", "-u", str(root))
    code = linux("wslpath", "-u", str(PROJECT))
    web, port = free_port(), free_port()
    assert web != port
    prefix = "asc-test-" + uuid4().hex[:10]
    units = []
    local = root / "windows"
    master, agent = base + "/master", base + "/wsl"
    win = [sys.executable, *MODULE]
    env = ["PYTHONPATH=" + code + "/src", "TEMP=" + base, "TMPDIR=" + base, "TMP=" + base]
    py = ["/usr/bin/python3", *MODULE]

    def cli(*args):
        return linux("env", *env, *py, *args)

    def start(role, home, *args):
        name = prefix + "-" + role
        linux(
            "systemd-run",
            "--user",
            "--collect",
            "--quiet",
            "--unit=" + name,
            "--working-directory=" + code,
            "-p",
            "Restart=on-failure",
            "-p",
            "RestartSec=1",
            "-p",
            "TimeoutStopSec=20",
            *["--setenv=" + v for v in env],
            *py,
            role,
            "--home",
            home,
            *args,
        )
        units.append(name)
        return name

    def start_master():
        return start("master", master, "--web", str(web), "--port", str(port))

    def stop(unit):
        linux("systemctl", "--user", "stop", unit)
        units.remove(unit)
        until(
            lambda: linux("systemctl", "--user", "show", "-p", "LoadState", "--value", unit) == "not-found",
            8,
        )

    def call(path="overview", payload=None):
        headers = {"X-ALAS-Client": "1"}
        if payload:
            headers.update({"Content-Type": "application/json", "X-ALAS-Session": call()["session"]})
        req = Request(
            f"http://127.0.0.1:{web}/api/" + path,
            headers=headers,
            data=json.dumps(dict(payload, confirmed=True)).encode() if payload else None,
        )
        with urlopen(req, timeout=12) as r:
            return json.load(r)

    def row(name):
        return next((p for p in call()["profiles"] if p["node_id"] == name), {})

    def op(name):
        review = call("instance/" + name + ".farm/control")
        del review["confirmation"]
        return call("control", review)

    cli("init-master", "--home", master, "--slots", "2")
    run(
        *win,
        "init-node",
        "--home",
        str(local),
        "--cert",
        str(root / "master" / "identity.crt"),
        "--name",
        "windows",
        "--port",
        str(port),
    )
    cli(
        "init-node",
        "--home",
        agent,
        "--cert",
        master + "/identity.crt",
        "--name",
        "wsl",
        "--port",
        str(port),
    )
    for name in ("windows", "wsl"):
        cli("pair", "--home", master, "--name", name, "--cert", base + "/" + name + "/identity.crt")
    process = None
    try:
        controller = start_master()
        until(lambda: call()["cluster"])
        process = sp.Popen([*win, "node", "--home", str(local)], cwd=PROJECT)
        until(lambda: row("windows").get("ownership") == "已分配")
        unit = start("node", agent)
        until(lambda: row("wsl").get("ownership") == "待命")
        print("paired both OSes, one owner", flush=True)
        settings = call("instance/windows.farm/settings")
        call(
            "settings",
            dict(
                id="windows.farm",
                revision=settings["revision"],
                changes=[dict(path="Inspect.Plan.Amount", value=6)],
            ),
        )
        cursor = call("events/windows")["cursor"]
        stop(controller)
        time.sleep(13)
        assert process.poll() is None
        assert json.loads(run(*win, "status", "--home", str(local)))["seq"] > cursor
        controller = start_master()
        until(lambda: row("windows").get("online") and call("events/windows")["cursor"] > cursor)
        assert row("wsl")["ownership"] == "待命"
        print("master restart, offline scheduling and replay OK", flush=True)
        # Terminate only the child created above, simulating a lost agent.
        process.kill()
        process.wait(8)
        until(lambda: not row("windows").get("online"))
        assert "待送达" in op("windows")["message"]
        assert row("windows")["pending"] == ["pause"]
        process = sp.Popen([*win, "node", "--home", str(local)], cwd=PROJECT)
        until(lambda: row("windows").get("phase") == "paused" and not row("windows")["pending"])
        assert call("instance/windows.farm/workspace")["resources"][1]["value"] == 6
        op("windows")
        until(lambda: row("windows")["phase"] == "busy")
        call("move", dict(source="windows.farm", target="wsl.farm", epoch="1"))
        until(lambda: row("wsl").get("ownership") == "已分配")
        assert row("windows")["phase"] == "paused" and row("wsl")["phase"] == "paused"
        op("wsl")
        until(lambda: row("wsl")["phase"] == "busy")
        before = call("events/wsl")["cursor"]
        linux("systemctl", "--user", "kill", "-s", "SIGKILL", unit)
        until(
            lambda: any(
                e["text"].startswith("节点进程启动")
                for e in call("events/wsl?after=" + str(before))["events"]
            )
        )
        assert row("windows")["ownership"] == "待命" and row("wsl")["epoch"] == 2
        cli("pause", "--home", agent)
        until(lambda: row("wsl")["phase"] == "paused")
        print(
            "queued pause, config recovery, live migration, systemd crash recovery, local pause OK",
            flush=True,
        )
    except Exception:
        for unit in units:
            print(linux("journalctl", "--user", "-u", unit, "-n", "12", "--no-pager"))
        raise
    finally:
        if process and process.poll() is None:
            (local / "STOP").touch()
            try:
                process.wait(15)
            except sp.TimeoutExpired:
                process.kill()
                process.wait(5)
        for unit in reversed(units):
            if linux("systemctl", "--user", "show", "-p", "LoadState", "--value", unit) != "not-found":
                sp.run([*WSL, "systemctl", "--user", "stop", unit], timeout=30, check=True)


if __name__ == "__main__":
    assert os.name == "nt"
    with tempfile.TemporaryDirectory(prefix="cluster-", dir=r"D:\CodexTemp") as tmp:
        os.environ.update(
            TEMP=tmp, TMP=tmp, TMPDIR=tmp, PYTHONPATH=os.pathsep.join([str(PROJECT), str(PROJECT / "src")])
        )
        # A systemd service alone does not keep an idle WSL distribution alive.
        with sp.Popen([*WSL, "/bin/cat"], stdin=sp.PIPE, stdout=sp.DEVNULL) as session:
            try:
                exercise(Path(tmp))
            finally:
                session.stdin.close()
                session.wait(10)
    assert not Path(tmp).exists()
