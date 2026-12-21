"""Run after building both clients. Each demo uses an ephemeral loopback port."""

import os
import subprocess
import sys
from contextlib import nullcontext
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
    dual = demo_server(sdk_v2=("alas", "apas")) if os.environ.get("ASC_UI_V2") == "1" else nullcontext("")
    with demo_server(Path(tmp)) as single, dual as v2, demo_server(managed_test=True) as managed:
        subprocess.run(
            [
                "node",
                str(Path(__file__).with_suffix(".mjs")),
                str(port),
                str(single),
                str(v2),
                str(managed),
            ],
            env=dict(os.environ, LOCAL_PYTHON=sys.executable, ALAS_WEB=str(DIST.parent)),
            check=True,
        )
