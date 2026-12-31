"""agentik_core.ancestry: the check a cutover and an upgrade run before they write any file
(hq ADR 146, ADR 142's prefix lookup). Every `<name>-final` tag and the commit of every installed
plugin of this marketplace must be an ancestor of the import; the root ledger and each plugin's
source must be case-exact entries of the tree. A replay of five old repository shapes asserts
the installed versions and every edit-gates list unchanged around the check.

Every repository and installed-plugins file here is a scratch one under a temp folder, with
made-up names and identities; no test reads the real home or a real installed-plugins file.

    cd packages/commons && /usr/bin/python3 -m unittest tests/test_ancestry.py
"""

import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
if sys.path[:1] != [str(LIB)]:
    sys.path.insert(0, str(LIB))
from agentik_core import ancestry  # noqa: E402

DATE = "2026-01-01T00:00:00+0000"
MARKET = "suite"
COMPONENTS = (("alpha", "plugins/alpha"), ("beta", "plugins/beta"))
LEDGER_2 = "---\nformat: 2\n---\n# Decisions\n\n## In force\n"
LEDGER_1 = "# Decisions\n\n## 1. A made-up first decision\n\nIt holds.\n"
FAKE = "ab" * 20
WORK = None


def setUpModule():
    global WORK
    WORK = Path(tempfile.mkdtemp(prefix="ancestry-test-")).resolve()


def tearDownModule():
    shutil.rmtree(str(WORK), ignore_errors=True)


def fixture_env():
    home = WORK / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "LANG": "en_US.UTF-8",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test Builder",
        "GIT_AUTHOR_EMAIL": "builder@example.invalid",
        "GIT_COMMITTER_NAME": "Test Builder",
        "GIT_COMMITTER_EMAIL": "builder@example.invalid",
        "GIT_AUTHOR_DATE": DATE,
        "GIT_COMMITTER_DATE": DATE,
    }


def marketplace(sources=None):
    sources = sources or {n: "./%s/plugin" % p for n, p in COMPONENTS}
    return json.dumps({"name": MARKET, "owner": {"name": "made-up"},
                       "plugins": [{"name": n, "source": s} for n, s in sources.items()]},
                      indent=2) + "\n"


