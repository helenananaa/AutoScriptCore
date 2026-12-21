"""Run after building both clients. A single, ephemeral demo port is used."""

import os
import subprocess
import sys
from pathlib import Path

from alas_headless.webui.server import DIST
from test_host import demo_server

with demo_server() as port:
    subprocess.run(
        ["node", str(Path(__file__).with_suffix(".mjs")), str(port)],
        env=dict(os.environ, LOCAL_PYTHON=sys.executable, ALAS_WEB=str(DIST.parent)),
        check=True,
    )
