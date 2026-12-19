"""Row s2-cutover-ancestry-refusal R6 and R7: `agentik update` refuses, before its first command,
where a repository on this machine that it would install from holds an `import.lock` and a final
tag or an installed plugin's commit is not in the import, or the root ledger does not resolve.

Every repository, home, state root and marketplace folder is a temporary one, `claude` and `ps`
are stubs, and the suite runs from a copy of plugin/ that is no git checkout."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from tests.test_suite_plane import CLAUDE_STUB, SuitePlaneBase

LEDGER_2 = "---\nformat: 2\n---\n# Decisions\n"
LEDGER_1 = "# Decisions\n\n## 1. A made-up first decision\n"
COMPONENTS = (("session", "plugins/session"), ("harness", "plugins/harness"))
KEY = "session@agentik"
PS = ("#!/bin/sh\necho \"1 /sbin/launchd\"\n"
      "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n")


def snapshot(*folders):
    """Every path below the folders, each with its kind, size and bytes (a link's target)."""
    out = {}
    for folder in folders:
        for p in [Path(folder)] + sorted(Path(folder).rglob("*")):
            if p.is_symlink():
                out[str(p)] = ("link", os.readlink(str(p)))
            elif p.is_file():
                out[str(p)] = ("file", p.stat().st_size, p.read_bytes())
            else:
                out[str(p)] = ("folder" if p.is_dir() else "absent",)
    return out


class UpdateAncestry(SuitePlaneBase):

    def setUp(self):
        super().setUp()
        self.git_env = {
            "PATH": "/usr/bin:/bin", "HOME": self.tmp, "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test" + "@example.invalid",
            "GIT_COMMITTER_EMAIL": "test" + "@example.invalid"}
        self.make_stub("claude", CLAUDE_STUB)
        self.make_stub("ps", PS)
        self.top = os.path.join(self.tmp, "suite")
        self.market = os.path.join(self.tmp, "market")
        self.plugins = os.path.join(self.home, ".claude", "plugins")
        self.launcher = self.plugin_copy()

    # ---- the fixtures

    def make_env(self, **extra):
        """No bytecode: the system's Python keeps its cache under HOME, which R7 compares."""
        return super().make_env(**dict({"PYTHONDONTWRITEBYTECODE": "1"}, **extra))

    def git(self, *args):
        p = subprocess.run(["git", "-C", self.top, *args], env=self.git_env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def commit(self, files, message="change"):
        for rel, text in files.items():
            path = os.path.join(self.top, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            self.git("add", "--", rel)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))

    def imported(self, ledger=LEDGER_2):
        """The scratch import: two components, their final tags, then `import.lock`."""
        os.makedirs(self.top)
        self.git("init", "-q", "-b", "main")
        files = {"components.tsv": "# name\tprefix\tsource\n" + "".join(
                     "%s\t%s\tagentik-%s\n" % (n, p, n) for n, p in COMPONENTS),
                 ".claude-plugin/marketplace.json": json.dumps({
                     "name": "agentik",
                     "plugins": [{"name": n, "source": "./%s/plugin" % p} for n, p in COMPONENTS]}),
                 "DECISIONS.md": ledger, "decisions/log.jsonl": "{}\n"}
        for name, prefix in COMPONENTS:
            files[prefix + "/plugin/.claude-plugin/plugin.json"] = json.dumps({"name": name})
        at = self.commit(files, "the components")
        for name, _ in COMPONENTS:
            self.git("tag", name + "-final")
        self.commit({"import.lock": "# name\tprefix\tcommit\ttree\n" + "".join(
            "%s\t%s\t%s\t%s\n" % (n, p, at, "cd" * 20) for n, p in COMPONENTS)}, "the lock")
        return at

    def lagging(self, at):
        tree = self.git("rev-parse", at + "^{tree}")
        return self.git("commit-tree", tree, "-p", at, "-m", "after the import")

    def install(self, commit=None):
        """The stub's own install of session, its entry given `commit`."""
        self.run_stub("plugin", "install", KEY)
        path = os.path.join(self.plugins, "installed_plugins.json")
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if commit:
            doc["plugins"][KEY][0]["gitCommitSha"] = commit
        self.write(path, doc)

    def run_stub(self, *args):
        subprocess.run([os.path.join(self.stubs, "claude"), *args], env=self.make_env(), check=True)
        os.unlink(os.path.join(self.home, "claude_calls.log"))

    def register(self, urls=True):
        """The marketplace as `make local-marketplace` leaves it: a folder, its file's entries on
        file:// urls of the import."""
        source = {"source": "git-subdir", "url": Path(self.top).as_uri()} if urls else None
        self.write(os.path.join(self.market, ".claude-plugin", "marketplace.json"), {
            "name": "agentik", "plugins": [
                {"name": n, "description": "Made up.",
                 "source": dict(source, path=p + "/plugin") if source else "./" + n}
                for n, p in COMPONENTS]})
        self.write(os.path.join(self.plugins, "known_marketplaces.json"), {
            "agentik": {"source": {"source": "directory", "path": self.market},
                        "installLocation": self.market}})

    def update(self, *args, **env):
        return self.run_exec(self.launcher, "update", "--host", env.pop("host", "claude"), *args, **env)

    def calls(self):
        path = os.path.join(self.home, "claude_calls.log")
        return Path(path).read_text(encoding="utf-8").splitlines() if os.path.exists(path) else []

    def assertNothingRan(self, *args, code=1, **env):
        """The update exits `code`, and no path, size or byte of the home, the state root, the
        marketplace folder or the repository moved (R7); its (stdout, stderr)."""
        before = snapshot(self.home, self.state, self.market, self.top)
        rc, out, err = self.update(*args, **env)
        self.assertEqual(rc, code, out + err)
        self.assertEqual(snapshot(self.home, self.state, self.market, self.top), before)
        self.assertEqual(self.calls(), [])
        return out, err

    # ---- refused

    def test_update_refused_runs_nothing(self):
        at = self.imported()
        self.register()
        self.install(self.lagging(at))
        out, err = self.assertNothingRan("--yes")
        self.assertEqual(out, "")
        self.assertIn("ancestry: refused: not-ancestor: " + KEY, err)
        self.assertIn("update --dry-run", err.splitlines()[-1])

    def test_update_refuses_a_format_1_root_ledger(self):
        self.install(self.imported(ledger=LEDGER_1))
        self.register()
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_a_missing_tag_gives_the_fetch(self):
        self.install(self.imported())
        self.register()
        self.git("tag", "-d", "session-final")
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: final-tag-missing: session-final", err)
        self.assertIn("git -C %s fetch origin --tags" % self.top, err.splitlines()[-1])

    def test_update_dry_run_refused(self):
        self.install(self.lagging(self.imported()))
        self.register()
        out, err = self.assertNothingRan("--dry-run")
        self.assertEqual(out, "")
        self.assertIn("ancestry: refused: not-ancestor: " + KEY, err)

    def test_update_json_refusal_holds_the_findings(self):
        self.install(self.lagging(self.imported(ledger=LEDGER_1)))
        self.register()
        for flag in ("--yes", "--dry-run"):
            with self.subTest(flag=flag):
                out, err = self.assertNothingRan(flag, "--json")
                doc = json.loads(out)
                self.assertFalse(doc["ok"])
                self.assertEqual(doc["ran"], [])
                findings = "\n".join(doc["error"]["findings"])
                self.assertIn("not-ancestor: " + KEY, findings)
                self.assertIn("root-ledger: DECISIONS.md", findings)
                self.assertIn("update --dry-run", doc["error"]["remedy"])
                self.assertNotIn("ancestry", err)

    def test_unreadable_input_is_2(self):
        self.install(self.imported())
        self.register()
        path = os.path.join(self.market, ".claude-plugin", "marketplace.json")
        good = Path(path).read_text(encoding="utf-8")
        self.write(path, "{")
        _, err = self.assertNothingRan("--yes", code=2)
        self.assertIn(path, err)
        self.write(path, good)
        self.commit({"import.lock": "session\tplugins/session\tnone\tx\n"}, "a lock with no commit")
        _, err = self.assertNothingRan("--yes", code=2)
        self.assertIn("ancestry: error: ", err)

    def test_update_judges_head_not_main(self):
        self.install(self.imported())
        self.register()
        self.git("checkout", "-q", "-b", "side")
        self.commit({"DECISIONS.md": LEDGER_1}, "a format-1 ledger on the branch that is out")
        _, err = self.assertNothingRan("--yes")
        self.assertIn("root-ledger", err)

    def test_the_hold_comes_first(self):
        self.install(self.lagging(self.imported()))
        self.register()
        self.make_stub("ps", "#!/bin/sh\nexit 1\n")
        _, err = self.assertNothingRan("--yes", code=2)
        self.assertNotIn("ancestry", err)

    def test_update_judges_a_source_checkout_with_no_claude_host(self):
        self.imported(ledger=LEDGER_1)
        self.make_stub("agy")
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-harness: %s\n" % os.path.join(self.top, "plugins", "harness"))
        _, err = self.assertNothingRan("--yes", host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    # ---- not refused

    def test_an_accepted_import_updates_as_before(self):
        self.imported()
        self.register()
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("plugin update " + KEY, self.calls())
        self.assertIn("ancestry: named: no-commit: " + KEY, err)
        rc, out, err = self.update("--yes", "-q")
        self.assertNotIn("ancestry", err)
        rc, out, err = self.update("--yes", "--json")
        self.assertEqual((rc, "ancestry" in err, "error" in json.loads(out)), (0, False, False), err)

    def test_update_from_a_github_marketplace_is_unchanged_and_says_so(self):
        self.run_stub("plugin", "marketplace", "add", "agentik-dev/agentik")
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("plugin update " + KEY, self.calls())
        said = [x for x in err.splitlines() if "ancestry" in x]
        self.assertEqual(len(said), 1, err)
        self.assertIn("not checked", said[0])
        for flags in (("--yes", "-q"), ("--yes", "--json"), ("--dry-run", "--json")):
            with self.subTest(flags=flags):
                rc, out, err = self.update(*flags)
                self.assertEqual((rc, "ancestry" in out + err), (0, False), out + err)

    def test_a_folder_marketplace_outside_git_says_so(self):
        self.register(urls=False)
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len([x for x in err.splitlines() if "ancestry" in x]), 1, err)


if __name__ == "__main__":
    unittest.main()
