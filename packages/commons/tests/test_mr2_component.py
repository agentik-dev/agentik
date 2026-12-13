"""Row mr2-commons: each shared script run on a component, one folder below the git top, answers
as it does run at a repo's top (design/57 section 2, rulings R2 and R3). Every repo is built in a
temp dir with git config isolated; nothing reads the network or the live home."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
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