class Git:
    def __init__(self, path):
        self.path = path
        self.env = fixture_env()
        if path.exists():
            shutil.rmtree(str(path))
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(path.parent), "init", "-q", "-b", "main", str(path)],
                       env=self.env, check=True)
        for key, value in (("maintenance.auto", "false"), ("gc.auto", "0")):  # no background repack
            subprocess.run(["git", "-C", str(path), "config", key, value], env=self.env, check=True)

    def git(self, *args, check=True):
        out = subprocess.run(["git", "-C", str(self.path)] + list(args),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        if check and out.returncode != 0:
            raise AssertionError("git %s: %s" % (" ".join(args), out.stderr.decode()))
        return out.stdout.decode().strip()

    def write(self, files, links=None):
        for rel, text in files.items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        for rel, target in (links or {}).items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.exists() or p.is_symlink():
                p.unlink()
            os.symlink(target, str(p))

    def commit(self, files, msg="change", links=None, remove=()):
        self.write(files, links)
        for rel in remove:
            self.git("rm", "-q", "-r", "--", rel)
        names = list(files) + list(links or {})
        if names:
            self.git("add", "-f", "--", *names)
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")


def component_files(name, prefix, links=False):
    files = {"%s/plugin/.claude-plugin/plugin.json" % prefix:
             json.dumps({"name": name, "version": "1.0.0"}) + "\n",
             "%s/.claude/edit-gates" % prefix: "CLAUDE.md\n"}
    if not links:
        files["%s/CLAUDE.md" % prefix] = "# %s rules\n" % name
    return files


class Top(Git):
    """A scratch import: each component's history, its `-final` tag, then the root files."""

    def __init__(self, name, ledger=LEDGER_2, decisions_dir=True, sources=None, extra=None,
                 links=None, versions=None, components=COMPONENTS, lock=None):
        """`lock`: True writes an `import.lock` row a component, at its tag's commit; a dict puts
        another commit in a row, None for no row; None (the default) writes no such file."""
        super().__init__(WORK / name)
        self.tags = {}
        for comp, prefix in components:
            self.tags[comp] = self.commit(component_files(comp, prefix, bool(links)),
                                          "import %s" % comp)
            self.git("tag", "-a", "-m", "the last commit of %s" % comp, comp + "-final")
        root = {"components.tsv": "# name\tprefix\tsource\n" + "".join(
                    "%s\t%s\tmade-up-%s\n" % (c, p, c) for c, p in components),
                ".claude-plugin/marketplace.json": marketplace(
                    sources or {c: "./%s/plugin" % p for c, p in components}),
                "DECISIONS.md": ledger,
                ".claude/edit-gates": "CLAUDE.md\nDECISIONS.md\ndecisions/log.jsonl\n"}
        if decisions_dir:
            root["decisions/log.jsonl"] = "{}\n"
        if not links:
            root["CLAUDE.md"] = "# root rules\n"
        if lock is not None:
            root["import.lock"] = self.lock_text(components, {} if lock is True else lock)
        root.update(extra or {})
        self.main = self.commit(root, "the root's files", links=links)
        self.installed = WORK / (name + "-home") / ".claude" / "plugins" / "installed_plugins.json"
        versions = versions or {}
        self.write_installed({
            "%s@%s" % (c, MARKET): [{"scope": "user", "version": versions.get(c, "1.0.0"),
                                     "installPath": "/made-up/cache/%s" % c,
                                     "gitCommitSha": self.tags[c]}]
            for c, _p in components})

    def lock_text(self, components, commits):
        rows = [(c, p, commits.get(c, self.tags[c])) for c, p in components]
        return "# name\tprefix\tcommit\ttree\n" + "".join(
            "%s\t%s\t%s\t%s\n" % (c, p, oid, "cd" * 20) for c, p, oid in rows if oid)

    def write_installed(self, plugins, version=2):
        self.installed.parent.mkdir(parents=True, exist_ok=True)
        self.installed.write_text(json.dumps({"version": version, "plugins": plugins}, indent=2),
                                  encoding="utf-8")

    def installed_data(self):
        return json.loads(self.installed.read_text(encoding="utf-8"))

    def set_entry(self, key, **fields):
        data = self.installed_data()
        entry = data["plugins"].setdefault(key, [{"scope": "user", "version": "1.0.0"}])[0]
        for k, v in fields.items():
            if v is None:
                entry.pop(k, None)
            else:
                entry[k] = v
        self.installed.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def off_ref(self):
        """A commit on a branch main never merged."""
        return self.off_ref_of("plugins/alpha")

    def off_ref_of(self, prefix):
        self.git("checkout", "-q", "-b", "elsewhere")
        sha = self.commit({prefix + "/later.py": "x = 2\n"}, "a commit main lacks")
        self.git("checkout", "-q", "main")
        return sha


def run(top, ref="refs/heads/main", installed=None, env=None):
    return ancestry.check(str(top.path), str(installed or top.installed), ref=ref,
                          env=env or top.env)


def found(v, reason):
    return {r.path for r in v.refusals if r.reason == reason}


class Check(unittest.TestCase):
    def top(self, **kw):
        return Top(self.id().rsplit(".", 1)[-1][5:60], **kw)

    def test_an_import_holding_every_tag_and_installed_commit_is_accepted(self):
        t = self.top()
        v = run(t)
        self.assertEqual((v.code, v.refusals, v.error, v.named), (0, (), None, ()))
        self.assertEqual(v.stats["plugins"], 2)

    def test_a_missing_final_tag_is_refused(self):
        t = self.top()
        t.git("tag", "-d", "beta-final")
        t.git("branch", "beta-final", t.main)        # a branch of that name is no tag
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "final-tag-missing"), {"beta-final"})

    def test_a_final_tag_off_the_ref_is_refused(self):
        t = self.top()
        t.git("tag", "-f", "-a", "-m", "moved", "alpha-final", t.off_ref())
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "final-tag-not-ancestor"), {"alpha-final"})

    def test_an_installed_commit_off_the_ref_is_refused(self):
        t = self.top()
        t.set_entry("alpha@" + MARKET, gitCommitSha=t.off_ref())
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "not-ancestor"), {"alpha@" + MARKET})

    def test_an_installed_commit_absent_from_the_repository_is_refused(self):
        t = self.top()
        t.set_entry("beta@" + MARKET, gitCommitSha=FAKE)
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "not-ancestor"), {"beta@" + MARKET})

    def test_a_plugin_with_no_commit_is_named_not_refused(self):
        t = self.top()
        t.set_entry("beta@" + MARKET, gitCommitSha=None)
        v = run(t)
        self.assertEqual(v.code, 0, v.refusals)
        self.assertEqual([(n.reason, n.path) for n in v.named], [("no-commit", "beta@" + MARKET)])

    def test_another_marketplaces_plugin_is_not_judged(self):
        t = self.top()
        t.set_entry("alpha@another-market", gitCommitSha=FAKE)
        self.assertEqual(run(t).code, 0)

    def test_the_root_ledger_must_be_case_exact_and_format_2(self):
        shapes = {
            "no front matter": dict(ledger=LEDGER_1),
            "format 1": dict(ledger="---\nformat: 1\n---\n# Decisions\n"),
            "no decisions folder": dict(decisions_dir=False),
        }
        for label, kw in shapes.items():
            with self.subTest(shape=label):
                v = run(Top("ledger-%d" % len(label), **kw))
                self.assertEqual(v.code, 1, label)
                self.assertTrue(found(v, "root-ledger"), v.refusals)
        t = self.top()
        t.git("mv", "DECISIONS.md", "Decisions.md")
        t.git("commit", "-q", "-m", "a case variant of the ledger")
        v = run(t)
        self.assertEqual(found(v, "root-ledger"), {"DECISIONS.md"})

    def test_a_marketplace_source_must_name_a_case_exact_tree_entry(self):
        for label, src in (("case", "./plugins/Alpha/plugin"), ("absent", "./plugins/alpha/gone"),
                           ("outside", "../elsewhere"), ("a file", "./components.tsv"),
                           ("not a path", {"source": "github", "repo": "made-up/alpha"})):
            with self.subTest(source=label):
                t = Top("source-%s" % label.replace(" ", "-"),
                        sources={"alpha": src, "beta": "./plugins/beta/plugin"})
                v = run(t)
                self.assertEqual(v.code, 1, label)
                self.assertEqual(found(v, "prefix-lookup"), {"alpha"}, v.refusals)

    def test_a_missing_marketplace_file_is_refused(self):
        t = self.top()
        t.git("rm", "-q", ".claude-plugin/marketplace.json")
        t.git("commit", "-q", "-m", "no marketplace")
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "prefix-lookup"), {".claude-plugin/marketplace.json"})

    def test_git_objects_at_the_ref_not_the_disk(self):
        t = self.top()
        t.git("checkout", "-q", "-b", "no-ledger")
        t.git("rm", "-q", "-r", "DECISIONS.md", "decisions")
        t.git("commit", "-q", "-m", "the ledger removed on another branch")
        t.git("checkout", "-q", "main")
        (t.path / "DECISIONS.md").write_text(LEDGER_1, encoding="utf-8")
        (t.path / ".claude-plugin" / "marketplace.json").write_text("not json", encoding="utf-8")
        self.assertEqual(run(t).code, 0)
        v = run(t, ref="refs/heads/no-ledger")
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "root-ledger"), {"DECISIONS.md", "decisions"})

    def test_unreadable_input_exits_2(self):
        t = self.top()
        bad = WORK / "bad"
        bad.mkdir(exist_ok=True)
        cases = {"missing": None, "not json": "{", "version 1": json.dumps({"version": 1,
                                                                            "plugins": {}}),
                 "plugins a list": json.dumps({"version": 2, "plugins": []}),
                 "entry not an object": json.dumps({"version": 2,
                                                    "plugins": {"alpha@suite": ["x"]}})}
        for label, text in cases.items():
            with self.subTest(installed=label):
                f = bad / (label.replace(" ", "-") + ".json")
                if text is not None:
                    f.write_text(text, encoding="utf-8")
                v = run(t, installed=f)
                self.assertEqual(v.code, 2, label)
                self.assertTrue(v.error)
        self.assertEqual(run(t, ref="refs/heads/no-such").code, 2)
        self.assertEqual(ancestry.check(str(bad), str(t.installed), env=t.env).code, 2)
        t.git("rm", "-q", "components.tsv")
        t.git("commit", "-q", "-m", "no components")
        self.assertEqual(run(t).code, 2)

    def test_a_callers_git_variables_change_nothing(self):
        t = self.top()
        other = Top("other-repository", ledger=LEDGER_1)
        env = dict(t.env, GIT_DIR=str(other.path / ".git"), GIT_WORK_TREE=str(other.path),
                   GIT_OBJECT_DIRECTORY=str(other.path / ".git" / "objects"))
        self.assertEqual(run(t, env=env).code, 0)
        self.assertEqual(run(other, env=dict(other.env, GIT_DIR=str(t.path / ".git"))).code, 1)

    def test_nothing_is_written(self):
        t = self.top()
        t.set_entry("beta@" + MARKET, gitCommitSha=None)

        def snapshot():
            out = {str(t.installed): t.installed.read_bytes()}
            for p in sorted((t.path / ".git").rglob("*")):
                st = p.lstat()
                out[str(p)] = (st.st_size, st.st_mtime_ns)
            return out
        before = snapshot()
        run(t)
        self.assertEqual(snapshot(), before)

    def test_main_prints_one_line_a_finding(self):
        t = self.top()
        t.git("tag", "-d", "beta-final")
        t.set_entry("alpha@" + MARKET, gitCommitSha=None)
        buf = io.StringIO()
        old = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(t.env)
            with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                rc = ancestry.main(["ancestry", str(t.path), str(t.installed)])
                rc_ok = ancestry.main(["ancestry", str(t.path), str(t.installed), "--ref",
                                       "refs/heads/main", "--extra"])
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual((rc, rc_ok), (1, 2))
        out = buf.getvalue()
        self.assertIn("ancestry: refused: final-tag-missing: beta-final: ", out)
        self.assertIn("ancestry: named: no-commit: alpha@%s: " % MARKET, out)


