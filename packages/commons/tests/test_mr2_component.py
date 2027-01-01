"""Row mr2-commons: each shared script run on a component, one folder below the git top, answers
as it does run at a repo's top (design/57 section 2, rulings R2 and R3). Every repo is built in a
temp dir with git config isolated; nothing reads the network or the live home."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
PUBLISHED = ROOT.parents[1] / ".claude-plugin" / "marketplace.json"  # the root's (row mr3-build R25)
MANIFEST = "plugin/.claude-plugin/plugin.json"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
           GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t" + "@x.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t" + "@x.invalid")


def run(argv, cwd, env=None):
    p = subprocess.run([str(a) for a in argv], capture_output=True, text=True, cwd=str(cwd),
                       env=dict(ENV, **(env or {})))
    return p.returncode, p.stdout, p.stderr


class Repo:
    """A temp git repo; `sub` is the folder the tool serves ('' for the top)."""

    def __init__(self, case, sub):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.top = Path(os.path.realpath(tmp.name), "the repo")
        self.dir = self.top / sub if sub else self.top
        self.dir.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        # A commit then starts no `git maintenance run --auto --detach`, which repacked while a test cloned.
        self.git("config", "maintenance.auto", "false")
        self.git("config", "gc.auto", "0")

    def git(self, *args):
        p = subprocess.run(["git", "-C", str(self.top), *args], capture_output=True, text=True,
                           env=ENV, check=True)
        return p.stdout.strip()

    def write(self, rel, text, top=False):
        path = (self.top if top else self.dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def commit(self, message="c"):
        self.git("add", "--", ".")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


class VersionCheckInAComponent(unittest.TestCase):
    """Item 1: plugin-version-check's paths are from `--repo`, so the manifest is subtracted
    and each path is named as at a repo's top."""

    def answer(self, sub):
        repo = Repo(self, sub)
        repo.write(MANIFEST, json.dumps({"name": "x", "version": "1.0.0"}) + "\n")
        repo.write("plugin/skills/a.md", "a\n")
        repo.commit()
        repo.git("checkout", "-q", "-b", "topic")
        repo.write(MANIFEST, json.dumps({"name": "x", "version": "1.1.0"}) + "\n")
        repo.commit()
        repo.write("plugin/skills/b.md", "b\n")  # uncommitted, after the bump
        code, out, err = run([SCRIPTS / "plugin-version-check", "--json", "--repo", repo.dir],
                             repo.top)
        doc = json.loads(out)
        for key in ("since",):
            doc.pop(key)
        doc["base"].pop("merge_base")
        return code, doc, err

    def test_a_component_answers_as_the_top(self):
        top = self.answer("")
        self.assertEqual(top[1]["changed"], ["plugin/skills/b.md"])
        self.assertEqual(top[1]["base"]["changed"], ["plugin/skills/b.md"])
        self.assertEqual(self.answer("plugins/x"), top)


class HygieneRangeInAComponent(unittest.TestCase):
    """Item 2: `hygiene --commits`, run on a component, reads that folder's allowlist and
    declaration at the range's tip and names its paths from that folder."""

    def answer(self, sub):
        repo = Repo(self, sub)
        private = repo.top.parent / "private.tsv"
        private.write_text("person\tglimmerwi[c]k\n")
        repo.write(".hygiene-allow", "records: out\nnotes.md: person\n")
        repo.write("README.md", "a made-up tool\n")
        repo.commit()
        repo.git("checkout", "-q", "-b", "topic")
        repo.write("notes.md", "Glimmerwick wrote this\n")  # allowed by the folder's row
        repo.write("history/a.md", "a record\n")  # a record where the folder declares out
        repo.commit("two files")
        code, out, err = run([SCRIPTS / "hygiene", "--json", "--require-private", "--repo", repo.dir,
                              "--commits", "main..topic"], repo.top,
                             env={"AGENTIK_HYGIENE_PRIVATE": str(private)})
        doc = json.loads(out) if out else None
        if doc:
            doc["commits"]["hit"] = len(doc["commits"]["hit"])
        return code, doc, err

    def test_a_component_answers_as_the_top(self):
        top = self.answer("")
        self.assertEqual(top[0], 1, top)
        self.assertEqual(top[1]["files"], [{"path": "history/a.md", "group": "records", "lines": 1}])
        self.assertEqual(top[1]["groups"]["person"]["lines"], 1)
        self.assertEqual(self.answer("plugins/x"), top)


