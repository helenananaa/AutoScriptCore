"""Exercise both clients in disposable source copies with a single offline wheel."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sources(source, dest, folders):
    for name in folders:
        for path in (source / name).rglob("*.py"):
            relative = path.relative_to(source)
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def verify(args, scratch):
    alas, apas, lib = scratch / "alas", scratch / "apas", scratch / "lib"
    sources(args.alas, alas, ["python", "tests"])
    for name in (
        "scripts/python/run_alas_agent_live.py",
        "scripts/python/run_alas_configured_scheduler_live.py",
        "scripts/python/run_alas_configured_task_live.py",
        "scripts/windows/run-alas-local-scheduler.ps1",
        "integration/alas/support-matrix-ledger.json",
        "python/alas_headless/tui/theme.tcss",
    ):
        (alas / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.alas / name, alas / name)
    sources(args.apas, apas, ["apas", "autoscript", "tests", "lab/vulkan_layer"])
    for name in (
        "observe.py",
        "events.py",
        "probe.py",
        "apas/tui/theme.tcss",
        "lab/vulkan_layer/null-results-20261220/cold-scene.txt",
    ):
        (apas / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.apas / name, apas / name)
    shutil.copyfile(ROOT / "integration/test_shared.py", alas / "tests/test_shared.py")
    env = dict(
        os.environ,
        PYTHONPATH=str(alas / "python"),
        PYTHONDONTWRITEBYTECODE="1",
        OLD_JOURNAL=str(scratch / "old"),
        CORE_LIB=str(lib),
        TMP=str(scratch),
        TEMP=str(scratch),
        TMPDIR=str(scratch),
    )
    for var in ("ALAS_TEST_RUNNER_ROOT", "ALAS_TEST_ROOT", "PYTEST_ADDOPTS"):
        env.pop(var, None)
    if args.upstream:
        native = scratch / "native"
        native.mkdir()
        integration = args.alas / "integration/alas"
        revision = json.loads((integration / "upstream-lock.json").read_text(encoding="utf-8"))["commit"]
        (native / "alas.py").write_bytes(
            subprocess.check_output(["git", "show", f"{revision}:alas.py"], cwd=args.upstream, env=env)
        )
        subprocess.run(
            [
                "git",
                "apply",
                "--include=alas.py",
                "--whitespace=nowarn",
                str(integration / "0001-semantic-oracle-hooks.patch"),
            ],
            cwd=native,
            env=env,
            check=True,
        )
        env["ALAS_TEST_ROOT"] = str(native)
    from client_patches import EXPORTS, shim

    # For already migrated checkouts, use the pre-migration ALAS sources
    # for the compatibility record, not another copy of the installed wheel.
    # APAS keeps offline device helpers, but no longer ships an account agent.
    standalone_apas = (apas / "apas/lifecycle.py").is_file()
    migrated = all(
        (root / path).read_text(encoding="utf-8") == shim(path)
        for root in (alas / "python/alas_headless", apas / "autoscript")
        if not (standalone_apas and root == apas / "autoscript")
        for path in EXPORTS
    )
    if migrated:
        old = scratch / "baseline"
        for name in ("__init__", "model", "node", "state", "demo"):
            path = f"alas_headless/agent/{name}.py"
            (old / path).parent.mkdir(exist_ok=True, parents=True)
            (old / path).write_bytes(
                subprocess.check_output(
                    ["git", "show", f"d6210e328e38efa72bdffdedce27518ef10285c2:python/{path}"],
                    cwd=args.alas,
                    env=env,
                )
            )
        (old / "alas_headless/__init__.py").touch()
        env["PYTHONPATH"] = str(old)
    env["OLD_TOKEN"] = subprocess.check_output(
        [
            sys.executable,
            "-c",
            """
import os
from pathlib import Path
from alas_headless.agent.demo import example
with example(Path(os.environ['OLD_JOURNAL'])).open() as node:
    node.pause('C')
    node.tick()
    print(node.records['A'].token)
""",
        ],
        cwd=alas,
        env=env,
        text=True,
    ).strip()
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--no-cache",
            "--python",
            sys.executable,
            "--target",
            str(lib),
            str(args.wheel),
        ],
        cwd=scratch,
        env=env,
        check=True,
    )
    if not migrated:
        patcher = ROOT / "tools/client_patches.py"
        subprocess.run(
            [
                sys.executable,
                str(patcher),
                "--alas",
                str(alas),
                "--apas",
                str(apas),
                "--out",
                str(scratch),
            ],
            cwd=scratch,
            env=env,
            check=True,
        )
        for path in (alas, apas):
            patch = str(scratch / f"{path.name}-core.patch")
            subprocess.run(["git", "apply", "--check", patch], cwd=path, env=env, check=True)
            subprocess.run(["git", "apply", patch], cwd=path, env=env, check=True)
    launcher = Path.home() / ".codex/run-pytest.py"
    pytest = [sys.executable, str(launcher)] if os.name == "nt" else [sys.executable, "-m", "pytest"]
    selected = [
        "test_agent_queue",
        "test_agent_alas",
        "test_agent_host",
        "test_operator_console",
        "test_operator_webui",
        "test_adb_device",
        "test_runtime_command",
        "test_shared",
    ]
    for path, paths, tests in (
        (apas, (lib, apas), ["tests"]),
        (alas, (lib, alas / "python", apas, ROOT), [f"tests/{name}.py" for name in selected]),
    ):
        print(f"Testing {path.name}", flush=True)
        env["PYTHONPATH"] = os.pathsep.join(map(str, paths))
        subprocess.run(
            [*pytest, "-q", "-rs", "-p", "no:cacheprovider", "--tb=short", *tests],
            cwd=path,
            env=env,
            check=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upstream",
        type=lambda v: Path(v).resolve(strict=True),
        help="Optional local upstream ALAS checkout for the pinned wait contract",
    )
    for name in ("alas", "apas", "wheel"):
        parser.add_argument("--" + name, required=True, type=lambda v: Path(v).resolve(strict=True))
    options = parser.parse_args()
    base = Path(r"D:\CodexTemp") if os.name == "nt" else None
    with tempfile.TemporaryDirectory(prefix="ac", dir=base) as temp:
        verify(options, Path(temp))
    assert not Path(temp).exists()
