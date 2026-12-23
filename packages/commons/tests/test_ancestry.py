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
                 links=None, versions=None):
        super().__init__(WORK / name)
        self.tags = {}
        for comp, prefix in COMPONENTS:
            self.tags[comp] = self.commit(component_files(comp, prefix, bool(links)),
                                          "import %s" % comp)
            self.git("tag", "-a", "-m", "the last commit of %s" % comp, comp + "-final")
        root = {"components.tsv": "# name\tprefix\tsource\n" + "".join(
                    "%s\t%s\tmade-up-%s\n" % (c, p, c) for c, p in COMPONENTS),
                ".claude-plugin/marketplace.json": marketplace(sources),
                "DECISIONS.md": ledger,
                ".claude/edit-gates": "CLAUDE.md\nDECISIONS.md\ndecisions/log.jsonl\n"}
        if decisions_dir:
            root["decisions/log.jsonl"] = "{}\n"
        if not links:
            root["CLAUDE.md"] = "# root rules\n"
        root.update(extra or {})
        self.main = self.commit(root, "the root's files", links=links)
        self.installed = WORK / (name + "-home") / ".claude" / "plugins" / "installed_plugins.json"
        versions = versions or {}
        self.write_installed({
            "%s@%s" % (c, MARKET): [{"scope": "user", "version": versions.get(c, "1.0.0"),
                                     "installPath": "/made-up/cache/%s" % c,
                                     "gitCommitSha": self.tags[c]}]
            for c, _p in COMPONENTS})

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
        self.git("checkout", "-q", "-b", "elsewhere")
        sha = self.commit({"plugins/alpha/later.py": "x = 2\n"}, "a commit main lacks")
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


if __name__ == "__main__":
    unittest.main()
