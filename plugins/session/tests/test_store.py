import ast
from pathlib import Path

import pytest

from claude_session import records, store


def test_writes_are_atomic_and_private(tmp_path):
    p = tmp_path / "state" / "f.json"
    store.write_private(p, "{}")
    assert oct(p.stat().st_mode & 0o777) == "0o600"
    # no temp files left behind
    assert not [x for x in p.parent.iterdir() if x.name.startswith(".")]


def test_waiter_retries_only_failed_resolver_reads(tmp_path, monkeypatch):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    calls = []

    def read(path):
        calls.append(path)
        if len(calls) == 1:
            return {"state": records.FAILED}
        return {"state": "own"}

    monkeypatch.setattr(records, "_read", read)
    records.reset()
    try:
        assert records.failed(records.answer(first))
        saved = records.answer(second)
        records.drop_failed()
        assert records.answer(first) == {"state": "own"}
        assert records.answer(second) is saved
        assert calls == [str(p.resolve()) for p in (first, second, first)]
    finally:
        records.reset()


@pytest.mark.parametrize("name", ["ids", "store", "shellreader", "admission", "mod", "measure"])
def test_shared_helpers_do_not_import_the_hook_dispatcher(name):
    """Include local imports. The three leaf modules have no package dependencies."""
    path = Path(store.__file__).with_name(name + ".py")
    imports = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or module.split(".")[0] == "claude_session":
                target = module.removeprefix("claude_session").lstrip(".")
                imports.update([target.split(".")[0]] if target else [a.name for a in node.names])
        elif isinstance(node, ast.Import):
            imports.update(a.name.split(".")[1] for a in node.names
                           if a.name.startswith("claude_session."))
    assert "hooks" not in imports
    if name in ("ids", "store", "shellreader"):
        assert not imports