class Replay(unittest.TestCase):
    """R6: five old repository shapes (hq ADR 146's four, and the consumer-onboarding key's
    fifth). Each records the installed versions and every edit-gates list's bytes, runs the
    check, and asserts both unchanged and the verdict. Each verdict is this row's own reading,
    for the Fable read: the ADR names the shapes, not their verdicts."""

    def gates(self, top):
        out = {}
        for d, dirs, files in os.walk(str(top.path)):
            dirs[:] = [x for x in dirs if x != ".git"]
            if os.path.basename(d) == ".claude" and "edit-gates" in files:
                p = Path(d) / "edit-gates"
                out[str(p.relative_to(top.path))] = p.read_bytes()
        return out

    def versions(self, top):
        return {k: [e.get("version") for e in v]
                for k, v in top.installed_data()["plugins"].items()}

    def replay(self, top, expect, also=()):
        before = (self.versions(top), self.gates(top), top.installed.read_bytes(),
                  {a: (top.path / a).read_bytes() for a in also})
        self.assertTrue(before[1])
        v = run(top)
        after = (self.versions(top), self.gates(top), top.installed.read_bytes(),
                 {a: (top.path / a).read_bytes() for a in also})
        self.assertEqual(after, before)
        self.assertEqual(v.code, expect, (v.refusals, v.error))
        return v

    def test_shape_a_lagging_import(self):
        # the row's reading: 1. The installed plugin runs a commit its old repository made
        # after the import, so the import lags it.
        old = Git(WORK / "made-up-alpha-old")
        files = component_files("alpha", "plugins/alpha")
        old.commit(files, "alpha's history")
        top = Top("replay-lagging", versions={"alpha": "1.1.0"})
        top.git("fetch", "-q", str(old.path), "main:refs/imports/alpha")
        top.git("merge", "-q", "--allow-unrelated-histories", "-s", "ours", "-m",
                "import alpha's old history", "refs/imports/alpha")
        top.git("tag", "-f", "-a", "-m", "final", "alpha-final", "refs/imports/alpha")
        later = old.commit({"plugins/alpha/later.py": "x = 2\n"}, "after the import")
        top.git("fetch", "-q", str(old.path), "main:refs/remotes/old-alpha/main")
        top.set_entry("alpha@" + MARKET, gitCommitSha=later)
        v = self.replay(top, 1)
        self.assertEqual(found(v, "not-ancestor"), {"alpha@" + MARKET})
        self.assertEqual(found(v, "final-tag-not-ancestor"), set())

    def test_shape_a_format_1_root_ledger(self):
        # the row's reading: 1. ADR 142's root ledger does not resolve.
        v = self.replay(Top("replay-format-1", ledger=LEDGER_1, decisions_dir=False), 1)
        self.assertTrue(found(v, "root-ledger"))

    def test_shape_a_flow_form_configuration_file(self):
        # the row's reading: 0. The configuration file is the cutover command's to check; this
        # check reads none.
        conf = "{role: tool, edit_gates: [CLAUDE.md, DECISIONS.md], records: {state: own}}\n"
        top = Top("replay-flow-form", extra={".agentik/repo.yaml": conf})
        self.replay(top, 0, also=(".agentik/repo.yaml",))

    def test_shape_a_linked_instruction_file(self):
        # the row's reading: 0. A CLAUDE.md that is a link is the cutover command's to check.
        links = {"CLAUDE.md": "AGENTS.md", "plugins/alpha/CLAUDE.md": "../../AGENTS.md",
                 "plugins/beta/CLAUDE.md": "../../AGENTS.md"}
        top = Top("replay-linked", extra={"AGENTS.md": "# shared rules\n"}, links=links)
        self.assertTrue((top.path / "CLAUDE.md").is_symlink())
        self.replay(top, 0, also=("AGENTS.md",))

    def test_shape_a_child_answers_file_with_cross_checkout_routing_rows(self):
        # the row's reading: 0. The consumer-onboarding key's fifth shape; hq ADR 148 retires
        # these rows later in Step 2, and this check reads no answers.yaml.
        answers = ("routes:\n"
                   "  - {question: release-notes, checkout: ../made-up-sibling, answer: hq}\n"
                   "  - {question: ledger, checkout: ../made-up-parent, answer: parent}\n")
        top = Top("replay-answers", extra={"answers.yaml": answers})
        self.replay(top, 0, also=("answers.yaml",))


