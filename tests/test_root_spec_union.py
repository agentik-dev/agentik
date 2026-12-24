"""Row sp3 R1: the root `.gitattributes` merges every component's spec log by union.

For each `./plugins/<name>/...` source the root marketplace file registers, git answers `union`
for `plugins/<name>/spec/log.jsonl`'s merge attribute from the repository's own index alone (no
system attributes file, no user attributes file), whether or not the component holds a store;
and the root file in the index holds the rule once."""

import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
RULE = "plugins/*/spec/log.jsonl merge=union"


def git_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_ATTR_NOSYSTEM": "1"})
    return env


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), "-c", "core.attributesFile=%s" % os.devnull]
                          + list(args), env=git_env(), check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=30).stdout.decode("utf-8")


def components():
    """The `<name>` of each `./plugins/<name>/...` source of the marketplace file."""
    names = []
    for entry in json.loads(MARKETPLACE.read_text(encoding="utf-8"))["plugins"]:
        parts = [p for p in str(entry.get("source", "")).split("/") if p not in ("", ".")]
        if len(parts) >= 2 and parts[0] == "plugins" and parts[1] not in names:
            names.append(parts[1])
    return names


class RootSpecUnion(unittest.TestCase):
    def test_every_registered_component_s_spec_log_merges_by_union_from_one_root_rule(self):
        names = components()
        for name in ("respeak", "agents", "spec", "session"):
            self.assertIn(name, names)
        answers = {}
        for name in names:
            said = git("check-attr", "--cached", "-z", "merge", "--",
                       "plugins/%s/spec/log.jsonl" % name).split("\0")
            answers[name] = said[2] if len(said) > 2 else said
        lines = [line.strip() for line in git("show", ":.gitattributes").split("\n")]
        self.assertEqual((answers, lines.count(RULE)),
                         ({name: "union" for name in names}, 1))

if __name__ == "__main__":
    unittest.main()
