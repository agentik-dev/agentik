"""Row s2-cutover-ancestry-refusal R6 and R7: `agentik update` refuses, before its first command,
where a repository on this machine that it would install from holds an `import.lock` and a final
tag or an installed plugin's commit is not in the import, or the root ledger does not resolve.
A source checkout is judged again between its pull and the install that uses it (R14), also where
the pull failed after it moved HEAD (R22), and each `file://` url with no repository behind it is
said to be unjudged (R17).

Every repository, home, state root and marketplace folder is a temporary one, `claude` and `ps`
are stubs, and the suite runs from a copy of plugin/ that is no git checkout."""

import json
import os
import re
import shutil
import signal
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
            subprocess.run(["git", "-C", self.tmp, *args], env=self.git_env, check=True)
        return path

    def bare(self, name):
        path = os.path.join(self.tmp, name)
        subprocess.run(["git", "-C", self.tmp, "clone", "-q", "--bare", self.top, path],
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
                self.assertEqual(said(err), [])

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
        self.assertIn("update --dry-run", doc["error"]["remedy"])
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

    # ---- a url with no repository behind it (R17)

    def test_each_url_with_no_repository_is_said_beside_one_that_is_judged(self):
        self.install(self.imported())
        bare, gone = Path(self.bare("made-up.git")).as_uri(), "file:///no/such/made-up"
        good = Path(self.top).as_uri()
        for urls, want in (((bare,), [bare]), ((bare, good), [bare]), ((good, bare), [bare]),
                           ((gone, bare), [gone, bare]), ((bare, bare), [bare]), ((good, good), [])):
            with self.subTest(urls=urls):
                self.entries(*urls)
                rc, out, err = self.update("--dry-run")
                self.assertEqual(rc, 0, out + err)
                lines = [x for x in said(err) if UNCHECKED in x]
                self.assertEqual(len(lines), len(want), err)
                for line, url in zip(lines, want):
                    self.assertIn(url, line)
                    self.assertNotIn("on this machine", line)
        self.entries(bare, good)
        for flags in (("--dry-run", "-q"), ("--dry-run", "--json")):
            rc, out, err = self.update(*flags)
            self.assertEqual((rc, said(out + err)), (0, []), out + err)

    def test_a_url_with_no_repository_is_said_beside_a_refusal(self):
        self.install(self.imported(ledger=LEDGER_1))      # mutant 09 of review 2
        bare = Path(self.bare("made-up.git")).as_uri()
        self.entries(bare, Path(self.top).as_uri())
        _, err = self.assertNothingRan("--yes")
        self.assertIn("ancestry: refused: root-ledger: DECISIONS.md", err)
        self.assertEqual([bare in x for x in said(err) if UNCHECKED in x], [True], err)

    def test_a_bare_repository_inside_an_ordinary_one_is_said(self):
        plain = self.plain("ordinary")                    # mutant 10
        self.imported()
        inner = Path(self.bare(os.path.join("ordinary", "inner.git"))).as_uri()
        self.install()
        self.entries(inner, Path(plain).as_uri())
        rc, out, err = self.update("--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([inner in x for x in said(err)], [True], err)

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

    def test_a_folder_marketplace_outside_git_says_so(self):
        self.register(urls=False)
        self.install()
        rc, out, err = self.update("--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([UNCHECKED in x for x in said(err)], [True], err)


if __name__ == "__main__":
    unittest.main()
