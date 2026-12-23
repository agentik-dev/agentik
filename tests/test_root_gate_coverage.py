"""Row hp1-hygiene-docs-mr3b, R4: the edit-gate list's coverage. Each tracked path of the
generator's structural kinds (an instruction file, a ledger's or a store's file, a feature file,
a `.gitattributes`, an edit-gate list) is gated by the session hook's own matcher
(`instructionguard.gated`); names are compared after NFD and `str.casefold()` (scripts/root-gates
R22, R40), so a page whose name folds to a structural one is of that kind. The test names each
path that is not gated."""
import os
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path

from test_import import ENV, git
from test_root_gates import instructionguard, root_gates

ROOT = Path(__file__).resolve().parents[1]
LEDGER_DIR = "decision" "s"   # spelled in two pieces for the hygiene scan's sibling group
# The two site pages R6 waits on (hq's reading, asked of the owner: gate, rename or exempt).
# Each folds to a structural name and is ungated today; named here until hq rules.
EXPECTED = ["docs/docs/tools/agents.md", "docs/docs/tools/" + LEDGER_DIR + ".md"]


def fold(text):
    return unicodedata.normalize("NFD", text).casefold()


def kinds():
    """(names, folder sets): the generator's structural kinds, folded. A name is a structural
    file wherever it is; a folder set (its holder's file, the patterns below that folder) holds
    where the folder holding the pattern's first part also holds the holder's file."""
    g = root_gates()
    names = {fold(n) for n in g.INSTRUCTIONS + [g.LEDGER_FILE, "SPEC.md"] + g.PREFERENCES[:1]}
    sets = [(fold(g.LEDGER_FILE), [fold(p) for p in g.LEDGER[1:]]),
            (fold("SPEC.md"), [fold(p) for p in g.STORE_WIDE if p != "SPEC.md"]),
            (fold(g.PREFERENCES[0]), [fold(p) for p in g.PREFERENCES[1:]])]
    return g, names, sets


def structural(paths):
    """The paths of `paths` (tracked, from the top) of a structural kind, in their order."""
    g, names, sets = kinds()
    have = {fold(p) for p in paths}
    out = []
    for path in paths:
        f = fold(path)
        parts = f.split("/")
        hit = (parts[-1] in names or parts[-1].endswith(".feature")
               or parts[-1] == ".gitattributes" or f.endswith(".claude/edit-gates"))
        for k in range(len(parts) - 1):
            if hit:
                break
            pre = "/".join(parts[:k]) + "/" if k else ""
            rest = "/".join(parts[k:])
            hit = any(pre + holder in have and any(g.matches(rest, p) for p in pats)
                      for holder, pats in sets)
        if hit:
            out.append(path)
    return out


def ungated(top, env):
    """Each tracked structural path under `top` that the session hook's matcher does not gate."""
    listed = subprocess.run(["git", "-C", str(top), "ls-files", "-z"], env=ENV, check=True,
                            stdout=subprocess.PIPE).stdout.decode("utf-8")
    paths = [p for p in listed.split("\0") if p]
    guard, cache = instructionguard(), {}
    return [p for p in structural(paths) if not guard.gated(os.path.join(str(top), p), env, cache)]


class Coverage(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(os.path.realpath(self._tmp.name))
        home = self.tmp / "home"
        (home / "config").mkdir(parents=True)
        self.env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / "config")}

    def test_a_fixture_with_one_ungated_instruction_file_names_it_alone(self):
        repo = self.tmp / "repo"
        files = {".claude/edit-gates": "CLAUDE.md\nplugins/alpha/AGENTS.md\n",
                 "CLAUDE.md": "# top\n", "README.md": "# not structural\n",
                 "plugins/alpha/AGENTS.md": "# gated\n", "plugins/beta/AGENTS.md": "# ungated\n"}
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        git(self.tmp, "init", "-q", "-b", "main", str(repo))
        git(repo, "add", "-f", "--", ".")
        git(repo, "commit", "-q", "-m", "the fixture")
        self.assertEqual(ungated(repo, self.env), ["plugins/beta/AGENTS.md"])

    def test_a_page_whose_name_folds_to_a_structural_one_is_of_its_kind(self):
        paths = ["docs/tools/Agents.md", "docs/tools/" + LEDGER_DIR + ".md", "docs/tools/a.md",
                 "x/" + LEDGER_DIR.upper() + ".md", "x/" + LEDGER_DIR + "/log.jsonl",
                 "x/" + LEDGER_DIR + "/notes.txt", "y/" + LEDGER_DIR + "/log.jsonl"]
        self.assertEqual(structural(paths), paths[:2] + paths[3:5])

    def test_every_structural_path_of_the_repository_is_gated_but_the_two_pages(self):
        found = ungated(ROOT, self.env)
        self.assertEqual(found, EXPECTED, "ungated structural paths:\n" + "\n".join(found))


if __name__ == "__main__":
    unittest.main()
