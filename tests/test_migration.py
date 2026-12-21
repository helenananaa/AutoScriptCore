"""Check API completeness, no writes to game trees, and drift refusal."""

import ast
import hashlib
import importlib
import shutil

import pytest

from tools.client_patches import BASELINE, CORE, EXPORTS, render, shim


def test_shims_export_original_definitions():
    for filename, exports in EXPORTS.items():
        module = importlib.import_module("autoscript_core." + filename[:-3].replace("/", "."))
        source = ast.parse((CORE / filename).read_text(encoding="utf-8"))
        defined = {n.name for n in source.body if isinstance(n, (ast.ClassDef, ast.FunctionDef))}
        assert defined <= set(exports)
        output = ast.parse(shim(filename))
        assert [alias.name for alias in output.body[1].names] == list(exports)
        assert all(hasattr(module, name) for name in exports)


@pytest.mark.parametrize("prefix", ["python/alas_headless", "autoscript"])
def test_drift_refused_without_writing_client(tmp_path, prefix, monkeypatch):
    root = tmp_path / prefix
    shutil.copytree(CORE, root)
    before = {p: p.read_bytes() for p in root.rglob("*.py")}
    # Simulate a pinned source release independently of later library changes.
    for path in BASELINE:
        text = (root / path).read_text(encoding="utf-8")
        monkeypatch.setitem(BASELINE, path, hashlib.sha256(text.encode()).hexdigest())
    patch = render(tmp_path, prefix)
    assert patch.count("diff --git ") == len(EXPORTS)
    assert all(path.read_bytes() == data for path, data in before.items())
    (root / "agent/node.py").write_text("# new consumer changes\n", encoding="utf-8")
    with pytest.raises(ValueError, match="differs"):
        render(tmp_path, prefix)
