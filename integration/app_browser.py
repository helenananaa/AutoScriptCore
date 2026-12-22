"""Run a packaged v3 app against separate Master and Node processes."""

import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from cluster_browser import DIST, port, stop

from autoscript_host.cluster.__main__ import init_master, init_node, pair
from autoscript_host.plugins import Registry
from autoscript_host.terminal import Client, overview


def run(mode):
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        root = Path(tmp)
        master, node = root / "master", root / "node"
        src = root / "app"
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples/orchard_v3", src)
        manifest = src / "plugin.json"
        meta = json.loads(manifest.read_text(encoding="utf8"))
        if mode == "bundle":
            meta["frontend"].update(root="dist")
            meta["files"].remove("index.html")
            (src / "engine.py").write_text(
                "import json,sys,time\njson.load(sys.stdin)\ntime.sleep(20)\nprint(json.dumps({'result':1}))\n"
            )
            subprocess.run(
                ["node", str(Path(__file__).with_name("bundle_browser.mjs")), "build", str(src)],
                env=dict(os.environ, ALAS_WEB=str(DIST.parent)),
                check=True,
                timeout=60,
            )
        else:
            meta["frontend"]["mode"] = mode
        manifest.write_text(json.dumps(meta), encoding="utf8")
        web, tls = port(), port()
        store = init_master(master, 1)
        init_node(
            node,
            (master / "identity.crt").read_text(),
            name="local",
            games=["orchard3", "orchard"],
            port=tls,
        )
        pair(store, "local", (node / "identity.crt").read_text(), 1)
        for role, folder, args in (
            ("master", master, ["--web", str(web), "--port", str(tls)]),
            ("node", node, []),
        ):
            reg = Registry(folder / "plugins")
            reg.update("install", src)
            reg.update("enable", "orchard3")
            proc = subprocess.Popen(
                [sys.executable, "-B", "-m", "autoscript_host.cluster", role, "--home", str(folder), *args]
            )
            stack.callback(stop, proc, folder)
        for _ in range(80):
            try:
                if any(
                    row["id"] == "local.garden" and row["ownership"] == "已分配"
                    for row in overview(Client(web))["profiles"]
                ):
                    break
            except ValueError:
                pass
            time.sleep(0.15)
        else:
            raise RuntimeError("App registration timeout")
        subprocess.run(
            [
                "node",
                str(
                    Path(__file__).with_name(
                        "bundle_browser.mjs" if mode == "bundle" else "app_browser.mjs"
                    )
                ),
                str(web),
                mode,
            ],
            env=dict(os.environ, ALAS_WEB=str(DIST.parent)),
            check=True,
            timeout=60,
        )


if __name__ == "__main__":
    for mode in sys.argv[1:] or ("custom", "components"):
        run(mode)
