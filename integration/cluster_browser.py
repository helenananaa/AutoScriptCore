"""Exercise the cluster UI through the existing browser test environment."""

import os
import socket
import subprocess as sp
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from alas_headless.webui.server import DIST

from autoscript_host.cluster.__main__ import init_master, init_node, pair
from autoscript_host.terminal import Client, overview


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(proc, folder):
    (folder / "STOP").touch()
    try:
        proc.wait(10)
    except sp.TimeoutExpired:
        proc.kill()
        proc.wait(5)


def run():
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        root = Path(tmp)
        master = root / "master"
        store = init_master(master, 2)
        web, tls = port(), port()

        def launch(role, folder, *args):
            proc = sp.Popen(
                [sys.executable, "-B", "-m", "autoscript_host.cluster", role, "--home", str(folder), *args]
            )
            stack.callback(stop, proc, folder)

        launch("master", master, "--web", str(web), "--port", str(tls))
        for index, name in enumerate(("windows", "wsl")):
            folder = root / name
            games = ("orchard", "alas", "apas") if not index else ("orchard",)
            init_node(folder, (master / "identity.crt").read_text(), name=name, games=games, port=tls)
            pair(store, name, (folder / "identity.crt").read_text(), 1)
            launch("node", folder)
            for _ in range(80):
                try:
                    if any(
                        p["node_id"] == name and p["ownership"] in ("已分配", "待命")
                        for p in overview(Client(web))["profiles"]
                    ):
                        break
                except ValueError:
                    pass
                time.sleep(0.15)
            else:
                raise RuntimeError("Node failed to register")
        sp.run(
            ["node", str(Path(__file__).with_suffix(".mjs")), str(web)],
            env=dict(os.environ, ALAS_WEB=str(DIST.parent)),
            check=True,
        )


if __name__ == "__main__":
    run()
