"""Create reviewable consumer patches. Never write to a game checkout."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "src/autoscript_core"
BASELINE = json.loads((ROOT / "tools/baseline.json").read_text(encoding="utf-8"))
# These are the symbols in the original clients. Keep the old module names
# for dependent imports and pickles, but never create a second class identity.
EXPORTS = {
    "agent/model.py": (
        "AgentError",
        "GameDriver",
        "Observation",
        "Policy",
        "Profile",
        "StartRefused",
        "identifier",
        "require",
        "timestamp",
    ),
    "agent/node.py": ("LocalAgent",),
    "agent/state.py": ("OCCUPIED", "VERSION", "Journal", "Record", "atomic_json", "fingerprint", "lease"),
    "agent/runtime.py": ("background", "drain"),
    "agent/demo.py": ("Clock", "ExampleGame", "example", "timeline"),
    "adb_device.py": ("AdbDeviceSelectionError", "_online_serials", "resolve_adb_serial"),
    "runtime_command.py": (
        "RuntimeCommandError",
        "RuntimeCommandExecutor",
        "RuntimeCommandResult",
        "RuntimeCommandSpec",
        "RuntimeExecutionPolicy",
        "RuntimeMutationRefused",
        "RuntimeOwnedProcess",
    ),
}


def shim(path):
    module = path[:-3].replace("/", ".")
    lines = [
        f'"""Compatibility imports for autoscript_core.{module}."""',
        "",
        f"from autoscript_core.{module} import (",
    ]
    lines.extend(f"    {name} as {name}," for name in EXPORTS[path])
    lines.extend([")", ""])
    return "\n".join(lines)


def render(root, prefix):
    chunks = []
    for path in ["agent/__init__.py", *EXPORTS]:
        relative = f"{prefix}/{path}"
        original = (root / relative).read_text(encoding="utf-8")
        if hashlib.sha256(original.encode()).hexdigest() != BASELINE[path]:
            raise ValueError(f"{relative} differs from the verified extraction. Review before migrating.")
        if path in EXPORTS:
            chunks.append(f"diff --git a/{relative} b/{relative}\n")
            chunks.extend(
                difflib.unified_diff(
                    original.splitlines(True),
                    shim(path).splitlines(True),
                    f"a/{relative}",
                    f"b/{relative}",
                )
            )
    return "".join(chunks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alas", required=True, type=Path)
    parser.add_argument("--apas", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if any(out.is_relative_to(repo.resolve()) for repo in (args.alas, args.apas)):
        parser.error("Choose an output directory outside both game checkouts.")
    products = {
        "alas-core.patch": render(args.alas, "python/alas_headless"),
        "apas-core.patch": render(args.apas, "autoscript"),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, content in products.items():
        path = out / name
        raw = content.encode()
        if path.exists() and path.read_bytes() != raw:
            parser.error(f"{name} exists and differs. Choose a fresh output directory.")
        if not path.exists():
            with path.open("xb") as f:
                f.write(raw)
        print(hashlib.sha256(raw).hexdigest(), name)


if __name__ == "__main__":
    main()
