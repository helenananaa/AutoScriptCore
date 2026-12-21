"""Run after building both clients. Each demo uses an ephemeral loopback port."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from alas_headless.webui.server import DIST
from test_host import demo_server

from autoscript_host.plugins import Registry

with TemporaryDirectory() as tmp, demo_server() as port:
    registry = Registry(Path(tmp))
    registry.update("install", Path(__file__).resolve().parents[1] / "examples/orchard")
    registry.update("enable", "orchard")
    registry.update("disable", "alas")
    registry.update("disable", "apas")
    with demo_server(Path(tmp)) as single:
        subprocess.run(
            ["node", str(Path(__file__).with_suffix(".mjs")), str(port), str(single)],
            env=dict(os.environ, LOCAL_PYTHON=sys.executable, ALAS_WEB=str(DIST.parent)),
            check=True,
        )