def records_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("agentik_records_mr2", SCRIPTS / "agentik_records.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecordsInAComponent(unittest.TestCase):
    """Item 3: the records declaration is read in the nearest folder from `start` up to the
    git top that holds `.hygiene-allow`; a component listed in the top's components.tsv
    resolves to the same holder folder as its own clone did, the clone's key naming the
    folder that holds each component's records folder."""

    def setUp(self):
        self.r = records_module()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.holder = self.base / "holder"
        (self.holder / "repos" / "agentik-x").mkdir(parents=True)
        (self.holder / "repos" / "agentik-y").mkdir(parents=True)
        self.git(self.holder, "init", "-q", "-b", "main")

    def git(self, folder, *args):
        subprocess.run(["git", "-C", str(folder), *args], check=True, env=ENV, capture_output=True)

    def repo(self, name, files, key):
        top = self.base / name
        top.mkdir()
        self.git(top, "init", "-q", "-b", "main")
        self.git(top, "config", "maintenance.auto", "false")
        self.git(top, "config", "gc.auto", "0")
        for rel, text in files.items():
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_text(text)
        self.git(top, "add", "--", ".")
        self.git(top, "commit", "-q", "-m", "a made-up repo")
        if key:
            self.git(top, "config", "--local", "agentik.records", str(key))
        return top

    def test_a_component_resolves_as_its_own_clone_did(self):
        clone = self.repo("agentik-x", {".hygiene-allow": "records: out\n", "README.md": "x\n"},
                          self.holder / "repos" / "agentik-x")
        before = self.r.resolve(str(clone))
        self.assertEqual(before["state"], "out", before)
        top = self.repo("agentik", {
            "components.tsv": "# name\tprefix\tsource\nx\tplugins/x\tagentik-x\ny\tplugins/y\tagentik-y\n",
            "plugins/x/.hygiene-allow": "records: out\n", "plugins/x/lib/a.py": "a = 1\n",
            "plugins/y/.hygiene-allow": "# no declaration\n"}, self.holder / "repos")
        for start in (top / "plugins" / "x", top / "plugins" / "x" / "lib"):
            now = self.r.resolve(str(start))
            self.assertEqual({k: now[k] for k in ("records", "holder", "prefix", "state", "why")},
                             {k: before[k] for k in ("records", "holder", "prefix", "state", "why")}, start)
        own = self.r.resolve(str(top / "plugins" / "y"))
        self.assertEqual((own["state"], own["records"], own["holder"], own["prefix"]),
                         ("own", str(top / "plugins" / "y"), str(top), "plugins/y"))
        at_top = self.r.resolve(str(top))  # the key serves the components alone
        self.assertEqual((at_top["state"], at_top["records"], at_top["prefix"]), ("own", str(top), "."))

    def test_a_component_without_the_key_is_unset_and_the_top_unchanged(self):
        top = self.repo("agentik", {
            "components.tsv": "x\tplugins/x\tagentik-x\n",
            "plugins/x/.hygiene-allow": "records: out\n"}, None)
        self.assertEqual(self.r.resolve(str(top / "plugins" / "x"))["state"], "unset")
        at_top = self.r.resolve(str(top))
        self.assertEqual((at_top["state"], at_top["records"], at_top["prefix"]), ("own", str(top), "."))


class SyncTakesAComponent(unittest.TestCase):
    """Item 4: scripts/sync takes a folder its work tree's components.tsv lists as its target,
    and writes it as it writes a tool repo; a folder in no work tree, a work tree's folder no
    row lists, and commons' own folder are still refused."""

    def setUp(self):
        self.repo = Repo(self, "plugins/x")
        self.repo.write("components.tsv", "# name\tprefix\tsource\nx\tplugins/x\tagentik-x\n", top=True)
        self.repo.write(MANIFEST, json.dumps({"name": "x", "version": "1.0.0"}) + "\n")
        (self.repo.dir / "plugin" / "lib").mkdir()
        self.repo.commit()
        self.clone = Repo(self, "")
        self.clone.write(MANIFEST, json.dumps({"name": "x", "version": "1.0.0"}) + "\n")
        (self.clone.dir / "plugin" / "lib").mkdir()

    def tree(self, top):
        return sorted(str(p.relative_to(top)) for p in top.rglob("*") if ".git" not in p.parts)

    def test_a_component_is_written_as_a_tool_repo(self):
        sync = SCRIPTS / "sync"
        self.assertEqual(run([sync, "--check", "plugins/x"], self.repo.top)[0], 1)
        self.assertEqual(run([sync, "plugins/x"], self.repo.top)[::2], (0, ""))
        self.assertEqual(run([sync, self.clone.dir], self.clone.top)[::2], (0, ""))
        self.assertEqual(self.tree(self.repo.dir), self.tree(self.clone.dir))
        self.assertEqual((self.repo.dir / "scripts" / "vendored.sha256").read_text(),
                         (self.clone.dir / "scripts" / "vendored.sha256").read_text())
        code, out, err = run([sync, "--check", "plugins/x"], self.repo.top)
        self.assertEqual((code, err), (0, ""), out)

    def test_refusals(self):
        sync = SCRIPTS / "sync"
        unlisted = self.repo.top / "plugins" / "y"
        unlisted.mkdir(parents=True)
        nowhere = self.repo.top.parent / "plain"
        nowhere.mkdir()
        for target in (unlisted, nowhere, ROOT):
            for args in ((target,), ("--check", target)):
                self.assertEqual(run([sync, *args], self.repo.top)[:2], (2, ""), args)
        self.assertEqual(os.listdir(unlisted), [])


class DoorProbeOnComponents(unittest.TestCase):
    """Item 5: with no --code and no AGENTIK_CODE, door-probe's sources are the components of
    its main checkout's components.tsv at main, its own left out, each named by its row."""

    def test_each_listed_component_is_probed_by_name(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("door_probe_cases", ROOT / "tests" / "test_door_probe.py")
        dp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dp)
        old = (ROOT / "bin" / "agentik").read_text().replace("VERSION=0.6.0", "VERSION=0.1.0")
        repo = Repo(self, "")
        repo.write("components.tsv", "# name\tprefix\tsource\ncommons\tpackages/commons\tagentik-commons\n"
                   "careful\tplugins/careful\tagentik-careful\nblind\tplugins/blind\tagentik-blind\n")
        for rel, text in (("packages/commons/scripts/door-probe", (SCRIPTS / "door-probe").read_text()),
                          ("packages/commons/bin/agentik", (ROOT / "bin" / "agentik").read_text()),
                          ("packages/commons/Makefile", dp.BLIND),
                          ("plugins/careful/Makefile", dp.CAREFUL), ("plugins/careful/scripts/agentik", old),
                          ("plugins/careful/scripts/put-door", dp.PUT_DOOR),
                          ("plugins/blind/Makefile", dp.BLIND), ("plugins/blind/scripts/agentik", old)):
            repo.write(rel, text).chmod(0o644 if rel.endswith("Makefile") else 0o755)
        repo.commit()
        tmp = repo.top.parent / "tmp"
        tmp.mkdir()
        env = {k: v for k, v in ENV.items() if k != "AGENTIK_CODE"}
        env.update(PATH="/usr/bin:/bin", HOME=str(repo.top.parent), TMPDIR=str(tmp), DOOR_PROBE_WALL="6")
        p = subprocess.run([str(repo.top / "packages/commons/scripts/door-probe"), "--rounds", "1"],
                           capture_output=True, text=True, env=env, cwd=str(repo.top), timeout=100)
        lines = p.stdout.splitlines()
        rows = {tuple(line.split()[:4]) for line in lines}
        self.assertIn(("careful", "make", "kept", "ok"), rows, lines)
        self.assertIn(("blind", "make", "kept", "FAIL"), rows, lines)
        self.assertFalse([line for line in lines if line.split()[:1] == ["commons"]], lines)
        self.assertEqual((p.returncode, lines[-1]), (1, "door-probe: stop: 1 failed"), lines)
        self.assertEqual(os.listdir(str(tmp)), [])


class LocalMarketplaceOnComponents(unittest.TestCase):
    """Item 5: `make local-marketplace` names the repo's top, and local-marketplace given a top
    with components.tsv points each tool at that top with path `<prefix>/plugin`, which
    marketplace-check --local holds as it holds a checkout per tool."""

    def test_the_make_line_names_the_repo_top(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, check=True).stdout.strip()
        # -n prints the recipe and runs nothing; every path it would write is under the temp dir
        p = subprocess.run(["make", "-n", "-s", "-C", str(ROOT), "local-marketplace",
                            "AGENTIK_MARKETPLACE_DIR=" + tmp.name, "AGENTIK_MARKETPLACE_OVERLAY=" + tmp.name],
                           capture_output=True, text=True, env={k: v for k, v in ENV.items() if k != "AGENTIK_CODE"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(' "%s" ' % os.path.realpath(top), p.stdout.splitlines()[0])

    def test_a_top_with_components_is_held_by_the_check(self):
        published = json.loads(PUBLISHED.read_text())
        repo = Repo(self, "")
        rows = ["# name\tprefix\tsource"]
        for entry in published["plugins"]:
            rows.append("%s\tplugins/%s\tagentik-%s" % (entry["name"], entry["name"], entry["name"]))
            repo.write("plugins/%s/%s" % (entry["name"], MANIFEST),
                       json.dumps({"name": entry["name"], "description": entry.get("description")}))
        repo.write("components.tsv", "\n".join(rows) + "\n")
        out = repo.top.parent / "market.json"
        code, _, err = run([SCRIPTS / "local-marketplace", PUBLISHED,
                            repo.top, repo.top.parent / "none.json", out], repo.top)
        self.assertEqual((code, err), (0, ""))
        doc = json.loads(out.read_text())
        self.assertEqual({p["name"]: (p["source"]["url"], p["source"]["path"]) for p in doc["plugins"]},
                         {p["name"]: (repo.top.as_uri(), "plugins/%s/plugin" % p["name"])
                          for p in published["plugins"]})
        code, said, err = run([SCRIPTS / "marketplace-check", "--local", out], repo.top)
        self.assertEqual((code, err), (0, ""), said)


def blind_to_case(folder):
    """True where the file system holding `folder` finds a name typed in another letter case:
    probed in the folder itself, never read from the platform's name."""
    probe = Path(folder, "Case.Probe")
    probe.mkdir()
    try:
        return os.path.isdir(str(Path(folder, "case.probe")))
    finally:
        probe.rmdir()


def other_case(path, top):
    """`path` with the letters of each name below `top` in the other case."""
    return Path(top, str(Path(path).relative_to(top)).swapcase())


class SyncKnowsCommonsByIdentity(unittest.TestCase):
    """Fix 1 (review 1 F1): sync knows commons' own folder by the folder's identity, never by its
    path's text. Commons typed in another letter case, reached through a link, or commons of
    another checkout of the repo is refused with exit 2 and nothing written, under --check too;
    a component the repo lists is still taken."""

    def setUp(self):
        self.mono = Repo(self, "packages/commons")
        shutil.copytree(str(ROOT), str(self.mono.dir), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", ".git"))
        self.mono.write("components.tsv", "# name\tprefix\tsource\ncommons\tpackages/commons\tagentik-commons\n"
                        "x\tplugins/x\tagentik-x\n", top=True)
        self.mono.write("plugins/x/" + MANIFEST, json.dumps({"name": "x", "version": "1.0.0"}) + "\n", top=True)
        (self.mono.top / "plugins" / "x" / "plugin" / "lib").mkdir()
        self.mono.commit()
        self.other = self.mono.top.parent / "another checkout"
        subprocess.run(["git", "clone", "-q", str(self.mono.top), str(self.other)], env=ENV, check=True,
                       capture_output=True)
        self.sync = self.mono.dir / "scripts" / "sync"

    def clean(self, top):
        return subprocess.run(["git", "-C", str(top), "status", "--porcelain", "--untracked-files=all"],
                              capture_output=True, text=True, env=ENV, check=True).stdout

    def refused(self, target):
        for args in (("--check", target), (target,)):
            self.assertEqual(run([self.sync, *args], self.mono.top)[:2], (2, ""), args)
        self.assertEqual((self.clean(self.mono.top), self.clean(self.other)), ("", ""))

    def test_a_listed_component_is_still_taken(self):
        self.assertEqual(run([self.sync, "--check", "plugins/x"], self.mono.top)[0], 1)

    def test_commons_in_another_letter_case(self):
        if not blind_to_case(self.mono.top.parent):
            self.skipTest("the temporary folder's file system tells letter cases apart")
        self.refused(other_case(self.mono.dir, self.mono.top))

    def test_commons_through_a_link(self):
        link = self.mono.top.parent / "link"
        link.symlink_to(self.mono.dir)
        self.refused(link)

    def test_commons_of_another_checkout(self):
        self.refused(self.other / "packages" / "commons")


class RecordsStopAtTheTopByIdentity(unittest.TestCase):
    """Fix 2 (review 1 F2): the walk for the declaration stops at the git top by the folder's
    identity, so a start typed in another letter case answers as its own spelling does."""

    def setUp(self):
        self.r = records_module()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        if not blind_to_case(self.base):
            self.skipTest("the temporary folder's file system tells letter cases apart")

    def git(self, folder, *args):
        subprocess.run(["git", "-C", str(folder), *args], check=True, env=ENV, capture_output=True)

    def repo(self, top, files):
        top.mkdir(parents=True)
        self.git(top, "init", "-q", "-b", "main")
        self.git(top, "config", "maintenance.auto", "false")
        self.git(top, "config", "gc.auto", "0")
        for rel, text in files.items():
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_text(text)
        self.git(top, "add", "--", ".")
        self.git(top, "commit", "-q", "-m", "a made-up repo")
        return top

    def same(self, start, typed):
        keys = ("records", "holder", "prefix", "state", "why")
        want = self.r.resolve(str(start))
        got = self.r.resolve(str(typed))
        self.assertEqual({k: got[k] for k in keys}, {k: want[k] for k in keys}, typed)
        return want

    def test_a_component_typed_in_another_case(self):
        holder = self.base / "holder"
        (holder / "repos" / "agentik-x").mkdir(parents=True)
        self.git(holder, "init", "-q", "-b", "main")
        top = self.repo(self.base / "agentik", {
            "components.tsv": "# name\tprefix\tsource\nx\tplugins/x\tagentik-x\n",
            "plugins/x/.hygiene-allow": "records: out\n", "plugins/x/lib/a.py": "a = 1\n"})
        self.git(top, "config", "--local", "agentik.records", str(holder / "repos"))
        start = top / "plugins" / "x"
        self.assertEqual(self.same(start, other_case(start, top))["state"], "out")
        self.same(start, other_case(start, self.base))

    def test_a_repo_nested_in_a_declaring_repo(self):
        outer = self.repo(self.base / "outer", {".hygiene-allow": "records: out\n", "README.md": "o\n"})
        inner = self.repo(outer / "inner-clone", {"README.md": "i\n"})
        answer = self.same(inner, other_case(inner, outer))
        self.assertEqual((answer["state"], answer["records"], answer["prefix"]), ("own", str(inner), "."))