def snapshot(*folders):
    """Every path below the folders, each with its kind, size and bytes (a link's target)."""
    out = {}
    for folder in folders:
        folder = Path(str(folder))
        for p in [folder] + sorted(folder.rglob("*")):
            if p.is_symlink():
                out[str(p)] = ("link", os.readlink(str(p)))
            elif p.is_dir():
                out[str(p)] = ("folder",)
            elif p.exists():
                out[str(p)] = ("file", p.stat().st_size, p.read_bytes())
            else:
                out[str(p)] = ("absent",)
    return out


def answer(case, argv, env, wall=10):
    """(exit, stdout, stderr) of a command, or the test's failure where it gives none in `wall`
    seconds; its whole process group is stopped then, so no child holds the file up."""
    p = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, universal_newlines=True, start_new_session=True)
    try:
        out, err = p.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        case.fail("no answer in %d s: %s" % (wall, " ".join(argv)))
    return p.returncode, out, err


class Guarded(unittest.TestCase):
    def top(self, **kw):
        kw.setdefault("lock", True)
        return Top("g-" + self.id().rsplit(".", 1)[-1][5:60], **kw)

    def guard(self, top, installed=None, **kw):
        kw.setdefault("env", top.env)
        return ancestry.guard(str(top.path), str(installed or top.installed), **kw)

    def printed(self, top, ref="HEAD"):
        """What the module prints for the same repository: (its code, its finding lines)."""
        buf, old = io.StringIO(), dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(top.env)
            with redirect_stdout(buf):
                rc = ancestry.main(["ancestry", str(top.path), str(top.installed), "--ref", ref])
        finally:
            os.environ.clear()
            os.environ.update(old)
        return rc, tuple(x for x in buf.getvalue().splitlines()
                         if not x.startswith("ancestry: accepted "))


