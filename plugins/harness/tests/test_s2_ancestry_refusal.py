"""Row s2-cutover-ancestry-refusal R6 and R7: `agentik update` refuses, before its first command,
where a repository on this machine that it would install from holds an `import.lock` and a final
tag or an installed plugin's commit is not in the import, or the root ledger does not resolve.
A source checkout is judged again between its pull and the install that uses it (R14), also where
the pull failed after it moved HEAD (R22). The update goes on unchecked only where an install's own
record names a GitHub or packaged release (R27); a recorded local folder that is no repository here,
and an install with no record of its origin, are refused (R28); and nothing is installed from a
checkout that is not as it was judged (R30).

Every repository, home, state root and marketplace folder is a temporary one, `claude` and `ps`
are stubs, and the suite runs from a copy of plugin/ that is no git checkout."""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import unittest
from pathlib import Path

from tests.test_suite_plane import CLAUDE_STUB, SuitePlaneBase
from tests._timing import scaled

LEDGER_2 = "---\nformat: 2\n---\n# Decisions\n"
LEDGER_1 = "# Decisions\n\n## 1. A made-up first decision\n"
COMPONENTS = (("session", "plugins/session"), ("harness", "plugins/harness"))
KEY = "session@agentik"
# A detached repack after commit can move objects while the local clone hardlinks them.
FIXTURE_GIT = ("git", "-c", "maintenance.auto=false", "-c", "gc.auto=0")
PS = ("#!/bin/sh\necho \"1 /sbin/launchd\"\n"
      "echo \"2 /bin/sh AGENTIK_PRUNE_PROBE=$AGENTIK_PRUNE_PROBE\"\n")
# the update's own words of the ancestry, whatever the temporary folder is called (R18, note 8)
SAID = re.compile(r"\bancestry: (?:error|refused|named): |\bancestry not checked\b|\bancestry check\b")
UNCHECKED = "ancestry not checked"
# the harness checkout's own installer: what it was run with, and the commit it ran at
INSTALLER = ("#!/bin/sh\ncd \"$(dirname \"$0\")\"\n"
             "echo \"$* at $(git rev-parse HEAD)\" >> \"$HOME/installed-from.log\"\n")


