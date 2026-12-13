"""Wish-list row n561: a publish check whose `make` alone was killed by a signal (exit 137 for
SIGKILL, 143 for SIGTERM, `cut` null in the result and the record) is no verdict, so the next
publish queues S's check again; a check that ran and failed with any other code is still red.
Every root is a temp folder.
"""
import json

from claude_session import gate, land, publish

GID = "20261209-120000-1"


def _root(tmp_path, code):
    root = tmp_path / "gate"
    d = gate.entry_dir(root, GID)
    d.mkdir(parents=True)
    (d / land.CHECK_FILE).write_text(json.dumps({"exit": code, "cut": None}))
    return root, {"exit": code, "cut": None}


def test_killed_make_is_no_verdict(tmp_path):
    for code in (137, 143):
        root, doc = _root(tmp_path / str(code), code)
        assert publish.ran_red(root, GID, doc) is False, code


def test_failed_check_is_still_red(tmp_path):
    for code in (1, 2, 139):
        root, doc = _root(tmp_path / str(code), code)
        assert publish.ran_red(root, GID, doc) is True, code