class Guard(Guarded):
    """Row s2-cutover-ancestry-refusal R1: the one guard the three commands call."""

    def test_guard_is_silent_without_import_lock(self):
        t = self.top(lock=None)
        t.git("tag", "-d", "beta-final")
        self.assertEqual(run(t, ref="HEAD").code, 1)      # `check` would refuse it
        self.assertEqual(tuple(self.guard(t)), (False, 0, ()))
        self.assertEqual(tuple(self.guard(t, installed=WORK / "no-such.json")), (False, 0, ()))
        t.commit({"Import.lock": "x\n"}, "a case variant")
        t.write({"notes/import.lock": "x\n"})
        self.assertEqual(tuple(self.guard(t)), (False, 0, ()))
        plain = WORK / "plain-folder"
        plain.mkdir(exist_ok=True)
        unborn = Git(WORK / "unborn")
        below = t.path / "plugins"                        # a folder inside a repository
        for folder in (plain, unborn.path, below):
            with self.subTest(folder=folder.name):
                self.assertEqual(tuple(ancestry.guard(str(folder), str(t.installed),
                                                      env=t.env)), (False, 0, ()))

    def test_guard_refuses_no_repository_where_one_is_needed(self):
        t = self.top()                                    # R29
        d = WORK / "needed"
        (d / "plain").mkdir(parents=True)
        (d / "file").write_text("x")
        for top in (d / "plain", d / "file", d / "gone", t.path / "plugins", ""):
            with self.subTest(top=str(top)):
                g = ancestry.guard(str(top), str(t.installed), env=t.env, needed=True)
                self.assertEqual((g.code, len(g.lines)), (1, 1))
                self.assertTrue(g.lines[0].startswith("ancestry: refused: no-repository: %s" % top), g.lines)
                p = subprocess.run([sys.executable, "-I", "-B", ancestry.__file__, "--guard", str(top),
                                    str(t.installed)], env=t.env, capture_output=True, text=True)
                self.assertEqual((p.returncode, p.stderr.splitlines()), (1, list(g.lines)))
        self.assertEqual(tuple(self.guard(t, needed=True)), (True, 0, ()))
        self.assertEqual(tuple(self.guard(self.top(lock=None), needed=True)), (False, 0, ()))

    def test_guard_gives_checks_code_and_lines(self):
        t = self.top()
        self.assertEqual(tuple(self.guard(t)), (True, 0, ()))
        t.set_entry("beta@" + MARKET, gitCommitSha=None)
        g = self.guard(t)
        self.assertEqual((g.applies, g.code, g.lines), (True,) + self.printed(t))
        self.assertIn("no-commit: beta@" + MARKET, g.lines[0])
        t.set_entry("alpha@" + MARKET, gitCommitSha=t.off_ref())
        t.git("tag", "-d", "beta-final")
        g = self.guard(t)
        self.assertEqual((g.applies, g.code, g.lines), (True,) + self.printed(t))
        self.assertEqual((g.code, len(g.lines)), (1, 3), g.lines)

    def test_guard_judges_the_ref_it_is_given(self):
        t = self.top()
        t.git("checkout", "-q", "-b", "old-ledger")
        t.commit({"DECISIONS.md": LEDGER_1}, "a format-1 ledger on a branch")
        self.assertEqual(self.guard(t).code, 1)           # HEAD unless given
        self.assertEqual(self.guard(t, ref=t.main).code, 0)
        self.assertEqual(self.guard(t, ref="refs/heads/main").code, 0)

    def test_guard_never_raises_and_fails_closed(self):
        t = self.top()
        bad = WORK / "guard-bad.json"
        bad.write_text("{", encoding="utf-8")
        broken = WORK / "broken-git"
        (broken / ".git").mkdir(parents=True, exist_ok=True)
        garbage = Git(WORK / "garbage-ref")
        (garbage.path / ".git" / "refs" / "heads" / "main").write_text("garbage\n")
        link = Top("g-lock-link")
        link.commit({}, "a linked lock", links={"import.lock": "components.tsv"})
        row = Top("g-lock-row", extra={"import.lock": "alpha\tplugins/alpha\tnone\tx\n"})
        gone = Top("g-lock-gone", lock=True)
        oid = gone.git("rev-parse", "HEAD:import.lock")
        (gone.path / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        none = str(WORK / "no-such-bin")
        cases = {
            "installed not JSON": lambda: self.guard(t, installed=bad),
            "no commit at the ref": lambda: self.guard(t, ref="refs/heads/no-such"),
            "no git on PATH": lambda: self.guard(t, env=dict(t.env, PATH=none)),
            "a broken .git": lambda: ancestry.guard(str(broken), str(t.installed), env=t.env),
            "a broken ref": lambda: ancestry.guard(str(garbage.path), str(t.installed), env=t.env),
            "import.lock a link": lambda: self.guard(link),
            "import.lock with no commit": lambda: self.guard(row),
            "import.lock's object gone": lambda: self.guard(gone),
            "no top named": lambda: ancestry.guard("", str(t.installed), env=t.env),
            "a top that is no path": lambda: ancestry.guard(None, str(t.installed), env=t.env),
            "an installed file that is no path": lambda: ancestry.guard(str(t.path), None,
                                                                        env=t.env),
        }
        for label, call in cases.items():
            with self.subTest(case=label):
                g = call()
                self.assertEqual((g.applies, g.code), (True, 2), g.lines)
                self.assertEqual(len(g.lines), 1, g.lines)
                self.assertTrue(g.lines[0].startswith("ancestry: error: "), g.lines)

    def test_guard_runs_local_git_reads_alone(self):
        t = self.top()
        t.git("tag", "-d", "beta-final")
        rec = WORK / "recorder"
        rec.mkdir(exist_ok=True)
        log = rec / "log"
        (rec / "git").write_text('#!/bin/sh\nprintf "%%s\\n" "$@" "--end" >> "%s"\n'
                                 'exec /usr/bin/git "$@"\n' % log)
        (rec / "git").chmod(0o755)
        g = self.guard(t, env=dict(t.env, PATH="%s:%s" % (rec, t.env["PATH"])))
        self.assertEqual(g.code, 1, g.lines)
        verbs = set()
        for call in log.read_text().split("--end\n")[:-1]:
            argv = call.splitlines()
            verbs.add(argv[argv.index("-C") + 2])
        self.assertTrue(verbs)
        self.assertLessEqual(verbs, {"rev-parse", "ls-tree", "cat-file", "merge-base",
                                     "hash-object", "symbolic-ref", "for-each-ref"})

    def test_guard_answers_where_the_installed_file_is_no_regular_file(self):
        # R12: the module runs in a process of its own, so a hang fails here and stops nothing
        t = self.top()
        d = WORK / "no-regular-file"
        d.mkdir()
        os.mkfifo(str(d / "fifo.json"))
        (d / "link.json").symlink_to(d / "fifo.json")
        (d / "device.json").symlink_to("/dev/null")
        for name in ("fifo.json", "link.json", "device.json"):
            for flags in (("--guard",), ()):
                with self.subTest(installed=name, flags=flags):
                    rc, out, err = answer(self, [
                        sys.executable, "-I", "-B", str(LIB / "agentik_core" / "ancestry.py"),
                        *flags, str(t.path), str(d / name)], t.env)
                    self.assertEqual(rc, 2, out + err)
                    self.assertIn("ancestry: error: ", out + err)
                    self.assertIn(str(d / name), out + err)

    def test_guard_looks_again_at_the_file_it_opened(self):
        # R24: the path named a regular file at the look and a FIFO or a device at the open; in a
        # process of its own, since an open that blocks never answers
        t = self.top()
        d = WORK / "swapped"
        d.mkdir()
        os.mkfifo(str(d / "fifo.json"))
        (d / "device.json").symlink_to("/dev/null")
        child = ("import os, sys\nsys.path.insert(0, sys.argv[1])\n"
                 "from agentik_core import ancestry\nreal, met = os.stat, []\n"
                 "def stat(p, *a, **k):\n"
                 "    if p != sys.argv[4]:\n        return real(p, *a, **k)\n"
                 "    met.append(p)\n    return real(sys.argv[3])\n"
                 "ancestry.os.stat = stat\n"
                 "g = ancestry.guard(sys.argv[2], sys.argv[4])\n"
                 "print(len(met), g.code, *g.lines)\n")
        for name in ("fifo.json", "device.json"):
            with self.subTest(opened=name):
                rc, out, err = answer(self, [sys.executable, "-I", "-B", "-c", child, str(LIB),
                                             str(t.path), str(t.installed), str(d / name)], t.env)
                self.assertEqual((rc, out.split()[:2]), (0, ["1", "2"]), out + err)
                self.assertIn("not a regular file", out)

    def test_guard_knows_a_folder_by_another_spelling(self):
        # R13, the folder stored in capitals and typed small, and the other way round
        for stored, typed in (("Fold-Case", "fold-case"), ("fold-small", "FOLD-SMALL")):
            with self.subTest(stored=stored, typed=typed):
                plain = Top(stored)
                other = plain.path.parent / typed
                if not other.exists():
                    self.skipTest("this volume does not fold case")
                plain.git("tag", "-d", "beta-final")
                self.assertEqual(tuple(ancestry.guard(str(other), str(plain.installed),
                                                      env=plain.env)), (False, 0, ()))
                t = Top(stored, lock=True)
                self.assertEqual(tuple(ancestry.guard(str(other), str(t.installed), env=t.env)),
                                 (True, 0, ()))
                t.set_entry("alpha@" + MARKET, gitCommitSha=t.off_ref())
                g = ancestry.guard(str(other), str(t.installed), env=t.env)
                self.assertEqual((g.applies, g.code, len(g.lines)), (True, 1, 1), g.lines)
                self.assertIn("not-ancestor: alpha@" + MARKET, g.lines[0])
                self.assertEqual(ancestry.check(str(other), str(t.installed), env=t.env).code, 1)

    def partial(self, t, kind):
        """A partial clone of `t` with no file checked out, whose remote writes each request into
        the file that is returned with it."""
        t.git("config", "uploadpack.allowFilter", "true")
        t.git("config", "uploadpack.allowAnySHA1InWant", "true")
        dst = WORK / ("%s-%s" % (t.path.name, kind.replace(":", "-")))
        subprocess.run(["git", "-C", str(WORK), "clone", "-q", "--no-checkout", "--filter=" + kind,
                        t.path.as_uri(), str(dst)], env=t.env, check=True)
        asked = WORK / (dst.name + ".asked")
        serve = WORK / (dst.name + ".serve")
        serve.write_text("#!/bin/sh\necho asked >> '%s'\nexec git-upload-pack \"$@\"\n" % asked)
        serve.chmod(0o755)
        subprocess.run(["git", "-C", str(dst), "config", "remote.origin.uploadpack", str(serve)],
                       env=t.env, check=True)
        return dst, asked

    def test_guard_asks_no_remote_in_a_partial_clone(self):
        # R16: what a partial clone lacks is unreadable, never fetched
        t = self.top()
        for kind in ("tree:0", "blob:none"):
            with self.subTest(filter=kind):
                dst, asked = self.partial(t, kind)
                before = snapshot(dst)
                g = ancestry.guard(str(dst), str(t.installed), env=t.env)
                self.assertEqual((g.applies, g.code, len(g.lines)), (True, 2, 1), g.lines)
                self.assertFalse(asked.exists(), "the guard asked the remote")
                v = ancestry.check(str(dst), str(t.installed), env=dict(t.env, GIT_NO_LAZY_FETCH="0"))
                self.assertEqual(v.code, 2, v)
                self.assertFalse(asked.exists(), "the check asked the remote")
                self.assertEqual(snapshot(dst), before)
        # the control: the same clone's remote does answer, and records it, and with the files
        # of HEAD fetched the guard reads what it needs
        subprocess.run(["git", "-C", str(dst), "checkout", "-q", "main"], env=t.env, check=True)
        self.assertTrue(asked.exists())
        asked.unlink()
        self.assertEqual(tuple(ancestry.guard(str(dst), str(t.installed), env=t.env)),
                         (True, 0, ()))
        self.assertFalse(asked.exists())

    def test_guard_prints_one_line_a_finding_with_no_control_character(self):
        # R18, notes 3 and 7: a newline in a name makes no second line
        t = self.top()
        key = "a\nnext: rm\x1b[1E\x1b[2K\x07\x7f\x9b1E b@" + MARKET
        t.set_entry(key, gitCommitSha=FAKE)
        g = self.guard(t)
        self.assertEqual((g.code, len(g.lines)), (1, 1), g.lines)
        self.assertIn("not-ancestor: a next: rm", g.lines[0])
        self.assertEqual([c for c in g.lines[0] if ord(c) < 32 or 127 <= ord(c) < 160], [])
        t.set_entry(key, gitCommitSha="no\x1b[2Kid")      # the error line too
        g = self.guard(t)
        self.assertEqual((g.code, len(g.lines)), (2, 1), g.lines)
        self.assertEqual([c for c in g.lines[0] if ord(c) < 32 or 127 <= ord(c) < 160], [])

    def test_another_marketplaces_entry_stops_nothing_whatever_its_form(self):
        # R18, note 4
        t = self.top()
        plugins = t.installed_data()["plugins"]
        for label, value in (("a version", [{"version": "2", "gitCommitSha": "v1.2"}]),
                             ("a number", [{"version": "2", "gitCommitSha": 7}]),
                             ("no object", ["x"])):
            with self.subTest(entry=label):
                t.write_installed(dict(plugins, **{"x@another-market": value}))
                self.assertEqual(tuple(self.guard(t)), (True, 0, ()))
                self.assertEqual(run(t).code, 0)
                t.write_installed(dict(plugins, **{"x@" + MARKET: value}))
                self.assertEqual((self.guard(t).code, run(t).code), (2, 2))


class FinalTagsHeldToTheirImport(Guarded):
    """R2: where `import.lock` stands, a final tag is its own component's import or behind it."""

    def test_a_tag_at_another_components_commit_is_refused(self):
        t = self.top()
        # beta's import is an ancestor of the ref, and no ancestor of alpha's import
        t.git("tag", "-f", "-a", "-m", "moved", "alpha-final", t.tags["beta"])
        v = run(t)
        self.assertEqual(v.code, 1)
        self.assertEqual(found(v, "final-tag-not-in-import"), {"alpha-final"}, v.refusals)
        self.assertEqual(len(v.refusals), 1)
        self.assertEqual(self.guard(t).code, 1)

    def test_a_tag_off_the_ref_is_refused(self):
        t = self.top()
        t.git("tag", "-f", "-a", "-m", "moved", "beta-final", t.off_ref())
        self.assertEqual(found(run(t), "final-tag-not-in-import"), {"beta-final"})

    def test_a_component_with_no_lock_row_is_refused(self):
        v = run(self.top(lock={"beta": None}))
        self.assertEqual(v.code, 1)
        self.assertEqual([(r.reason, r.path) for r in v.refusals], [("import-lock", "beta")])

    def test_a_lock_row_off_the_ref_is_refused(self):
        for label, oid in (("absent", FAKE), ("a branch", None)):
            with self.subTest(commit=label):
                t = Top("lock-off-" + label.replace(" ", "-"), lock=True)
                t.commit({"import.lock": t.lock_text(COMPONENTS, {"beta": oid or t.off_ref()})})
                v = run(t)
                self.assertEqual(found(v, "import-lock"), {"beta"}, v.refusals)

    def test_a_component_twice_in_the_lock_is_2(self):
        t = self.top()
        t.commit({"import.lock": t.lock_text(COMPONENTS, {}) + "alpha\tplugins/alpha\t%s\tx\n"
                  % t.tags["alpha"]}, "alpha twice")
        self.assertEqual((run(t).code, self.guard(t).code), (2, 2))

    def test_a_name_with_no_row_in_components_is_refused(self):
        # R15: a table with a row missing never hides a final tag, which is held to the ref (R23)
        head = "# name\tprefix\tsource\n"
        beta = "beta\tplugins/beta\tmade-up-beta\n"
        for label, table, names in (("one row short", head + beta, ["alpha", "alpha-final"]),
                                    ("no row", head, ["alpha", "beta", "alpha-final"])):
            with self.subTest(table=label):
                t = Top("table-" + label.replace(" ", "-"), lock=True)
                t.git("tag", "-f", "-a", "-m", "lagging", "alpha-final", t.off_ref())
                t.commit({"components.tsv": table}, label)
                for code, lines in ((self.guard(t).code, self.guard(t).lines), self.printed(t)):
                    self.assertEqual((code, len(lines)), (1, len(names)), lines)
                    for name, text in zip(names, lines):
                        self.assertIn(": %s: " % name, text)
                        self.assertIn("components.tsv", text)

    def test_the_lock_and_the_marketplace_are_each_held_to_components(self):
        sources = {n: "./%s/plugin" % p for n, p in COMPONENTS}
        market = Top("held-market", lock=True, sources=dict(sources, gamma="./plugins/beta/plugin"))
        locked = Top("held-lock", lock=True)
        locked.commit({"import.lock": locked.lock_text(COMPONENTS, {}) + "gamma\tplugins/gamma"
                       "\t%s\tx\n" % locked.tags["beta"]}, "gamma in the lock alone")
        for t in (market, locked):
            with self.subTest(top=t.path.name):
                v = run(t)
                self.assertEqual((v.code, [r.path for r in v.refusals]), (1, ["gamma"]), v.error)
        self.assertEqual(run(Top("held-none", sources=dict(
            sources, gamma="./plugins/beta/plugin"))).code, 0)      # no import.lock, as today

    def test_a_name_in_another_letter_case_is_no_row(self):
        t = self.top()                                    # R24
        t.commit({"components.tsv": "alpha\tplugins/alpha\nBeta\tplugins/beta\n"}, "Beta")
        self.assertEqual(found(run(t), "components"), {"beta"})

    def stray(self, t, oid, tag="gamma-final"):
        t.git("tag", "-f", tag, oid)
        return [(r.reason, r.path) for r in run(t).refusals]

    def test_a_final_tag_of_no_component_is_held_to_the_ref(self):
        # R23: `gamma` is in none of the three tables, and hq ADR 146 says every final tag
        t = self.top()
        self.assertEqual(self.stray(t, t.tags["alpha"]), [])              # behind
        self.assertEqual(self.stray(t, t.main), [])                       # at the ref
        tree = t.git("rev-parse", "main^{tree}")
        refused = [("final-tag-not-ancestor", "gamma-final")]
        for label, parent in (("beside", t.tags["alpha"]), ("ahead", t.main)):
            with self.subTest(tag=label):
                oid = t.git("commit-tree", tree, "-p", parent, "-m", label)
                self.assertEqual(self.stray(t, oid), refused)
                g = self.guard(t)
                self.assertEqual((g.applies, g.code, len(g.lines)), (True, 1, 1), g.lines)
                self.assertIn(": gamma-final: ", g.lines[0])
        self.assertEqual(self.stray(t, tree), refused)                    # it names no commit

    def test_which_tags_are_final_tags(self):
        t = self.top()
        oid = t.git("commit-tree", t.git("rev-parse", "main^{tree}"), "-m", "beside")
        for tag in ("gamma-finally", "final", "gamma-final/rc"):
            self.assertEqual(self.stray(t, oid, tag), [], tag)
        self.assertEqual(self.stray(t, oid, "made/up-final"),
                         [("final-tag-not-ancestor", "made/up-final")])
        t.git("tag", "-d", "made/up-final")
        t.git("branch", "delta-final", oid)               # a branch is no tag
        self.assertEqual(run(t).code, 0)
        plain = Top("stray-with-no-lock")                 # no import.lock: `check` is as it was
        self.assertEqual(self.stray(plain, plain.off_ref()), [])

    def test_a_tag_behind_its_import_is_accepted(self):
        t = self.top()
        later = t.commit({"plugins/alpha/later.py": "x = 2\n"}, "a later pull of alpha")
        t.commit({"import.lock": t.lock_text(COMPONENTS, {"alpha": later})}, "its lock row")
        v = run(t)
        self.assertEqual((v.code, v.refusals), (0, ()))

    def test_an_installed_commit_after_its_import_is_judged_against_the_ref(self):
        t = self.top()
        t.set_entry("alpha@" + MARKET, gitCommitSha=t.main)
        self.assertEqual(run(t).code, 0)


class RecordsNoCommit(Guarded):
    """R3: what records no commit is named, and refuses nothing."""

    def folder(self, *files):
        d = Path(tempfile.mkdtemp(prefix="r3-", dir=str(WORK)))
        for n in files:
            (d / n).write_text("#!/bin/sh\n", encoding="utf-8")
        return d

    def test_a_launcher_with_no_plugin_entry_is_named(self):
        t = self.top()
        data = t.installed_data()
        del data["plugins"]["beta@" + MARKET]
        t.write_installed(data["plugins"])
        d = self.folder("agentik-beta", "agentik-alpha", "agentik-other")
        g = self.guard(t, bindir=str(d))
        self.assertEqual((g.code, len(g.lines)), (0, 1), g.lines)
        self.assertTrue(g.lines[0].startswith("ancestry: named: "), g.lines)
        self.assertIn("beta@" + MARKET, g.lines[0])
        self.assertIn(str(d / "agentik-beta"), g.lines[0])
        self.assertEqual(self.guard(t).lines, ())         # no folder given, none read
        empty = self.folder()
        (empty / "agentik-beta").mkdir()                  # a folder is no launcher
        self.assertEqual(self.guard(t, bindir=str(empty)).lines, ())

    def test_an_absent_installed_file_is_no_plugin_and_tags_are_judged(self):
        t = self.top()
        t.installed.unlink()
        g = self.guard(t)
        self.assertEqual((g.applies, g.code, len(g.lines)), (True, 0, 1), g.lines)
        self.assertIn(str(t.installed), g.lines[0])
        self.assertEqual(run(t).code, 2)                  # `check` still answers 2
        t.git("tag", "-d", "alpha-final")
        g = self.guard(t)
        self.assertEqual((g.code, len(g.lines)), (1, 2), g.lines)
        self.assertIn("final-tag-missing: alpha-final", g.lines[0])
        t.commit({"DECISIONS.md": LEDGER_1}, "a format-1 ledger")
        self.assertIn("root-ledger", "".join(self.guard(t).lines))

    def test_a_dangling_installed_file_is_2(self):
        t = self.top()
        d = self.folder()
        (d / "dangling.json").symlink_to(d / "no-such")
        (d / "folder.json").mkdir()
        (d / "bad.json").write_text("{", encoding="utf-8")
        (d / "parent").symlink_to(d / "no-such-folder")
        for name in ("dangling.json", "folder.json", "bad.json", "parent/installed.json",
                     "bad.json/installed.json"):
            with self.subTest(installed=name):
                self.assertEqual(self.guard(t, installed=d / name).code, 2)


PUBLISHED = ROOT.parents[1] / ".claude-plugin" / "marketplace.json"


class MakeLocalMarketplace(unittest.TestCase):
    """R4 and R7: the cutover command, every path it reads or writes a temporary one."""

    def top(self, name, **kw):
        """An import with a component for each plugin the published marketplace names."""
        plugins = json.loads(PUBLISHED.read_text(encoding="utf-8"))["plugins"]
        parts = [(p["name"], p["source"][len("./"):-len("/plugin")]) for p in plugins]
        # marketplace-check holds each plugin.json's description to the published entry's
        manifests = {"%s/plugin/.claude-plugin/plugin.json" % prefix: json.dumps(
            {"name": p["name"], "description": p.get("description")}) + "\n"
            for p, (_name, prefix) in zip(plugins, parts)}
        t = Top("make-" + name, components=parts, lock=True, extra=manifests, **kw)
        t.home = t.installed.parents[2]
        t.market = WORK / ("make-%s-market" % name)
        return t

    def make(self, t, code=None, **env):
        call = dict(t.env, HOME=str(t.home), CLAUDE_CONFIG_DIR=str(t.home / ".claude"))
        call.update(env)
        argv = ["make", "-s", "-C", str(ROOT), "local-marketplace",
                "AGENTIK_CODE=" + str(code or t.path),
                "AGENTIK_MARKETPLACE_DIR=" + str(t.market), "PYTHON=" + sys.executable,
                "PREFIX=" + str(t.home / ".local"),
                "AGENTIK_MARKETPLACE_OVERLAY=" + str(WORK / "no-overlay.json")]
        return subprocess.CompletedProcess(argv, *answer(
            self, argv, {k: v for k, v in call.items() if v is not None}, wall=30))

    def lagging(self, name):
        t = self.top(name)
        t.set_entry("session@" + MARKET, gitCommitSha=t.off_ref_of("plugins/session"))
        return t

    def test_make_local_marketplace_refused_leaves_the_file(self):
        shapes = ((self.lagging("lagging"), "not-ancestor: session@" + MARKET),
                  (self.top("ledger", ledger=LEDGER_1, decisions_dir=False),
                   "root-ledger: DECISIONS.md"))
        for t, said in shapes:
            for stands in (False, True):
                with self.subTest(finding=said, stands=stands):
                    if stands:
                        (t.market / ".claude-plugin").mkdir(parents=True)
                        (t.market / ".claude-plugin" / "marketplace.json").write_text("old\n")
                    before = snapshot(t.home, t.market, t.path)
                    p = self.make(t)
                    self.assertNotEqual(p.returncode, 0, p.stdout)
                    self.assertIn("ancestry: refused: " + said, p.stderr)
                    self.assertEqual(p.stdout, "")
                    self.assertEqual(snapshot(t.home, t.market, t.path), before)
                    self.assertEqual(t.market.exists(), stands)

    def test_make_local_marketplace_with_no_repository_writes_nothing(self):
        t = self.top("none")                              # R29
        plain = WORK / "make-none-plain"
        plain.mkdir()
        for code in (plain, WORK / "make-none-gone", t.path / "plugins"):
            with self.subTest(code=code.name):
                before = snapshot(t.home, t.market, t.path, plain)
                p = self.make(t, code=code)
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn("ancestry: refused: no-repository: %s" % code, p.stderr)
                self.assertEqual((p.stdout, snapshot(t.home, t.market, t.path, plain)), ("", before))

    def test_make_local_marketplace_with_no_import_lock_at_head_writes_nothing(self):
        """Row s2-cutover-replay, R45: a repository is not enough, it must hold the import."""
        gone, only, case = self.top("lock-gone"), self.top("lock-on-disk"), self.top("lock-case")
        for t in (gone, only, case):
            text = (t.path / "import.lock").read_text(encoding="utf-8")
            t.commit({}, "no import.lock", remove=("import.lock",))
        only.write({"import.lock": text})                 # on the disk and in the index alone
        only.git("add", "-f", "--", "import.lock")
        case.commit({"Import.lock": text}, "a case variant")
        empty = self.top("lock-empty")
        Git(empty.path)                                   # `git init` in a plain folder, no commit
        for t in (gone, only, case, empty):
            for stands in (False, True):
                with self.subTest(top=t.path.name, stands=stands):
                    if stands:
                        (t.market / ".claude-plugin").mkdir(parents=True)
                        (t.market / ".claude-plugin" / "marketplace.json").write_text("old\n")
                    before = snapshot(t.home, t.market, t.path)
                    p = self.make(t)
                    self.assertNotEqual(p.returncode, 0, p.stdout)
                    self.assertIn("ancestry: refused: no-import-lock: %s: " % t.path, p.stderr)
                    self.assertEqual((p.stdout, snapshot(t.home, t.market, t.path)), ("", before))
                    self.assertEqual(t.market.exists(), stands)

    def test_make_local_marketplace_answers_on_a_fifo(self):
        t = self.top("fifo")                              # R12
        t.installed.unlink()
        os.mkfifo(str(t.installed))
        p = self.make(t)
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("ancestry: error: ", p.stderr)
        self.assertFalse(t.market.exists())

    def test_make_local_marketplace_knows_a_folder_by_another_spelling(self):
        t = self.top("Spelled")                           # R13
        other = t.path.parent / t.path.name.lower()
        if not other.exists():
            self.skipTest("this volume does not fold case")
        p = self.make(t, code=other)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("ancestry: ", p.stderr)
        shutil.rmtree(str(t.market))
        t.set_entry("session@" + MARKET, gitCommitSha=t.off_ref_of("plugins/session"))
        p = self.make(t, code=other)
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("ancestry: refused: not-ancestor: session@" + MARKET, p.stderr)
        self.assertFalse(t.market.exists())

    def test_make_local_marketplace_reads_the_default_home(self):
        p = self.make(self.lagging("default-home"), CLAUDE_CONFIG_DIR=None)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not-ancestor: session@" + MARKET, p.stderr)

    def test_make_local_marketplace_accepted_writes_it(self):
        t = self.top("accepted")
        plugins = t.installed_data()["plugins"]
        del plugins["harness@" + MARKET]
        t.write_installed(plugins)
        launcher = t.home / ".local" / "bin" / "agentik-harness"
        launcher.parent.mkdir(parents=True)
        launcher.write_text("#!/bin/sh\n")
        p = self.make(t)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("harness@" + MARKET, p.stderr)      # named, and refuses nothing
        written = json.loads((t.market / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual({e["source"]["url"] for e in written["plugins"]}, {t.path.as_uri()})


if __name__ == "__main__":
    unittest.main()