def said(text):
    """The lines of `text` that speak of the ancestry."""
    return [x for x in text.splitlines() if SAID.search(x)]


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
        p = subprocess.run([*FIXTURE_GIT, "-C", self.top, *args], env=self.git_env, capture_output=True, text=True)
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

    def answered(self, *args, wall=20):
        """`update`, held to `wall` seconds: its process group is stopped then and the test fails,
        so a hang stops no other test."""
        p = subprocess.Popen([self.launcher, "update", "--host", "claude", *args], cwd=self.work,
                             env=self.make_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = p.communicate(timeout=wall)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            self.fail("no answer in %d s" % wall)
        return p.returncode, out, err

    def plain(self, name):
        """An ordinary repository of one empty commit, with no import.lock; its path."""
        path = os.path.join(self.tmp, name)
        for args in (["init", "-q", "-b", "main", path],
                     ["-C", path, "commit", "-q", "--allow-empty", "-m", "a made-up start"]):
            subprocess.run([*FIXTURE_GIT, "-C", self.tmp, *args], env=self.git_env, check=True)
        return path

    def bare(self, name):
        path = os.path.join(self.tmp, name)
        subprocess.run([*FIXTURE_GIT, "-C", self.tmp, "clone", "-q", "--bare", self.top, path],
                       env=self.git_env, check=True)
        return path

    def entries(self, *urls, name="agentik", market=None):
        """A marketplace file whose entries are on `urls`, registered as a folder."""
        market = market or self.market
        self.write(os.path.join(market, ".claude-plugin", "marketplace.json"), {
            "name": name, "plugins": [
                {"name": n, "description": "Made up.",
                 "source": {"source": "git-subdir", "url": u, "path": "plugin"}}
                for n, u in zip(("session", "harness"), urls)]})
        path = os.path.join(self.plugins, "known_marketplaces.json")
        known = json.loads(Path(path).read_text(encoding="utf-8")) if os.path.exists(path) else {}
        known[name] = {"source": {"source": "directory", "path": market}, "installLocation": market}
        self.write(path, known)

    def folded(self, path):
        """`path` with its last part in the other letter case, which is the same folder."""
        head, tail = os.path.split(path)
        other = os.path.join(head, tail.swapcase())
        if not os.path.exists(other):
            self.skipTest("this volume does not fold case")
        self.assertTrue(os.path.samefile(path, other))
        return other

    def source(self, path):
        self.make_stub("agy")
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-harness: %s\n" % path)

    def behind(self, files, lock=True, whole=False):
        """The import as a source checkout one commit behind its remote, which holds `files`
        (or what `files` gives for the components' commit); (its HEAD, the remote's). `whole`:
        its harness is the suite's own plugin, so a command can run from it."""
        at = self.imported()
        rel = "plugins/harness/plugin/bin/agentik-harness"
        if whole:
            plugin = os.path.join(self.top, "plugins", "harness", "plugin")
            shutil.rmtree(plugin)
            shutil.copytree(os.path.dirname(os.path.dirname(self.launcher)), plugin)
            self.git("add", "-f", "--", "plugins/harness/plugin")
        else:
            self.write(os.path.join(self.top, rel), INSTALLER)
            os.chmod(os.path.join(self.top, rel), 0o755)
            self.git("add", "--", rel)
        if not lock:
            self.git("rm", "-q", "--", "import.lock")
        self.git("commit", "-q", "-m", "the installer")
        old = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", self.bare(os.path.basename(self.top) + "-origin.git"))
        self.git("fetch", "-q", "origin")
        self.git("branch", "-q", "--set-upstream-to=origin/main")
        new = self.commit(files(at) if callable(files) else files, "what the pull brings")
        self.git("push", "-q", "origin", "main")
        self.git("reset", "-q", "--hard", old)
        self.source(os.path.join(self.top, "plugins", "harness"))
        return old, new

    def pull(self, *args):
        return self.update(*args, host="agy", AGENTIK_SKIP_SOURCE_PULL="")

    def failing_pull(self, moves):
        """A `git` whose pull ends non-zero, after the real pull where `moves`, else with none."""
        self.make_stub("git", "#!/bin/sh\ncase \" $* \" in *\" pull \"*)\n  %s\n"
                              "  echo 'a made-up failure' >&2\n  exit 1;;\nesac\n"
                              "exec /usr/bin/git \"$@\"\n"
                       % ('/usr/bin/git "$@" >/dev/null 2>&1' if moves else ":"))

    def own(self, *args):
        """`update` by the command that the source checkout itself holds."""
        return self.run_exec(os.path.join(self.top, "plugins", "harness", "plugin", "bin", "agentik-harness"),
                             "update", *args, "--host", "agy", "--yes", AGENTIK_SKIP_SOURCE_PULL="")

    def placed(self):
        return os.path.exists(os.path.join(self.bindir, "agentik-harness"))

    def ran(self):
        """[(a run's exit, [(a command, its exit)])] of the journal."""
        journal = [json.loads(x) for p in Path(self.state).rglob("*.jsonl")
                   for x in p.read_text(encoding="utf-8").splitlines()]
        return [(j["exit"], [(r["command"], r["exit"]) for r in j["ran"]]) for j in journal]

    def installed_from(self):
        path = Path(self.home, "installed-from.log")
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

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
        self.assertIn("update --host claude --dry-run", err.splitlines()[-1])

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
                self.assertIn("update --host claude --dry-run", doc["error"]["remedy"])
                self.assertEqual(said(err), [])

    def test_unreadable_input_is_2(self):
        self.install(self.imported())
        self.register()
        path = os.path.join(self.market, ".claude-plugin", "marketplace.json")
        good = Path(path).read_text(encoding="utf-8")
        self.write(path, "{")
        _, err = self.assertNothingRan("--yes")           # R28: a damaged record, 2 before it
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
        self.assertEqual(said(err), [])

    def test_update_judges_a_source_checkout_with_no_claude_host(self):
        self.imported(ledger=LEDGER_1)
        self.make_stub("agy")
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-harness: %s\n" % os.path.join(self.top, "plugins", "harness"))
        _, err = self.assertNothingRan("--yes", host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_a_fifo_for_the_installed_file_is_2_and_never_a_hang(self):
        self.imported()                                   # R12
        self.register()
        self.install()
        path = os.path.join(self.plugins, "installed_plugins.json")
        os.unlink(path)
        os.mkfifo(path)
        for flag in ("--dry-run", "--yes"):
            with self.subTest(flag=flag):
                rc, out, err = self.answered(flag)
                self.assertEqual(rc, 2, out + err)
                self.assertIn("ancestry: error: ", err)
                self.assertEqual(self.calls(), [])

    def test_a_repository_by_another_spelling_is_the_same_repository(self):
        plain = self.plain("Suite-Plain")                 # R13: no import.lock, so no line
        self.entries(Path(self.folded(plain)).as_uri())
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual((rc, said(err)), (0, []), out + err)
        self.assertIn("plugin update " + KEY, self.calls())
        os.unlink(os.path.join(self.home, "claude_calls.log"))
        self.imported(ledger=LEDGER_1)                    # and one that is judged
        self.entries(Path(self.folded(self.top)).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_a_source_checkout_by_another_spelling_is_the_same_repository(self):
        plain = self.plain("Code-Plain")
        self.write(os.path.join(plain, "plugin", ".claude-plugin", "plugin.json"), {"name": "harness"})
        self.source(self.folded(plain))
        rc, out, err = self.pull("--yes")
        self.assertEqual((rc, said(err)), (0, []), out + err)

    def test_the_second_repository_of_a_marketplace_is_judged(self):
        self.install(self.imported(ledger=LEDGER_1))      # R18, note 7: mutant 13
        self.entries(Path(self.plain("other-repository")).as_uri(), Path(self.top).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_a_url_with_percent_escapes_is_judged(self):
        self.top = os.path.join(self.tmp, "a b%41")       # mutant 15
        self.install(self.imported(ledger=LEDGER_1))
        self.entries(Path(self.top).as_uri())
        self.assertIn("a%20b%2541", Path(self.top).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_another_marketplace_the_update_installs_from_is_judged(self):
        self.imported(ledger=LEDGER_1)                    # mutant 16
        self.entries(Path(self.plain("other-repository")).as_uri())
        self.entries(Path(self.top).as_uri(), name="acme", market=os.path.join(self.market, "acme"))
        self.run_stub("plugin", "install", "session@acme")
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    def test_the_blocked_check_keeps_its_exit(self):
        self.install(self.lagging(self.imported()))       # mutant 14
        self.register()
        os.unlink(os.path.join(self.stubs, "claude"))
        _, err = self.assertNothingRan("--yes", code=2)
        self.assertEqual(said(err), [])
        self.assertIn("claude", err)

    # ---- judged again between the pull and the install (R14)

    def assertPulledNotInstalled(self, finding, files, code=1, lock=True):
        old, new = self.behind(files, lock=lock)
        rc, out, err = self.pull("--yes")
        self.assertEqual(rc, code, out + err)
        self.assertEqual(self.git("rev-parse", "HEAD"), new, "the checkout was not pulled")
        self.assertEqual(self.installed_from(), [])
        self.assertIn(finding, err)
        self.assertRegex(" ".join(err.split()), r"pulled .*%s.* installed nothing from it"
                         % re.escape(os.path.basename(self.top)))
        journal = [json.loads(x) for p in Path(self.state).rglob("*.jsonl")
                   for x in p.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(j["exit"], [r["command"] for r in j["ran"]]) for j in journal],
                         [(code, ["git -C %s pull --ff-only"
                                  % os.path.join(self.top, "plugins", "harness")])])
        rc, out, err = self.pull("--yes")                 # the next update, before any command
        self.assertEqual((rc, self.installed_from()), (code, []), out + err)
        self.assertIn(finding, err)

    def test_a_pull_that_brings_a_format_1_ledger_installs_nothing(self):
        self.assertPulledNotInstalled("ancestry: refused: root-ledger: DECISIONS.md",
                                      {"DECISIONS.md": LEDGER_1})

    def test_a_pull_that_brings_a_marketplace_with_no_folder_installs_nothing(self):
        self.assertPulledNotInstalled("ancestry: refused: prefix-lookup: session", {
            ".claude-plugin/marketplace.json": json.dumps({"name": "agentik", "plugins": [
                {"name": "session", "source": "./plugins/gone"}]})})

    def test_a_pull_that_brings_a_first_lock_at_no_import_installs_nothing(self):
        self.assertPulledNotInstalled("ancestry: refused: import-lock: session", {
            "import.lock": "".join("%s\t%s\t%s\tx\n" % (n, p, "ab" * 20) for n, p in COMPONENTS)},
            lock=False)

    def test_a_pull_that_brings_an_unreadable_lock_is_2(self):
        self.assertPulledNotInstalled("ancestry: error: import.lock", {"import.lock": "session\n"},
                                      code=2)

    def test_a_refused_pull_in_json_holds_the_findings(self):
        self.behind({"DECISIONS.md": LEDGER_1})
        rc, out, err = self.pull("--yes", "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["ok"], doc["error"]["code"], said(err)), (1, False, "ancestry", []), out)
        self.assertEqual(len(doc["ran"]), 1)
        self.assertIn("root-ledger: DECISIONS.md", doc["error"]["findings"][0])
        self.assertIn("installed nothing from it", doc["error"]["message"])
        self.assertIn("update --host agy --dry-run", doc["error"]["remedy"])
        self.assertEqual(self.installed_from(), [])

    def test_a_refused_pull_leaves_no_moved_plugin_without_its_command(self):
        self.behind({"DECISIONS.md": LEDGER_1})
        self.entries(Path(self.plain("other-repository")).as_uri())
        self.install()
        self.write(os.path.join(self.home, "versions.json"), {KEY: "2.0.0"})
        rc, out, err = self.update("--yes", AGENTIK_SKIP_SOURCE_PULL="")
        self.assertEqual((rc, self.installed_from()), (1, []), out + err)
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertIn("plugin update " + KEY, self.calls())
        launcher = Path(self.bindir, "agentik-session").read_text(encoding="utf-8")
        self.assertIn("VERSION=2.0.0", launcher)
        self.assertFalse(os.path.exists(os.path.join(self.bindir, "agentik-harness")))

    def test_a_pulled_checkout_this_command_runs_from_is_judged(self):
        # the observer alone is named, and the suite's own later step installs from this checkout
        _, new = self.behind({"DECISIONS.md": LEDGER_1}, whole=True)
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-observer: %s\n" % self.top)
        rc, out, err = self.own("observer")
        self.assertEqual((rc, self.git("rev-parse", "HEAD")), (1, new), out + err)
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertFalse(self.placed())

    def assertWarnedAndRefused(self, got, new):
        rc, out, err = got
        self.assertEqual((rc, self.git("rev-parse", "HEAD")), (1, new), out + err)
        self.assertEqual(err.count("could not refresh"), 1, err)
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertIn("installed nothing from it", " ".join(err.split()))
        self.assertEqual((self.installed_from(), self.placed()), ([], False))
        self.assertEqual([(code, [x for _, x in cmds]) for code, cmds in self.ran()], [(1, [1])])

    def test_a_failed_pull_that_moved_the_commands_own_checkout_is_judged(self):
        _, new = self.behind({"DECISIONS.md": LEDGER_1}, whole=True)      # R22
        self.failing_pull(moves=True)
        self.assertWarnedAndRefused(self.own(), new)

    def test_a_failed_pull_that_moved_another_tools_checkout_is_judged(self):
        _, new = self.behind({"DECISIONS.md": LEDGER_1})
        self.failing_pull(moves=True)
        self.assertWarnedAndRefused(self.pull("--yes"), new)

    def test_a_failed_pull_shared_by_two_tools_is_judged_for_the_second(self):
        # no `uv` is here, so the observer, which comes first, installs nothing
        self.behind({"DECISIONS.md": LEDGER_1})
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-observer: %s\n  agentik-harness: %s\n"
                   % (self.top, os.path.join(self.top, "plugins", "harness")))
        self.failing_pull(moves=True)
        rc, out, err = self.pull("--yes")
        self.assertEqual((rc, self.installed_from()), (1, []), out + err)
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertEqual([len(cmds) for _, cmds in self.ran()], [1])

    def test_a_failed_pull_with_nothing_to_refuse_keeps_its_one_warning(self):
        # moved or not: nothing is installed from it but the suite's own command, at its last step
        for moves in (False, True):
            for whole in (False, True):
                with self.subTest(moves=moves, whole=whole):
                    self.top = os.path.join(self.tmp, "suite-%d%d" % (moves, whole))
                    files = {"later.py": "x = 2\n"} if moves else {"DECISIONS.md": LEDGER_1}
                    old, new = self.behind(files, whole=whole)
                    self.failing_pull(moves=moves)
                    rc, out, err = self.own() if whole else self.pull("--yes")
                    self.assertEqual((rc, self.git("rev-parse", "HEAD")),
                                     (0, new if moves else old), out + err)
                    self.assertEqual(err.count("could not refresh"), 1, err)
                    self.assertEqual(["no-installed-file" in x for x in said(err)], [True], err)
                    self.assertEqual((self.installed_from(), self.placed()), ([], True))
                    os.unlink(os.path.join(self.bindir, "agentik-harness"))

    def test_a_refused_pull_ends_the_run_before_the_next_checkout(self):
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n")
        self.make_stub("agentik-observer")                # R20: mutant 06 of review 2
        self.top = one = os.path.join(self.tmp, "first")
        self.behind({"DECISIONS.md": LEDGER_1})
        self.top = os.path.join(self.tmp, "second")
        old, _ = self.behind({"later.py": "x = 2\n"})
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-observer: %s\n  agentik-harness: %s\n"
                   % (one, os.path.join(self.top, "plugins", "harness")))
        rc, out, err = self.pull("--yes")
        self.assertEqual((rc, self.installed_from()), (1, []), out + err)
        self.assertEqual(self.ran(), [(1, [("git -C %s pull --ff-only" % one, 0)])])
        self.assertEqual(self.git("rev-parse", "HEAD"), old, "the second checkout was pulled")

    def test_a_good_pull_installs_as_before(self):
        _, new = self.behind({"plugins/harness/later.py": "x = 2\n"})
        rc, out, err = self.pull("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.installed_from(), ["install-cli at " + new])
        self.assertEqual(["no-installed-file" in x for x in said(err)], [True], err)     # once

    def test_dry_run_says_the_second_verdict_follows(self):
        old, _ = self.behind({"DECISIONS.md": LEDGER_1})
        rc, out, err = self.pull("--dry-run")
        self.assertEqual((rc, self.git("rev-parse", "HEAD")), (0, old), out + err)
        self.assertIn("checks its ancestry again", " ".join(out.split()))
        rc, out, _ = self.pull("--dry-run", "--json")
        self.assertTrue([x for x in json.loads(out)["steps"]
                         if "checks its ancestry again" in json.dumps(x)], out)

    # ---- a url with no repository behind it (R17, then R28: refused, where it was a line)

    def test_each_url_with_no_repository_is_refused_beside_one_that_is_judged(self):
        self.install(self.imported())
        bare, gone = Path(self.bare("made-up.git")).as_uri(), "file:///no/such/made-up"
        good = Path(self.top).as_uri()
        for urls, want in (((bare,), [bare]), ((bare, good), [bare]), ((good, bare), [bare]),
                           ((gone, bare), [gone, bare]), ((bare, bare), [bare]), ((good, good), [])):
            with self.subTest(urls=urls):
                self.entries(*urls)
                rc, out, err = self.update("--dry-run")
                self.assertEqual(rc, 1 if want else 0, out + err)
                lines = [x for x in err.splitlines() if "ancestry: refused: local-source: " in x]
                self.assertEqual(len(lines), len(want), err)
                for line, url in zip(lines, want):
                    self.assertIn(url[len("file://"):], line)

    def test_a_url_with_no_repository_is_said_beside_a_refusal(self):
        self.install(self.imported(ledger=LEDGER_1))      # mutant 09 of review 2
        bare = self.bare("made-up.git")
        self.entries(Path(bare).as_uri(), Path(self.top).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertIn("ancestry: refused: local-source: " + bare, err)

    def test_a_bare_repository_inside_an_ordinary_one_is_refused(self):
        plain = self.plain("ordinary")                    # mutant 10
        self.imported()
        inner = self.bare(os.path.join("ordinary", "inner.git"))
        self.install()
        self.entries(Path(inner).as_uri(), Path(plain).as_uri())
        _, err = self.assertNothingRan("--dry-run")
        self.assertIn("ancestry: refused: local-source: " + inner, err)

    def test_one_repository_by_two_spellings_is_judged_once(self):
        self.install(self.imported(ledger=LEDGER_1))      # mutant 05
        self.entries(Path(self.top).as_uri(), Path(self.folded(self.top)).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertEqual(len(said(err)), 2, err)          # the finding, and the card's own line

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
        self.assertEqual(said(err), [])
        rc, out, err = self.update("--yes", "--json")
        self.assertEqual((rc, said(err), "error" in json.loads(out)), (0, [], False), err)

    def test_update_from_a_github_marketplace_is_unchanged_and_says_so(self):
        self.run_stub("plugin", "marketplace", "add", "agentik-dev/agentik")
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("plugin update " + KEY, self.calls())
        lines = said(err)
        self.assertEqual(len(lines), 1, err)
        self.assertIn(UNCHECKED, lines[0])
        self.assertIn("for the marketplace agentik", lines[0])
        for flags in (("--yes", "-q"), ("--yes", "--json"), ("--dry-run", "--json")):
            with self.subTest(flags=flags):
                rc, out, err = self.update(*flags)
                self.assertEqual((rc, said(out + err)), (0, []), out + err)

    def test_a_folder_marketplace_outside_git_is_refused(self):
        self.register(urls=False)                         # R28; R6 said a line and went on
        self.install()
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: local-source: " + self.market, err)

    # ---- a release: gone on with, one line, its package checked (R27)

    def github(self, source=None, version=None, files=None):
        """The agentik marketplace from GitHub with session 1.0.0 installed. With `source`, its
        catalogue names that folder of the marketplace's own copy, which holds `files`."""
        self.run_stub("plugin", "marketplace", "add", "agentik-dev/agentik")
        self.install()
        if source:
            at = os.path.join(self.plugins, "marketplaces", "agentik")
            self.write(os.path.join(at, ".claude-plugin", "marketplace.json"), {
                "name": "agentik", "plugins": [{"name": "session", "source": source}]})
            self.package(os.path.join(at, source), files, version)

    def package(self, root, files=None, version=None, listed=None, lines=None):
        """A package's vendored files, under a manifest of `listed` (or of what they hold)."""
        if version:
            self.write(os.path.join(root, ".claude-plugin", "plugin.json"),
                       {"name": "session", "version": version})
        if files is None:
            return
        vendor = os.path.join(root, "lib", "_vendor")
        for rel, text in files.items():
            self.write(os.path.join(vendor, rel), text)
        rows = files if listed is None else listed
        self.write(os.path.join(vendor, "MANIFEST.sha256"), lines if lines is not None else
                   "# made_up made/up\n" + "".join("%s  %s\n" % (hashlib.sha256(t.encode()).hexdigest(), r)
                                                  for r, t in sorted(rows.items())))

    def claude(self, when, act):
        """`claude` as the stub has it; after `plugin <when>` it runs the shell lines `act`."""
        base = self.make_stub("claude", CLAUDE_STUB, folder=os.path.join(self.tmp, "base"))
        self.make_stub("claude", "#!/bin/sh\n'%s' \"$@\"\nrc=$?\ncase \"$*\" in \"plugin %s \"*)\n%s\n;;\n"
                                 "esac\nexit $rc\n" % (base, when, act))

    def brings(self, version="1.1.0", **package):
        """`claude plugin update` installs session `version`, its package as `package` says."""
        shutil.rmtree(os.path.join(self.tmp, "brought"), True)
        self.package(os.path.join(self.tmp, "brought"), **package)
        self.write(os.path.join(self.home, "versions.json"), {KEY: version})
        self.claude("update", "cp -R '%s/.' '%s'" % (
            os.path.join(self.tmp, "brought"),
            os.path.join(self.plugins, "cache", "agentik", "session", version)))

    def session_placed(self):
        return os.path.exists(os.path.join(self.bindir, "agentik-session"))

    def test_a_whole_release_is_installed_with_one_line(self):
        self.github()
        self.brings(files={"made_up/a.py": "a = 1\n"})
        rc, out, err = self.update("--yes")
        self.assertEqual((rc, self.session_placed(), len(said(err))), (0, True, 1), out + err)
        self.assertIn("no file hashes to check for session", said(err)[0])      # 1.0.0 lists none
        rc, out, err = self.update("--dry-run")
        self.assertEqual((rc, len(said(err))), (0, 1), out + err)
        self.assertNotIn("no file hashes", said(err)[0])  # what is installed now lists its files

    def test_a_release_whose_files_are_not_its_manifests_is_refused(self):
        good = {"made_up/a.py": "a = 1\n"}
        shapes = {"edited": dict(files={"made_up/a.py": "a = 2\n"}, listed=good),
                  "gone": dict(files={}, listed=good),
                  "added": dict(files=dict(good, **{"made_up/b.py": "b = 1\n"}), listed=good),
                  "no row": dict(files=good, lines="# made_up made/up\n"),
                  "no hash": dict(files=good, lines="made_up/a.py\n"),
                  "a path outside": dict(files=good, lines="%s  ../../x\n" % ("ab" * 32))}
        self.github()
        for k, (name, package) in enumerate(shapes.items()):
            with self.subTest(shape=name):
                self.brings(version="1.%d.0" % (k + 1), **package)
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.session_placed()), (1, False), out + err)
                self.assertIn("ancestry: refused: package-hash: " + KEY, err)

    def test_a_release_of_a_lower_version_is_refused(self):
        self.github()
        self.write(os.path.join(self.home, "versions.json"), {KEY: "0.9.0"})
        rc, out, err = self.update("--yes", "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["error"]["code"], self.session_placed()), (1, "ancestry", False), out)
        self.assertIn("version-down: %s: 0.9.0" % KEY, doc["error"]["findings"][0])

    def test_a_release_is_refused_from_the_marketplaces_copy_before_its_install(self):
        good = {"made_up/a.py": "a = 1\n"}
        for name, version, files, finding in (("lower", "0.9.0", good, "version-down"),
                                              ("edited", "1.1.0", good, "package-hash")):
            with self.subTest(shape=name):
                shutil.rmtree(self.plugins, True)
                self.github("./session", version, files)
                at = os.path.join(self.plugins, "marketplaces", "agentik", "session")
                if name == "edited":
                    self.write(os.path.join(at, "lib", "_vendor", "made_up", "a.py"), "a = 2\n")
                before = Path(self.plugins, "installed_plugins.json").read_bytes()
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()), (1, ["plugin marketplace update agentik"]), out + err)
                self.assertIn("ancestry: refused: %s: %s" % (finding, KEY), err)
                self.assertEqual(Path(self.plugins, "installed_plugins.json").read_bytes(), before)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- a record of a local source that is not here, and no record (R28)

    def assertRefusedOrigin(self, record, path, **env):
        """Exit 1, nothing run or written, the record and the path named, and the same in JSON."""
        for flags in (("--yes",), ("--dry-run",)):
            _, err = self.assertNothingRan(*flags, **env)
            lines = [x for x in err.splitlines() if "ancestry: refused: " in x]
            self.assertTrue([x for x in lines if record in x and path in x], err)
        out, err = self.assertNothingRan("--yes", "--json", **env)
        error = json.loads(out)["error"]
        self.assertEqual((error["code"], said(err)), ("ancestry", []))
        self.assertTrue([x for x in error["findings"] if record in x and path in x], out)

    def shapes(self):
        """[(what stands there, a path)] of a recorded folder that is no repository."""
        plain, file = os.path.join(self.tmp, "plain-folder"), os.path.join(self.tmp, "a-file")
        shut, broken = os.path.join(self.tmp, "shut"), os.path.join(self.tmp, "broken")
        for d in (plain, shut, os.path.join(broken, ".git")):
            os.makedirs(d, exist_ok=True)
        self.write(file, "x\n")
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o755)
        found = [("absent", os.path.join(self.tmp, "gone")), ("a file", file),
                 ("no repository", plain), ("a broken .git", broken)]
        return found + ([("unreadable", shut)] if os.geteuid() else [])

    def test_a_marketplace_folder_that_is_no_repository_is_refused(self):
        self.install()
        known = os.path.join(self.plugins, "known_marketplaces.json")
        for what, path in self.shapes():
            with self.subTest(what=what):
                self.write(known, {"agentik": {"source": {"source": "directory", "path": path},
                                               "installLocation": path}})
                if os.path.isdir(path) and os.access(path, os.W_OK):
                    self.write(os.path.join(path, ".claude-plugin", "marketplace.json"), {
                        "name": "agentik", "plugins": [{"name": "session", "source": "./session"}]})
                self.assertRefusedOrigin(known, path)

    def test_a_file_url_with_no_repository_is_refused(self):
        self.install()
        for what, path in self.shapes():
            with self.subTest(what=what):
                self.entries(Path(path).as_uri())
                self.assertRefusedOrigin(os.path.join(self.market, ".claude-plugin", "marketplace.json"), path)

    def test_a_source_checkout_that_is_no_repository_is_refused(self):
        self.make_stub("agy")
        sources = os.path.join(self.state, "agentik-harness", "sources.json")
        config = os.path.join(self.config, "agentik", "config.yaml")
        env = dict(host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        for what, path in self.shapes():
            with self.subTest(what=what):
                self.write(sources, {"agentik-observer": path})
                self.assertRefusedOrigin(sources, path, **env)
                os.unlink(sources)
                self.write(config, "sources:\n  harness: %s\n" % path)
                self.assertRefusedOrigin(config, path, **env)
                os.unlink(config)

    def test_a_damaged_source_record_is_refused(self):
        self.make_stub("agy")
        sources = os.path.join(self.state, "agentik-harness", "sources.json")
        config = os.path.join(self.config, "agentik", "config.yaml")
        env = dict(host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        for path, text in ((sources, "{"), (sources, "[]"), (sources, '{"agentik-harness": 7}'),
                           (sources, '{"agentik-harness": "code/here"}'),
                           (config, "sources: here\n"), (config, "sources:\n  observer: code/here\n")):
            with self.subTest(path=os.path.basename(path), text=text):
                self.write(path, text)
                self.assertRefusedOrigin(path, path, **env)
                os.unlink(path)

    def test_an_install_with_no_record_of_its_origin_is_refused(self):
        self.install()
        known = os.path.join(self.plugins, "known_marketplaces.json")
        for doc in (None, "{", "[]", {}, {"agentik": {}}, {"agentik": {"source": "agentik-dev/agentik"}},
                    {"agentik": {"source": {"source": "directory"}}},
                    {"agentik": {"source": {"source": "directory", "path": "code/here"}}},
                    {"agentik": {"source": {"source": "github"}}},
                    {"agentik": {"source": {"source": "github", "repo": "../here"}}},
                    {"agentik": {"source": {"source": "git", "url": "https://git.example.invalid/a/b"}}}):
            with self.subTest(doc=doc):
                if os.path.exists(known):
                    os.unlink(known)
                if doc is not None:
                    self.write(known, doc)
                self.assertRefusedOrigin(known, "agentik")

    def test_a_marketplace_on_a_local_git_url_is_judged_or_refused(self):
        self.install(self.imported(ledger=LEDGER_1))
        known = os.path.join(self.plugins, "known_marketplaces.json")
        for url in (Path(self.top).as_uri(), self.top):
            self.write(known, {"agentik": {"source": {"source": "git", "url": url}, "installLocation": self.copy_of()}})
            _, err = self.assertNothingRan("--yes")
            self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.write(known, {"agentik": {"source": {"source": "git", "url": "file:///no/such/made-up"},
                                       "installLocation": self.copy_of()}})
        self.assertRefusedOrigin(known, "/no/such/made-up")

    def test_a_release_whose_catalogue_names_a_local_source_is_refused(self):
        self.github()
        at = os.path.join(self.plugins, "marketplaces", "agentik", ".claude-plugin", "marketplace.json")
        self.write(at, {"name": "agentik", "plugins": [{"name": "session", "source": {
            "source": "git-subdir", "url": "file:///no/such/made-up", "path": "plugin"}}]})
        self.assertRefusedOrigin(at, "/no/such/made-up")

    def test_a_damaged_installed_file_is_refused_where_nothing_is_judged(self):
        self.github()
        path = os.path.join(self.plugins, "installed_plugins.json")
        self.write(path, "{")
        self.assertRefusedOrigin(path, path)

    def test_the_observers_own_record_decides_its_https_install(self):
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n")
        self.make_stub("agentik-observer")
        self.make_stub("agy")
        receipt = os.path.join(self.home, ".local", "share", "uv", "tools", "agentik-observer",
                               "uv-receipt.toml")
        row = '[tool]\nrequirements = [{ name = "agentik-observer"%s }]\n'
        env = dict(host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        for text in (None, "", "[tool]\n", row % ', directory = "/made/up"', row % ', editable = "/made/up"',
                     row % ', git = "file:///made/up"', row % ', path = "/made/up.whl"',
                     row % ', url = "https://files.example.invalid/o.whl"'):
            with self.subTest(text=text):
                if text is not None:
                    self.write(receipt, text)
                self.assertRefusedOrigin(receipt, "/made/up" if text and "/made/up" in text else receipt, **env)
        for text in (row % "", row % ', git = "https://github.com/agentik-dev/agentik-observer.git"'):
            with self.subTest(text=text):
                self.write(receipt, text)
                rc, out, err = self.update("--yes", **env)
                self.assertEqual((rc, len(said(err)), len(self.installed_from())), (0, 1, 1), out + err)
                self.assertIn("agentik-observer", said(err)[0])
                os.unlink(os.path.join(self.home, "installed-from.log"))

    # ---- the folder it runs in decides nothing (A3)

    def test_the_working_folder_decides_nothing(self):
        outside, inside = os.path.join(self.tmp, "outside"), self.plain("inside")
        os.makedirs(outside)

        def answers():
            found = []
            for at in (self.work, inside, outside, self.top if os.path.isdir(self.top) else "/", None):
                if at is None:                            # a folder removed under the command
                    at = os.path.join(self.tmp, "removed")
                    os.makedirs(at)
                    p = subprocess.run(["/bin/sh", "-c", "rmdir '%s'; exec '%s' update --host claude --dry-run"
                                        % (at, self.launcher)], cwd=at, env=self.make_env(),
                                       capture_output=True, text=True, timeout=scaled(60))
                    found.append((p.returncode, said(p.stderr)))
                else:
                    rc, _, err = self.run_exec(self.launcher, "update", "--host", "claude", "--dry-run", cwd=at)
                    found.append((rc, said(err)))
            return found

        self.github()
        got = answers()                                   # a release
        self.assertEqual((got[0][0], got), (0, [got[0]] * 5))
        self.imported(ledger=LEDGER_1)
        self.register()
        got = answers()                                   # a repository that is refused
        self.assertEqual((got[0][0], got), (1, [got[0]] * 5))
        self.entries("file:///no/such/made-up")
        got = answers()                                   # a local source that is not here
        self.assertEqual((got[0][0], got), (1, [got[0]] * 5))

    def test_a_projects_own_entry_hides_no_marketplace(self):
        self.imported(ledger=LEDGER_1)
        self.entries(Path(self.plain("other-repository")).as_uri())
        self.entries(Path(self.top).as_uri(), name="acme", market=os.path.join(self.market, "acme"))
        self.run_stub("plugin", "install", "session@acme")
        path = os.path.join(self.plugins, "installed_plugins.json")
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        doc["plugins"][KEY] = [{"scope": "project", "projectPath": self.work, "version": "1.0.0",
                                "installPath": "/x/made-up"}]
        self.write(path, doc)
        for at in (self.work, "/"):
            with self.subTest(at=at):
                rc, out, err = self.run_exec(self.launcher, "update", "--host", "claude", "--yes", cwd=at)
                self.assertEqual((rc, self.calls()), (1, []), out + err)
                self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)

    # ---- the install is bound to the commit that was judged (R30)

    MOVE = "/usr/bin/git -C '%s' -c user.name=T -c user.email=t commit -q --allow-empty -m moved"

    def at_the_install(self, act):
        """A `git` that runs `act` once, at the second reading of HEAD after the pull: the first is
        the verdict's, the second the one before the install."""
        self.make_stub("git", "#!/bin/sh\nn=\"$HOME/../reads\"\ncase \" $* \" in\n*\" pull \"*) echo > \"$n\";;\n"
                              "*\" rev-parse --verify --quiet HEAD \"*) if [ -f \"$n\" ]; then echo >> \"$n\"\n"
                              "  if [ $(wc -l < \"$n\") -eq 3 ]; then\n  %s\n  fi; fi;;\nesac\n"
                              "exec /usr/bin/git \"$@\"\n" % act)

    def edits(self):
        """{what happens between the verdict and the install: (its shell line, its finding)}."""
        at = os.path.join(self.top, "plugins", "harness", "plugin")
        return {"HEAD moved": (self.MOVE % self.top, "moved"),
                "a file edited": ("echo '# x' >> '%s/bin/agentik-harness'" % at, "not-as-judged"),
                "a file added": ("echo 'x = 1' > '%s/added.py'" % at, "not-as-judged"),
                "nothing": (":", None)}

    def test_a_checkout_that_moved_after_its_verdict_is_not_installed(self):
        for k, what in enumerate(("HEAD moved", "a file edited", "a file added", "nothing")):
            with self.subTest(what=what):
                self.top = os.path.join(self.tmp, "bound-%d" % k)
                _, new = self.behind({"later.py": "x = 2\n"})
                act, finding = self.edits()[what]
                self.at_the_install(act)
                rc, out, err = self.pull("--yes")
                if finding is None:
                    self.assertEqual((rc, self.installed_from()), (0, ["install-cli at " + new]), out + err)
                    continue
                self.assertEqual((rc, self.installed_from(), self.placed()), (1, [], False), out + err)
                self.assertIn("ancestry: refused: %s: %s" % (finding, self.top), err)

    def test_the_commands_own_checkout_that_moved_after_its_verdict_is_not_installed(self):
        for k, what in enumerate(("HEAD moved", "a file edited", "a file added", "nothing")):
            with self.subTest(what=what):
                self.top = os.path.join(self.tmp, "own-%d" % k)
                self.behind({"later.py": "x = 2\n"}, whole=True)
                self.write(os.path.join(self.config, "agentik", "config.yaml"),
                           "sources:\n  agentik-observer: %s\n" % self.top)
                act, finding = self.edits()[what]
                self.at_the_install(act)
                rc, out, err = self.own("observer")
                self.assertEqual((rc, self.placed()), (1, False) if finding else (0, True), out + err)
                if finding:
                    self.assertIn("ancestry: refused: %s: %s" % (finding, self.top), err)

    def test_an_install_that_moves_the_shared_checkout_stops_the_next(self):
        self.behind({"later.py": "x = 2\n"})
        self.make_stub("agentik-observer")
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n%s\n" % (self.MOVE % self.top))
        self.write(os.path.join(self.config, "agentik", "config.yaml"),
                   "sources:\n  agentik-observer: %s\n  agentik-harness: %s\n"
                   % (self.top, os.path.join(self.top, "plugins", "harness")))
        rc, out, err = self.pull("--yes", "--json")
        error = json.loads(out)["error"]
        self.assertEqual((rc, error["code"], self.installed_from()),
                         (1, "ancestry", ["uv tool install --force " + self.top]), out + err)
        self.assertIn("ancestry: refused: moved: " + self.top, error["findings"][0])

    def test_a_marketplaces_repository_that_moved_is_not_installed_from(self):
        for k, (when, calls) in enumerate((("marketplace update", 1), ("update", 2))):
            with self.subTest(when=when):
                shutil.rmtree(self.plugins, True)
                shutil.rmtree(self.market, True)
                self.top = os.path.join(self.tmp, "market-%d" % k)
                self.imported()
                self.register()
                self.install()
                self.claude(when, self.MOVE % self.top)
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, len(self.calls()), self.session_placed()), (1, calls, False), out + err)
                self.assertIn("ancestry: refused: moved: " + self.top, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- review 3: what a release is (R35 to R38)

    def copy_of(self, name="agentik"):
        return os.path.join(self.plugins, "marketplaces", name)

    def test_a_release_record_that_also_names_a_path_or_no_kind_is_refused(self):
        self.install(self.imported(ledger=LEDGER_1))      # R35, R36: an import the guard refuses
        top, known, at = self.top, os.path.join(self.plugins, "known_marketplaces.json"), self.copy_of()
        self.write(os.path.join(at, ".claude-plugin", "marketplace.json"),
                   {"name": "agentik", "plugins": [{"name": "session", "source": "./session"}]})
        for source in ({"source": "git", "url": "https://github.com/agentik-dev/agentik.git", "path": top},
                       {"source": "github", "repo": "agentik-dev/agentik", "path": top},
                       {"source": "npm", "package": "agentik", "path": top},
                       {"source": "github", "repo": "agentik-dev/agentik", "ref": 7},
                       {"source": "github", "repo": "agentik-dev/agentik", "mirror": "x"},
                       {"source": "bogus", "url": "https://github.com/a/b"},
                       {"source": 7, "url": "https://github.com/a/b"},
                       {"url": "https://github.com/a/b"},
                       {"source": "git-subdir", "url": "https://github.com/a/b", "path": "../.."}):
            with self.subTest(source=source):
                self.write(known, {"agentik": {"source": source, "installLocation": at}})
                self.assertRefusedOrigin(known, "agentik")
        self.write(known, {"agentik": {"source": {"source": "git-subdir", "url": "https://github.com/a/b",
                                                  "path": "market/sub"}, "installLocation": at}})
        rc, out, err = self.update("--dry-run")
        self.assertEqual((rc, len(said(err))), (0, 1), out + err)
        self.assertIn(UNCHECKED, said(err)[0])

    def test_a_receipt_read_only_in_part_is_refused(self):
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n")
        self.make_stub("agentik-observer")
        self.make_stub("agy")
        receipt = os.path.join(self.home, ".local", "share", "uv", "tools", "agentik-observer", "uv-receipt.toml")
        row = '[tool]\nrequirements = [{ name = "agentik-observer"%s }]\n'
        for text in (row % ", directory = '/made/up'", row % ', mirror = "x"',
                     row % ', directory = ""', row % ', editable = ""', row % ', path = ""',   # V3's note 1
                     row % ', git = ""', row % ', url = ""',
                     row % ', git = "https://github.com/agentik-dev/agentik-observer.git", path = "/made/up"'):
            with self.subTest(text=text):
                self.write(receipt, text)
                self.assertRefusedOrigin(receipt, receipt if "mirror" in text or '= ""' in text else "", host="agy",
                                         AGENTIK_SKIP_SOURCE_PULL="")

    def test_each_plugin_of_a_release_is_held_to_its_own_entry(self):
        self.github()                                     # R37
        at = self.copy_of()
        page = os.path.join(at, ".claude-plugin", "marketplace.json")
        outside = os.path.join(self.tmp, "outside-folder")
        os.makedirs(os.path.join(outside, ".claude-plugin"))
        os.symlink(outside, os.path.join(at, "linked"))
        up = os.path.relpath(outside, at)
        for src, finding, path in (({"source": "url", "url": "https://git.example.invalid/a/b.git"}, "no-record", KEY),
                                   ({"source": "url", "url": "http://localhost:9/x.git"}, "no-record", KEY),
                                   ({"source": "directory", "path": "code/here"}, "no-record", KEY),
                                   (7, "no-record", KEY), ({"source": "command", "command": "x"}, "no-record", KEY),
                                   ("./linked", "local-source", os.path.realpath(outside)),
                                   (up, "local-source", os.path.realpath(outside))):
            with self.subTest(src=src):
                self.write(page, {"name": "agentik", "plugins": [{"name": "session", "source": src}]})
                self.assertRefusedOrigin(page, path)
                _, err = self.assertNothingRan("--dry-run")
                self.assertIn("ancestry: refused: %s: " % finding, err)
        self.imported(ledger=LEDGER_1)                    # a link out to a repository: it is judged
        os.unlink(os.path.join(at, "linked"))
        os.symlink(self.top, os.path.join(at, "linked"))
        self.write(page, {"name": "agentik", "plugins": [{"name": "session", "source": "./linked"}]})
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        for src in ("./session", {"source": "url", "url": "https://github.com/a/b.git", "path": "session"}):
            with self.subTest(src=src):                   # inside the copy, or a release itself
                self.write(page, {"name": "agentik", "plugins": [{"name": "session", "source": src}]})
                rc, out, err = self.update("--dry-run")
                self.assertEqual((rc, len(said(err))), (0, 1), out + err)

    def test_a_record_with_no_absolute_install_location_is_refused_wherever_it_runs(self):
        self.install()                                    # R38
        known = os.path.join(self.plugins, "known_marketplaces.json")
        here, empty = os.path.join(self.tmp, "cwd-with-a-catalogue"), os.path.join(self.tmp, "cwd-empty")
        os.makedirs(empty)
        self.write(os.path.join(here, ".claude-plugin", "marketplace.json"), {"name": "x", "plugins": [
            {"name": "session", "source": {"source": "git-subdir", "url": "file:///no/such/made-up", "path": "p"}}]})
        for doc in ({"source": {"source": "github", "repo": "agentik-dev/agentik"}},
                    {"source": {"source": "github", "repo": "agentik-dev/agentik"}, "installLocation": "."}):
            with self.subTest(doc=doc):
                self.write(known, {"agentik": doc})
                got = []
                for at in (empty, here, None):
                    if at is None:                        # a folder removed under the command
                        at = os.path.join(self.tmp, "removed")
                        os.makedirs(at)
                        p = subprocess.run(["/bin/sh", "-c", "rmdir '%s'; exec '%s' update --host claude --dry-run"
                                            % (at, self.launcher)], cwd=at, env=self.make_env(),
                                           capture_output=True, text=True, timeout=scaled(60))
                        rc, err = p.returncode, p.stderr
                    else:
                        rc, _, err = self.run_exec(self.launcher, "update", "--host", "claude", "--dry-run", cwd=at)
                    got.append((rc, [x for x in said(err) if "refused" in x]))
                self.assertEqual(got, [got[0]] * 3)
                self.assertEqual(got[0][0], 1, got)
                self.assertTrue([x for x in got[0][1] if known in x and "installLocation" in x], got)

    # ---- review 3: the command's own checkout (R40)

    def test_the_commands_own_checkout_with_no_record_is_judged(self):
        for k, (ledger, record, skip) in enumerate(((LEDGER_1, False, ""), (LEDGER_1, False, "1"),
                                                    (LEDGER_1, True, "1"), (None, False, ""),
                                                    (None, False, "1"))):
            with self.subTest(ledger=bool(ledger), record=record, skip=skip):
                for path in (os.path.join(self.bindir, "agentik-harness"),
                             os.path.join(self.state, "agentik-harness", "sources.json")):
                    if os.path.exists(path):
                        os.unlink(path)
                self.top = os.path.join(self.tmp, "own-%d" % k)
                self.behind({"later.py": "x = 2\n"}, whole=True)
                if ledger:
                    self.commit({"DECISIONS.md": ledger}, "a ledger the guard refuses")
                if not record:
                    os.unlink(os.path.join(self.config, "agentik", "config.yaml"))
                rc, out, err = self.run_exec(os.path.join(self.top, "plugins", "harness", "plugin", "bin",
                                                          "agentik-harness"),
                                             "update", "--host", "agy", "--yes", AGENTIK_SKIP_SOURCE_PULL=skip)
                if ledger:
                    self.assertEqual((rc, self.placed()), (1, False), out + err)
                    self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
                else:
                    self.assertEqual((rc, self.placed()), (0, True), out + err)

    # ---- review 3: the commit judged, by content (R41, R42)

    def market_repo(self, k, cache=False):
        """A folder marketplace that is a repository and serves its plugins from itself: a tracked
        file, an untracked one and an ignored one there at the verdict (and `__pycache__`)."""
        shutil.rmtree(self.plugins, True)
        self.market = m = os.path.join(self.tmp, "m%d" % k)
        self.register(urls=False)
        self.install()
        self.write(os.path.join(m, "session", "lib", "a.py"), "a = 1\n")
        self.write(os.path.join(m, ".gitignore"), "ignored.py\n__pycache__/\n")
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "start")):
            subprocess.run([*FIXTURE_GIT, "-C", m, *args], env=self.git_env, check=True, capture_output=True)
        self.write(os.path.join(m, "session", "untracked.py"), "u = 1\n")
        self.write(os.path.join(m, "session", "ignored.py"), "i = 1\n")
        if cache:
            self.write(os.path.join(m, "session", "lib", "__pycache__", "a.cpython-39.pyc"), "made up\n")
        return m

    def test_a_marketplace_folder_changed_out_of_git_status_is_not_installed(self):
        cases = {"nothing": None,
                 "an untracked file edited": "echo 'u = 2' >> '@M@/session/untracked.py'",
                 "an ignored file edited": "echo 'i = 2' >> '@M@/session/ignored.py'",
                 "an ignored file added": "echo 'i = 2' > '@M@/session/lib/ignored.py'",
                 "assume-unchanged, then edited": "/usr/bin/git -C '@M@' update-index --assume-unchanged "
                                                  "session/lib/a.py; echo 'a = 2' >> '@M@/session/lib/a.py'",
                 "skip-worktree, then edited": "/usr/bin/git -C '@M@' update-index --skip-worktree "
                                               "session/lib/a.py; echo 'a = 2' >> '@M@/session/lib/a.py'"}
        for k, (name, act) in enumerate(cases.items()):
            with self.subTest(case=name):
                m = self.market_repo(k, cache=act is None)
                self.claude("marketplace update", (act or ":").replace("@M@", m))
                rc, out, err = self.update("--yes")
                if act is None:
                    self.assertEqual((rc, "plugin update " + KEY in self.calls()), (0, True), out + err)
                else:
                    self.assertEqual((rc, self.calls()), (1, ["plugin marketplace update agentik"]), out + err)
                    self.assertIn("ancestry: refused: not-as-judged: " + m, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_a_source_checkout_changed_out_of_git_status_is_not_installed(self):
        installer = "plugins/harness/plugin/bin/agentik-harness"
        for k, (name, act) in enumerate((
                ("a file git ignores added", "echo 'x = 1' > '@A@/local.py'"),
                ("assume-unchanged, then edited", "/usr/bin/git -C '@T@' update-index --assume-unchanged %s; "
                                                  "echo '# x' >> '@T@/%s'" % (installer, installer)),
                ("skip-worktree, then edited", "/usr/bin/git -C '@T@' update-index --skip-worktree %s; "
                                               "echo '# x' >> '@T@/%s'" % (installer, installer)))):
            with self.subTest(case=name):
                self.top = os.path.join(self.tmp, "src-%d" % k)
                self.behind({"later.py": "x = 2\n", "plugins/harness/plugin/.gitignore": "local.py\n"})
                at = os.path.join(self.top, "plugins", "harness", "plugin")
                self.at_the_install(act.replace("@A@", at).replace("@T@", self.top))
                rc, out, err = self.pull("--yes")
                self.assertEqual((rc, self.installed_from()), (1, []), out + err)
                self.assertIn("ancestry: refused: not-as-judged: " + self.top, err)

    def test_a_catalogue_rewritten_after_its_verdict_is_not_installed_from(self):
        self.imported()
        self.register()
        self.install()
        good, page = self.top, os.path.join(self.market, ".claude-plugin", "marketplace.json")
        self.top = os.path.join(self.tmp, "never-judged")
        self.imported(ledger=LEDGER_1)
        self.write(os.path.join(self.tmp, "new-page.json"),
                   Path(page).read_text().replace(Path(good).as_uri(), Path(self.top).as_uri()))
        self.claude("marketplace update", "cp '%s' '%s'" % (os.path.join(self.tmp, "new-page.json"), page))
        rc, out, err = self.update("--yes")
        self.assertEqual((rc, self.calls()), (1, ["plugin marketplace update agentik"]), out + err)
        self.assertIn("ancestry: refused: not-as-judged: " + page, err)

    # ---- review 3: no version goes down across runs (R39)

    def test_a_lower_version_stays_refused_on_the_next_run(self):
        launcher = os.path.join(self.bindir, "agentik-session")
        for gone in (False, True):
            with self.subTest(launcher_removed=gone):
                for path in (self.plugins, self.state, os.path.join(self.home, ".local", "state")):
                    shutil.rmtree(path, True)
                if os.path.exists(launcher):
                    os.unlink(launcher)
                self.make_stub("claude", CLAUDE_STUB)
                self.write(os.path.join(self.home, "versions.json"), {KEY: "1.0.0"})
                self.github()
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, os.path.exists(launcher)), (0, True), out + err)
                self.write(os.path.join(self.home, "versions.json"), {KEY: "0.9.0"})
                for n in (1, 2):
                    rc, out, err = self.update("--yes")
                    self.assertEqual(rc, 1, out + err)
                    self.assertIn("ancestry: refused: version-down: %s: 0.9.0 is lower than " % KEY, err)
                    if gone and os.path.exists(launcher):
                        os.unlink(launcher)
                for version in ("1.0.0", "1.1.0"):
                    self.write(os.path.join(self.home, "versions.json"), {KEY: version})
                    rc, out, err = self.update("--yes")
                    self.assertEqual((rc, self.session_placed()), (0, True), out + err)

    # ---- review 3: the three live mutants (R43)

    def test_three_behaviours_review_3_found_no_test_for(self):
        self.github()
        known = os.path.join(self.plugins, "known_marketplaces.json")
        row = json.loads(Path(known).read_text())
        page = os.path.join(self.copy_of(), ".claude-plugin", "marketplace.json")
        self.write(known, {"agentik": dict(row["agentik"], source={
            "source": "git", "url": "https://github.com.example.invalid/a/b"})})     # M1
        self.assertRefusedOrigin(known, "agentik")
        self.write(known, row)
        self.write(os.path.join(self.home, "versions.json"), {KEY: "banana"})          # M6
        rc, out, err = self.update("--yes")
        self.assertEqual((rc, self.session_placed()), (1, False), out + err)
        self.assertIn("version-down: %s: banana cannot be compared" % KEY, err)
        os.unlink(os.path.join(self.home, "claude_calls.log"))
        self.write(os.path.join(self.tmp, "new-page.json"), {"name": "agentik", "plugins": [{"name": "session",
                   "source": {"source": "git-subdir", "url": "file:///no/such/made-up", "path": "p"}}]})
        self.write(os.path.join(self.home, "versions.json"), {KEY: "1.1.0"})
        self.claude("marketplace update", "cp '%s' '%s'" % (os.path.join(self.tmp, "new-page.json"), page))
        rc, out, err = self.update("--yes")                                           # M7
        self.assertEqual((rc, self.calls()), (1, ["plugin marketplace update agentik"]), out + err)
        self.assertIn("local-source: /no/such/made-up is what the updated %s names" % page, err)

    # ---- review 4: the fingerprint covers what the install takes, and nothing else (R49)

    BOTH = ["plugin marketplace update agentik", "plugin update " + KEY]

    def test_a_healthy_folder_marketplace_is_installed_from(self):
        fifo = "rm '@M@/session/pipe'; echo x > '@M@/session/pipe'"
        cases = (("a FIFO in an ignored folder", "tmp/pipe", None, 0),
                 ("a file of mode 000 in an ignored folder", "tmp/locked", None, 0),
                 ("an ignored file outside the plugin's folder, appended to", "build.log",
                  "echo x >> '@M@/build.log'", 0),
                 ("an untracked file outside the plugin's folder, appended to", "notes.txt",
                  "echo x >> '@M@/notes.txt'", 0),
                 ("a file of the plugin's folder, edited", "notes.txt", "echo 'a = 2' >> '@M@/session/lib/a.py'", 1),
                 ("a file of the plugin's folder, its mode changed", "notes.txt",        # N5
                  "chmod +x '@M@/session/lib/a.py'", 1),
                 ("a FIFO in the plugin's folder", "session/pipe", None, 0),
                 ("a FIFO in the plugin's folder, replaced by a file", "session/pipe", fifo, 1),
                 ("a FIFO in the plugin's folder, its mode changed", "session/pipe",       # review 5's M1
                  "chmod 600 '@M@/session/pipe'", 1),
                 ("the catalogue file, a field that is no source", "notes.txt",            # review 5's M4
                  "cd '@M@/.claude-plugin'; sed 's/Made up/Made over/' marketplace.json > new; mv new marketplace.json", 1))
        for k, (name, rel, act, code) in enumerate(cases):
            with self.subTest(case=name):
                if "000" in name and not os.geteuid():
                    continue
                m = self.market_repo(20 + k)
                path = os.path.join(m, rel)
                self.write(os.path.join(m, ".gitignore"), "ignored.py\n__pycache__/\ntmp/\nbuild.log\n")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if rel.endswith("pipe"):
                    os.mkfifo(path)
                else:
                    self.write(path, "made up\n")
                    os.chmod(path, 0 if rel.endswith("locked") else 0o644)
                self.claude("marketplace update", (act or ":").replace("@M@", m))
                rc, out, err = self.answered("--yes")
                if code:
                    self.assertEqual((rc, self.calls()), (1, self.BOTH[:1]), out + err)
                    self.assertIn("ancestry: refused: not-as-judged: " + m, err)
                else:
                    self.assertEqual((rc, self.calls()[:2]), (0, self.BOTH), out + err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- review 4: a copy that step 1 itself brings to the catalogue of the commit judged (R50)

    def test_a_copy_that_step_1_brings_to_the_judged_catalogue_is_installed_from(self):
        local = {"source": "git-subdir", "url": "file:///no/such/made-up", "path": "p"}
        for k, case in enumerate(("the judged commit's catalogue", "a local source that is no repository",
                                  "a repository the guard refuses", "a catalogue that is neither",
                                  "outside the copy, a folder that is not there")):           # review 5's M2
            with self.subTest(case=case):
                shutil.rmtree(self.plugins, True)
                rel, refused = ".claude-plugin/marketplace.json", os.path.join(self.tmp, "refused-%d" % k)
                judged = {"name": "agentik", "plugins": [{"name": n, "source": "./%s/plugin" % p}
                                                         for n, p in COMPONENTS]}
                if "guard" in case:
                    self.top = refused
                    self.imported(ledger=LEDGER_1)
                    local = dict(local, url=Path(refused).as_uri())
                self.top = os.path.join(self.tmp, "served-%d" % k)
                if "judged" in case or "neither" in case:
                    self.imported()               # the import's own catalogue: both inside it
                else:                             # no import, which the guard passes whatever it lists
                    self.top = self.plain("served-%d" % k)
                    judged["plugins"].append({"name": "made-up", "source":
                                              "../made-up-gone" if "outside" in case else local})
                    self.commit({rel: json.dumps(judged)}, "a catalogue that names a local source")
                page = os.path.join(self.copy_of(), rel)
                self.write(page, dict(judged, plugins=judged["plugins"][:1]))
                self.install()
                self.write(os.path.join(self.plugins, "known_marketplaces.json"), {"agentik": {
                    "source": {"source": "git", "url": Path(self.top).as_uri()}, "installLocation": self.copy_of()}})
                brought = os.path.join(self.tmp, "brought-%d.json" % k)
                self.write(brought, dict(judged, plugins=judged["plugins"][::-1][:1 if "neither" in case else 9]))
                self.claude("marketplace update", "cp '%s' '%s'" % (brought, page))
                rc, out, err = self.update("--yes")
                if "judged" in case:
                    self.assertEqual((rc, self.calls()[:2]), (0, self.BOTH), out + err)
                else:
                    self.assertEqual((rc, self.calls()), (1, self.BOTH[:1]), out + err)
                    self.assertIn("ancestry: refused: " + {
                        "a local": "local-source: /no/such/made-up", "a repos": "root-ledger: DECISIONS.md",
                        "a catal": "not-as-judged: " + page, "outside": "local-source: " + os.path.realpath(
                            os.path.join(self.copy_of(), "..", "made-up-gone"))}[case[:7]], err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- review 4: a repository with no commit has no HEAD to move (R51)

    def test_the_launcher_under_a_repository_with_no_commit_is_placed(self):
        self.make_stub("agy")
        for k, act in enumerate((None, "echo '# x' >> '@P@/bin/agentik-harness'")):
            with self.subTest(edited=bool(act)):
                above = os.path.join(self.tmp, "no-commit-%d" % k)
                plugin = os.path.join(above, "plugin")
                shutil.copytree(os.path.dirname(os.path.dirname(self.launcher)), plugin)
                subprocess.run([*FIXTURE_GIT, "init", "-q", "-b", "main", above], env=self.git_env, check=True)
                reads = os.path.join(self.tmp, "reads-%d" % k)  # HEAD's third reading is step 4's
                self.make_stub("git", "#!/bin/sh\ncase \" $* \" in *\" rev-parse --verify --quiet HEAD \"*)\n"
                                      "  echo >> '%s'\n  if [ $(wc -l < '%s') -eq 3 ]; then\n  %s\n  fi;;\nesac\n"
                                      "exec /usr/bin/git \"$@\"\n" % (reads, reads, (act or ":").replace("@P@", plugin)))
                rc, out, err = self.run_exec(os.path.join(plugin, "bin", "agentik-harness"),
                                             "update", "--host", "agy", "--yes")
                self.assertEqual((rc, self.placed()), (1, False) if act else (0, True), out + err)
                if act:
                    self.assertIn("ancestry: refused: not-as-judged: " + above, err)
                else:
                    self.assertEqual(Path(reads).read_text().count("\n"), 3)
                    os.unlink(os.path.join(self.bindir, "agentik-harness"))

    def test_a_repository_that_gains_its_first_commit_after_the_verdict_is_not_installed(self):
        for k, code in enumerate((0, 1)):                                              # review 5's M3
            with self.subTest(commits=bool(code)):
                m = self.market_repo(60 + k)
                shutil.rmtree(os.path.join(m, ".git"))
                subprocess.run([*FIXTURE_GIT, "init", "-q", "-b", "main", m], env=self.git_env, check=True)
                self.claude("marketplace update", "/usr/bin/git -C '%s' -c user.name=Test -c user.email=test"
                            "@example.invalid commit -q --allow-empty -m first" % m if code else ":")
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()[:2]), (1, self.BOTH[:1]) if code else (0, self.BOTH), out + err)
                if code:
                    self.assertIn("ancestry: refused: moved: %s: its HEAD is " % m, err)
                    self.assertIn("nothing was judged", err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- review 5: a link is resolved and where it leads is bound (B1); the pluginRoot folder (B2)

    def linked(self, k, plant):
        """market_repo with the shell lines `plant` run in its folder before the update."""
        m = self.market_repo(k)
        subprocess.run(["/bin/sh", "-c", plant], cwd=m, check=True)
        return m

    def test_a_folder_reached_through_a_link_is_bound(self):
        two = "cp -R session real-a; cp -R session real-b; echo 'b = 1' >> real-b/lib/a.py; rm -r session; "
        away = os.path.join(self.tmp, "away")
        cases = (("the entry's folder is a link, left alone", two + "ln -s real-a session", ":", 0),
                 ("the entry's folder is a link, retargeted", two + "ln -s real-a session", "ln -sfn real-b session", 1),
                 ("the link's target, edited", two + "ln -s real-a session", "echo 'a = 2' >> real-a/lib/a.py", 1),
                 ("a link to a link, the second retargeted", two + "ln -s real-a hop; ln -s hop session",
                  "ln -sfn real-b hop", 1),
                 ("a link inside to a folder beside it, left alone",
                  "mkdir shared; echo x > shared/s.py; ln -s ../shared session/shared", "echo x > notes.txt", 0),
                 ("a link inside to a folder beside it, its file edited",
                  "mkdir shared; echo x > shared/s.py; ln -s ../shared session/shared", "echo y >> shared/s.py", 1),
                 ("a link inside to a file outside the marketplace, edited",
                  "mkdir -p '%s'; echo x > '%s/f.py'; ln -s '%s/f.py' session/f.py" % (away, away, away),
                  "echo y >> '%s/f.py'" % away, 1),
                 ("a link to a file that a folder's walk leaves out, edited",
                  "echo x > session/lib/a.pyc; ln -s lib/a.pyc session/run", "echo y >> session/lib/a.pyc", 1),
                 ("a link that led nowhere, its target made", "ln -s ../late session/late", "echo y > late", 1),
                 ("links that lead to one another", "ln -s ../session session/up; ln -s round session/round", ":", 0),
                 ("the catalogue file is a link, its target edited",
                  "mv .claude-plugin/marketplace.json catalogue.json; "
                  "ln -s ../catalogue.json .claude-plugin/marketplace.json",
                  "sed 's/Made up/Made over/' catalogue.json > new; mv new catalogue.json", 1))
        for k, (name, plant, act, code) in enumerate(cases):
            with self.subTest(case=name):
                m = self.linked(70 + k, plant)
                self.claude("marketplace update", "cd '%s'; %s" % (m, act))
                rc, out, err = self.answered("--yes")
                self.assertEqual((rc, self.calls()[:2]), (1, self.BOTH[:1]) if code else (0, self.BOTH), out + err)
                if code:
                    self.assertIn("ancestry: refused: not-as-judged: " + m, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_the_plugin_root_folder_is_bound(self):
        page = os.path.join(".claude-plugin", "marketplace.json")
        plant = "mkdir plugins; mv session plugins/session"
        cases = (("nothing", "./plugins", ":", None),
                 ("a file outside it", "./plugins", "echo x > notes.txt", None),
                 ("the plugin's file, edited", "./plugins", "echo 'a = 2' >> plugins/session/lib/a.py", "not-as-judged: "),
                 ("a file beside the plugin's folder", "plugins", "echo x > plugins/shared.py", "not-as-judged: "),
                 ("a folder outside the marketplace", "../elsewhere", ":", "no-record: "),
                 ("no string", 7, ":", "no-record: "))
        for k, (name, root, act, finding) in enumerate(cases):
            with self.subTest(case=name):
                m = self.linked(90 + k, plant)
                self.write(os.path.join(m, page), {
                    "name": "agentik", "metadata": {"pluginRoot": root},
                    "plugins": [{"name": n, "source": n} for n, _ in COMPONENTS]})
                self.claude("marketplace update", "cd '%s'; %s" % (m, act))
                rc, out, err = self.update("--yes")
                calls = self.calls()
                if finding is None:
                    self.assertEqual((rc, calls[:2]), (0, self.BOTH), out + err)
                else:
                    self.assertEqual((rc, calls), (1, self.BOTH[:1] if "not" in finding else []), out + err)
                    self.assertIn("ancestry: refused: " + finding + m, err)
                if calls:
                    os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- the rest's review 1: one reading of an entry, metadata.pluginRoot included (V3's F1, F2)

    PAGE = os.path.join(".claude-plugin", "marketplace.json")

    def catalogue(self, at, src, root=None, **more):
        """The marketplace file at `at`: session's `source` is `src`, under a pluginRoot `root`."""
        doc = {"name": "agentik", "plugins": [{"name": "session", "source": src}]}
        self.write(os.path.join(at, self.PAGE), dict(doc, **({} if root is None else {"metadata": {"pluginRoot": root}})))

    def test_a_plugin_root_hides_no_local_source_of_a_release(self):
        self.imported(ledger=LEDGER_1)                    # a repository that the guard refuses
        plain = os.path.join(self.tmp, "plain-outside")
        self.package(os.path.join(plain, "session"), {"a.py": "a = 1\n"}, "1.1.0")
        real, judged = os.path.realpath(plain), "root-ledger: DECISIONS.md"
        link, whole = ("plugins/session", os.path.join(plain, "session")), ("plugins", plain)
        cases = (("no root, a link to a refused repository", ("plugins/session", self.top), None, "./plugins/session", judged),
                 ("a link to a refused repository", ("plugins/session", self.top), "./plugins", "session", judged),
                 ("no root, a link to a plain folder", link, None, "./plugins/session", "local-source: " + real),
                 ("a link to a plain folder", link, "./plugins", "session", "local-source: " + real),
                 ("the root with no ./", link, "plugins", "session", "local-source: " + real),
                 ("the root itself a link out", whole, "./plugins", "session", "local-source: " + real),
                 ("a path of its own, beside a root", link, "./plugins", "./plugins/session", "local-source: " + real),
                 ("a path up and out, beside a root", None, "./plugins", "../made-up", "local-source: "),
                 ("a root that leaves the marketplace", None, "../../../../plain-outside", "session", "no-record: " + KEY),
                 ("an absolute root", None, plain, "session", "no-record: " + KEY),
                 ("an empty root", None, "", "session", "no-record: " + KEY),
                 ("a root that is no string", None, 7, "session", "no-record: " + KEY),
                 ("a folder of the copy", None, "./plugins", "session", None),
                 ("a folder of the copy by its path", None, "./plugins", "./plugins/session", None))
        for name, linked, root, src, finding in cases:
            with self.subTest(case=name):
                shutil.rmtree(self.plugins, True)
                self.github()
                at = self.copy_of()
                if linked:
                    os.makedirs(os.path.dirname(os.path.join(at, linked[0])), exist_ok=True)
                    os.symlink(linked[1], os.path.join(at, linked[0]))
                else:
                    self.package(os.path.join(at, "plugins", "session"), {"a.py": "a = 1\n"}, "1.1.0")
                self.catalogue(at, src, root)
                if finding:
                    _, err = self.assertNothingRan("--yes")
                    self.assertIn("ancestry: refused: " + finding, err)
                    continue
                self.brings(files={"a.py": "a = 1\n"})
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()[:2], len(said(err))), (0, self.BOTH, 1), out + err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_a_catalogue_that_step_1_brings_is_read_under_its_plugin_root(self):
        plain = os.path.join(self.tmp, "plain-outside")
        os.makedirs(plain)
        first = {"name": "session", "source": "./session"}
        made = {"name": "made-up", "source": "x"}
        cases = (("no root", None, None, [first, dict(made, source="./plugins/x")], "local-source: " + os.path.realpath(plain)),
                 ("a root", "./plugins", "./plugins", [first, made], "local-source: " + os.path.realpath(plain)),
                 ("the root alone is new", "./other", "./plugins", [dict(first, source="x")],
                  "local-source: " + os.path.realpath(plain)),
                 ("a refused root is new", "./other", "../plugins", [dict(first, source="x")], "no-record: " + KEY),
                 ("a folder of the copy", "./other", "./other", [first, made], None))
        for k, (name, was, root, listed, finding) in enumerate(cases):
            with self.subTest(case=name):
                shutil.rmtree(self.plugins, True)
                self.top, at = self.plain("root-served-%d" % k), self.copy_of()
                judged = {"name": "agentik", "plugins": listed, "metadata": {"pluginRoot": root} if root else {}}
                self.commit({".claude-plugin/marketplace.json": json.dumps(judged)}, "a catalogue under a root")
                self.write(os.path.join(at, self.PAGE), dict(judged, plugins=listed[:1],
                                                             metadata={"pluginRoot": was} if was else {}))
                os.makedirs(os.path.join(at, "plugins"))
                os.symlink(plain, os.path.join(at, "plugins", "x"))
                self.install()
                self.write(os.path.join(self.plugins, "known_marketplaces.json"), {"agentik": {
                    "source": {"source": "git", "url": Path(self.top).as_uri()}, "installLocation": at}})
                brought = os.path.join(self.tmp, "root-brought-%d.json" % k)
                self.write(brought, judged)
                self.claude("marketplace update", "cp '%s' '%s'" % (brought, os.path.join(at, self.PAGE)))
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()[:2]), (1, self.BOTH[:1]) if finding else (0, self.BOTH), out + err)
                if finding:
                    self.assertIn("ancestry: refused: " + finding, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_a_path_of_a_local_repositorys_copy_is_judged_where_it_leads(self):
        self.imported(ledger=LEDGER_1)
        refused, plain = self.top, os.path.join(self.tmp, "plain-outside")
        os.makedirs(plain)
        away = "local-source: " + os.path.realpath(plain)
        cases = (("a link to a refused repository", refused, "./plugins/x", None, ":", "root-ledger: DECISIONS.md"),
                 ("a link to a plain folder", plain, "./plugins/x", None, ":", away),
                 ("a link to a plain folder, under a root", plain, "x", "./plugins", ":", away),
                 ("a root that leaves the copy", None, "x", "../plugins", ":", "no-record: " + KEY),
                 ("step 1 brings the link", None, "./plugins/x", None, "rmdir '@X@'; ln -s '%s' '@X@'" % plain, away),
                 ("step 1 takes the link away", plain, "./plugins/x", None, "rm '@X@'; mkdir '@X@'", None),
                 ("a folder of the copy", None, "x", "./plugins", ":", None))
        for k, (name, target, src, root, act, finding) in enumerate(cases):
            with self.subTest(case=name):
                shutil.rmtree(self.plugins, True)
                self.top, at = self.plain("copied-%d" % k), self.copy_of()
                self.catalogue(at, src, root)
                self.commit({self.PAGE: Path(at, self.PAGE).read_text(encoding="utf-8")}, "the copy's catalogue")
                held = os.path.join(at, "plugins", "x")
                os.makedirs(os.path.dirname(held))
                os.symlink(target, held) if target else os.mkdir(held)
                self.install()
                self.write(os.path.join(self.plugins, "known_marketplaces.json"), {"agentik": {
                    "source": {"source": "git", "url": Path(self.top).as_uri()}, "installLocation": at}})
                self.claude("marketplace update", act.replace("@X@", held))
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()[:2]), (1, self.BOTH[:1]) if finding else (0, self.BOTH), out + err)
                if finding:
                    self.assertIn("ancestry: refused: " + finding, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_a_release_is_checked_below_its_plugin_root_before_its_install(self):
        plain = os.path.join(self.tmp, "plain-outside")
        self.package(os.path.join(plain, "session"), {"a.py": "a = 1\n"}, "1.1.0")
        cases = (("a lower version, no root", "./plugins/session", None, ":", "version-down: " + KEY),
                 ("a lower version", "session", "./plugins", ":", "version-down: " + KEY),
                 ("step 1 brings a root that leaves the copy", "session", "./plugins",
                  "sed 's/[.]\\/plugins/..\\/plugins/' '@P@' > '@P@.new'; mv '@P@.new' '@P@'", "no-record: " + KEY),
                 ("step 1 brings a link out of the copy", "session", "./plugins",
                  "rm -r '@A@/plugins/session'; ln -s '%s/session' '@A@/plugins/session'" % plain,
                  "local-source: " + os.path.realpath(plain)))
        for name, src, root, act, finding in cases:
            with self.subTest(case=name):
                shutil.rmtree(self.plugins, True)
                self.github()
                at = self.copy_of()
                self.package(os.path.join(at, "plugins", "session"), {"a.py": "a = 1\n"},
                             "0.9.0" if "lower" in name else "1.1.0")
                self.catalogue(at, src, root)
                self.claude("marketplace update", act.replace("@A@", at).replace("@P@", os.path.join(at, self.PAGE)))
                rc, out, err = self.update("--yes")
                self.assertEqual((rc, self.calls()), (1, self.BOTH[:1]), out + err)
                self.assertIn("ancestry: refused: " + finding, err)
                os.unlink(os.path.join(self.home, "claude_calls.log"))

    def test_an_entry_that_leaves_a_folder_marketplace_is_a_source_of_its_own(self):
        self.imported(ledger=LEDGER_1)                    # hq ADR 163: its repository is judged too
        refused, self.top = self.top, os.path.join(self.tmp, "accepted")
        self.imported()
        accepted, plain = self.top, os.path.join(self.tmp, "plain-outside")
        self.package(plain, {"a.py": "a = 1\n"}, "1.1.0")
        inside = os.path.join("plugins", "session", "plugin")
        judged, moved = "root-ledger: DECISIONS.md", "git -C '%s' commit -q --allow-empty -m moved" % accepted
        cases = (("a link into a refused repository", os.path.join(refused, inside), None, ":", judged),
                 ("a link into a refused repository, under a root", os.path.join(refused, inside), "./held", ":", judged),
                 ("a path up and out into a refused repository", refused, "up", ":", judged),
                 ("a link to a folder of no repository", plain, None, ":", "local-source: " + os.path.realpath(plain)),
                 ("a link into an accepted repository", os.path.join(accepted, inside), None, ":", None),
                 ("a link into an accepted repository that moves", os.path.join(accepted, inside), None, moved, "moved: "))
        for k, (name, target, how, act, finding) in enumerate(cases):
            with self.subTest(case=name):
                m = self.market_repo(120 + k)
                shutil.rmtree(os.path.join(m, "session"))
                if how == "up":
                    self.catalogue(m, os.path.relpath(os.path.join(target, inside), m))
                else:
                    held = os.path.join(m, how or ".", "session")
                    os.makedirs(os.path.dirname(held), exist_ok=True)
                    os.symlink(target, held)
                    self.catalogue(m, "session" if how else "./session", how)
                self.claude("marketplace update", "\n".join(
                    ["export %s='%s'" % x for x in self.git_env.items() if x[0].startswith("GIT")] + [act]))
                rc, out, err = self.update("--yes")
                ran = self.BOTH if finding is None else self.BOTH[:1] if act == moved else []
                self.assertEqual((rc, self.calls()[:2]), (int(finding is not None), ran), out + err)
                if finding:
                    self.assertIn("ancestry: refused: " + finding, err)
                if ran:
                    os.unlink(os.path.join(self.home, "claude_calls.log"))

    # ---- review 4: a receipt is read whole, its comments aside, and names the observer once (R52)

    def test_a_receipt_with_a_comment_or_two_rows_of_the_name_is_read_whole(self):
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n")
        self.make_stub("agentik-observer")
        self.make_stub("agy")
        receipt = os.path.join(self.home, ".local", "share", "uv", "tools", "agentik-observer", "uv-receipt.toml")
        row, env = '{ name = "agentik-observer"%s }', dict(host="agy", AGENTIK_SKIP_SOURCE_PULL="")
        local = row % ', directory = "/made/up"'
        for name, text, finding in (
                ("a comment before a local row", "# requirements = [%s]\nrequirements = [%s]\n" % (row % "", local),
                 "local-source: /made/up"),
                ("a plain row, then a local one", "requirements = [%s, %s]\n" % (row % "", local), "no-record"),
                ("the long form", '[[tool.requirements]]\nname = "agentik-observer"\ndirectory = "/made/up"\n',
                 "no-record"),
                ("a plain row", "requirements = [%s]\n" % (row % ""), None),
                ("a comment that names a folder, then a plain row",
                 "  # requirements = [%s]\nrequirements = [%s]\n" % (local, row % ""), None)):
            with self.subTest(receipt=name):
                self.write(receipt, "[tool]\n" + text)
                rc, out, err = self.update("--dry-run", **env)
                self.assertEqual((rc, len(said(err))), (0, 1) if finding is None else (1, 1), out + err)
                self.assertIn(UNCHECKED if finding is None else "ancestry: refused: " + finding, said(err)[0])
                self.assertIn(receipt if finding else "agentik-observer", said(err)[0])

    # ---- review 5: the receipt is read by a TOML reader (B3, R57)

    def test_a_receipt_is_read_as_toml(self):
        from agentik_suite import update
        row, local = '{ name = "agentik-observer"%s }', ', directory = "/made/{up}"'
        up = {"name": "agentik-observer", "directory": "/made/{up}"}
        plain, tool = {"name": "agentik-observer"}, "[tool]\n"
        after = 'entrypoints = [\n    { name = "o", install-path = "/b/o", from = "agentik-observer" },\n]\n\n' \
                '[tool.options]\nexclude-newer = "2026-01-01T00:00:00Z"\nindex = [{ url = "u", default = true }]\n'
        read = (("braces, then a comment (c9)", "requirements = [%s] # was %s\n" % (row % local, row % ""), up),
                ("a quoted key, then a comment (c10)",
                 'requirements = [{ "name" = "agentik-observer", \'directory\' = \'/made/{up}\' }] # %s\n' % (row % ""), up),
                ("braces alone (c11)", "requirements = [%s]\n" % (row % local), up),
                ("a comment that names a local row (c8)", "requirements = [%s] # %s\n" % (row % "", row % local), plain),
                ("rows over lines", "requirements = [ # made up\n  %s, # one\n  { name = 'other' },\n]\n" % (row % ""), plain),
                ("a hash in a string", "requirements = [%s]\n" % (row % ', directory = "/made/#up"'),
                 dict(up, directory="/made/#up")))
        refused = (("a multi-line string that holds a row (c12)",
                    'note = """\n%s"""\nrequirements = [%s]\n' % (row % "", row % local)),
                   ("two rows of the name", "requirements = [%s, %s]\n" % (row % "", row % local)),
                   ("a key twice", "requirements = [%s]\n" % (row % ', name = "x"')),
                   ("the list twice", "requirements = [%s]\nrequirements = []\n" % (row % "")),
                   ("a value that is no string", "requirements = [%s]\n" % (row % ", directory = 7")),
                   ("two sources", "requirements = [%s]\n" % (row % (local + ', url = "https://x.invalid/a"'))),
                   ("no end", "requirements = [%s\n" % (row % "")),
                   ("words after a value", "requirements = [%s] x\n" % (row % "")),
                   ("a header into the row", "requirements = [%s]\n[tool.requirements]\nx = 1\n" % (row % "")),
                   ("a header that adds a row", 'requirements = [%s]\n[[tool.requirements]]\nname = "x"\n' % (row % "")),
                   ("an inline table added to", "requirements = [%s]\nx = { y = 1 }\nx.z = 1\n" % (row % "")),
                   ("rows under headers", '[[tool.requirements]]\nname = "agentik-observer"\n'),
                   ("another table", "[other]\nrequirements = [%s]\n" % (row % "")),
                   ("too deep", "requirements = %s\n" % ("[" * 100000)))
        for name, text, want in read:
            with self.subTest(receipt=name):
                self.assertEqual(update.receipt_row(tool + text + after), want)
                self.assertEqual(update.receipt_row((tool + text + after).replace("\n", "\r\n")), want)
        for name, text in refused:
            with self.subTest(receipt=name):
                self.assertIsNone(update.receipt_row(tool + text + after))
        try:
            import tomllib
        except ImportError:                     # 3.9: the reader is held to the library under 3.12
            return
        for name, text, _ in read:
            with self.subTest(library=name):
                def plainly(v):
                    return {k: plainly(x) for k, x in v.items()} if isinstance(v, dict) else \
                        [plainly(x) for x in v] if isinstance(v, list) else v if isinstance(v, str) else (
                            {True: "true", False: "false"}[v],)
                self.assertEqual(update.Toml(tool + text + after).read(), plainly(tomllib.loads(tool + text + after)))

    def test_a_local_receipt_beside_a_comment_is_refused(self):
        self.make_stub("uv", "#!/bin/sh\necho \"uv $*\" >> \"$HOME/installed-from.log\"\n")
        self.make_stub("agentik-observer")
        self.make_stub("agy")
        receipt = os.path.join(self.home, ".local", "share", "uv", "tools", "agentik-observer", "uv-receipt.toml")
        for name in ("name", '"name"'):
            with self.subTest(key=name):
                self.write(receipt, '[tool]\nrequirements = [{ %s = "agentik-observer", directory = "/made/{up}" }] '
                                    '# was { name = "agentik-observer" }\n' % name)
                self.assertRefusedOrigin(receipt, "/made/{up}", host="agy", AGENTIK_SKIP_SOURCE_PULL="")

    # ---- review 4: the three live mutants (R53; N5 is a case of the healthy folder marketplace)

    def test_the_launchers_version_holds_where_no_other_record_does(self):
        versions = os.path.join(self.home, "versions.json")                           # N4
        self.write(versions, {KEY: "1.0.0"})
        self.github()
        rc, out, err = self.update("--yes")
        self.assertEqual((rc, self.session_placed()), (0, True), out + err)
        self.write(versions, {KEY: "0.9.0"})
        for journal in (True, False):  # the host holds 0.9.0 after the first; then the journal goes
            rc, out, err = self.update("--yes")
            self.assertEqual((rc, self.session_placed()), (1, True), out + err)
            self.assertIn("ancestry: refused: version-down: %s: 0.9.0 is lower than 1.0.0" % KEY, err)
            for path in (self.state, os.path.join(self.home, ".local", "state")):
                shutil.rmtree(path, True)

    def test_a_folder_with_no_fingerprint_is_never_passed(self):
        from agentik_suite import update                                              # N7
        top = self.plain("no-fingerprint")
        one = update.Update.__new__(update.Update)
        one.env = self.make_env()
        one.bound = {"k": (top, one._head(top), {})}
        self.assertEqual((len(one.bound["k"][1]), one.shifted("k")), (40, None))
        self.assertIn("ancestry: refused: not-as-judged: " + top, one.shifted("k", top) or "")


if __name__ == "__main__":
    unittest.main()
