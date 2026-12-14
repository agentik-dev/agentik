"""hq R42: every read of the working tree or the machine in scripts/root-gates,
scripts/root-hygiene and scripts/importlock.py is a row of TABLE.

The test parses the three scripts with `ast` and finds each call that reads the disk or the
machine: a call named in READS, a read of `os.environ` or `sys.executable`, a subprocess that is
not git, and a git call that reads the working tree or a configuration value (`status`,
`check-attr` without `--cached`, `ls-files` without `--stage` or `--cached`, `config`, `diff`).
Each is keyed by its script, its function and the call's text, with the number of times it
occurs there. A call with no row fails, and so does a row with no call: a new way for a decision
to depend on the disk fails here before it reaches a review. A row's reason says why two clean
trees of one commit agree on the call, or which ruling names the comparison."""

import ast
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = {name: ROOT / "scripts" / name for name in ("root-gates", "root-hygiene", "importlock.py")}

READS = {"open", "read_text", "read_bytes", "exists", "lexists", "is_file", "is_dir", "isdir",
         "islink", "is_symlink", "lstat", "stat", "realpath", "resolve", "readlink", "listdir",
         "scandir", "walk", "glob", "samefile", "getcwd", "cwd", "SourceFileLoader",
         "TemporaryDirectory", "mkdtemp", "mkstemp", "NamedTemporaryFile", "expanduser"}
SUBPROCESS = {"run", "Popen", "call", "check_call", "check_output"}
GIT_READS = {"status", "check-attr", "ls-files", "config", "diff", "diff-index", "diff-files"}


def constants(node):
    """The string constants directly among a call's arguments, or a list or tuple literal's
    elements (a git argv built in a literal, then passed on, is read there)."""
    items = (node.elts if isinstance(node, (ast.List, ast.Tuple))
             else list(node.args) + [k.value for k in node.keywords])
    return [n.value for n in items if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def is_git(first):
    """Whether a subprocess's argv literal starts with git (`"git"`, `*GIT`, `*g.GIT`)."""
    if isinstance(first, ast.Constant):
        return first.value == "git"
    if isinstance(first, ast.Starred):
        v = first.value
        return (isinstance(v, ast.Name) and v.id == "GIT") or (
            isinstance(v, ast.Attribute) and v.attr == "GIT")
    return False


def found(path):
    """Counter of (function, call) for each read of the disk or the machine in the script."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    hits = Counter()

    def visit(node, where):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            where = node.name if where == "<module>" else where + "." + node.name
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and (
                (node.value.id, node.attr) in (("os", "environ"), ("sys", "executable"))):
            hits[(where, "%s.%s" % (node.value.id, node.attr))] += 1
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            text = ast.unparse(func)
            if name in READS:
                hits[(where, text)] += 1
            elif text.startswith("subprocess.") and name in SUBPROCESS:
                argv = node.args[0] if node.args else None
                if not (isinstance(argv, ast.List) and argv.elts and is_git(argv.elts[0])):
                    first = argv.elts[0] if isinstance(argv, ast.List) and argv.elts else argv
                    hits[(where, "%s [%s]" % (text, ast.unparse(first) if first else ""))] += 1
        if isinstance(node, (ast.Call, ast.List, ast.Tuple)):
            words = constants(node)
            if not isinstance(node, ast.Call) and not any(w == "git" or w.startswith("-")
                                                          for w in words):
                words = []   # a literal of names (attributes, say), no git argv
            for sub in GIT_READS.intersection(words):
                if sub == "check-attr" and "--cached" in words:
                    continue
                if sub == "ls-files" and {"--stage", "-s", "--cached"} & set(words):
                    continue
                hits[(where, "git %s" % sub)] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, where)

    visit(tree, "<module>")
    return hits


def compare(script, path, table):
    """The messages for script at path against its rows: a call with no row, a row with no call,
    a count that differs."""
    rows = {(f, c): n for s, f, c, n, _ in table if s == script}
    got = found(path)
    out = []
    for key, n in sorted(got.items()):
        if key not in rows:
            out.append("scripts/%s: %s: %s, a call with no row" % (script, key[0], key[1]))
        elif rows[key] != n:
            out.append("scripts/%s: %s: %s, %d calls, the row says %d"
                       % (script, key[0], key[1], n, rows[key]))
    for key in sorted(set(rows) - set(got)):
        out.append("scripts/%s: %s: %s, a row with no call" % (script, key[0], key[1]))
    return out


A = "two clean trees of one commit are one machine's: "
TMP = "a scratch file or folder the script writes and removes; no decision reads the machine's"
SCAN = ("commons' scanner (code of the commit) reads the tracked files, which a clean tree holds "
        "as the index does, and untracked ones git does not ignore, which print a status line; "
        "its allowlist is the index's (hq R42), its private list the machine's (one machine)")
NO_CALLER = "not called by root-gates or root-hygiene"

# (script, function, call, count, why two clean trees of one commit agree / the ruling)
TABLE = [
    ("root-gates", "<module>", "Path(__file__).resolve", 1,
     "the script's own folder, to import scripts/importlock.py: code of the commit"),
    ("root-gates", "git_env", "os.environ", 1,
     A + "the override, attribute-source and config variables are dropped and set (hq R14, R18, "
     "R25, R29, R40)"),
    ("root-gates", "isolate", "os.environ", 4, "as git_env: the same variables, in place"),
    ("root-gates", "grafts_file", "os.path.lexists", 1,
     "hq R13: a graft file is refused in either tree, the safe side"),
    ("root-gates", "info_attributes_refusal", "os.path.lexists", 1,
     "hq R34: a rule in info/attributes is refused in either tree, the safe side"),
    ("root-gates", "info_attributes_refusal", "open", 1, "hq R34, as above"),
    ("root-gates", "index_components", "tempfile.TemporaryDirectory", 1, TMP),
    ("root-gates", "index_components", "open", 1,
     TMP + ": the index's components.tsv written for importlock's parser (hq R42)"),
    ("root-gates", "names_link", "os.path.islink", 2,
     "hq R37, R40: after the exact and folded index tests, a link on disk alone; it only "
     "refuses more"),
    ("root-gates", "names_link", "os.path.isdir", 1,
     "a tracked name that is a link on disk alone (hq R37); it only refuses more"),
    ("root-gates", "own_lines", "os.path.islink", 1,
     "hq R10, R37, R40: after the exact and folded index tests; it only refuses more"),
    ("root-gates", "own_lines", "path.is_file", 1,
     "an own list: read from the working tree only where the index holds the path (R43); "
     "a clean tree holds the index's bytes (hq R11, R43's D1)"),
    ("root-gates", "own_lines", "path.read_bytes", 1, "as is_file above"),
    ("root-gates", "links_of", "os.path.islink", 1,
     "hq R23, R37: a tracked non-link name below no tracked link; it only refuses more"),
    ("root-gates", "link_refusal", "os.path.islink", 1,
     "hq R34's comparison: each 120000 entry held on disk with its own target"),
    ("root-gates", "link_refusal", "os.readlink", 1, "hq R34's comparison, as above"),
    ("root-gates", "line_links", "os.path.islink", 1,
     "hq R37, R40: after the exact and folded index tests; it only refuses more"),
    ("root-gates", "line_links", "os.path.isdir", 1,
     "a tracked name that is a link on disk alone (hq R37); it only refuses more"),
    ("root-gates", "clean", "git status", 1,
     "hq R21's comparison: --untracked-files=no, tracked paths alone, empty in a clean tree"),
    ("root-gates", "byte_refusals", "path.is_symlink", 1,
     "hq R21, R23's comparison: the list on disk, which the hook reads"),
    ("root-gates", "byte_refusals", "path.is_file", 1, "hq R21's comparison, as above"),
    ("root-gates", "byte_refusals", "path.read_bytes", 1,
     "hq R21's comparison: the list on disk against HEAD's blob in a clean tree"),
    ("root-gates", "main", "path.is_file", 1,
     "the root list in --check: read from the working tree only where the index holds the "
     "path (R43); the file the hook reads, a clean tree holds the index's bytes (hq R21, "
     "R43's D4)"),
    ("root-gates", "main", "path.read_bytes", 1, "as is_file above"),
    ("root-gates", "main", "p.is_symlink", 1,
     "hq R23: a link at .claude or the list before the write; it only refuses"),
    ("root-hygiene", "<module>", "Path(__file__).resolve", 1,
     "the script's own folder: importlock, root-gates and commons' scanner, code of the commit"),
    ("root-hygiene", "main", "os.environ", 1,
     A + "scrub takes the override and config variables out and sets the rest (hq R18, R25, R29, "
     "R40)"),
    ("root-hygiene", "info_attributes_refusal", "os.path.lexists", 1,
     "hq R34: a rule in info/attributes is refused in either tree, the safe side"),
    ("root-hygiene", "info_attributes_refusal", "open", 1, "hq R34, as above"),
    ("root-hygiene", "from_index", "tempfile.TemporaryDirectory", 1, TMP),
    ("root-hygiene", "from_index", "open", 1,
     TMP + ": the index's components.tsv written for importlock's parser (hq R42)"),
    ("root-hygiene", "scan", "subprocess.run [sys.executable]", 1, SCAN),
    ("root-hygiene", "scan", "sys.executable", 1,
     A + "the interpreter that runs commons' scanner"),
    ("root-hygiene", "scanner", "importlib.machinery.SourceFileLoader", 1,
     "commons' scanner beside the script: code of the commit"),
    ("root-hygiene", "tree_lines", "os.path.islink", 1,
     "a scanner hit's path for the sibling rule: tracked (a clean tree holds the index's "
     "entry) or untracked and not ignored (a status line); a read that fails keeps the row"),
    ("root-hygiene", "tree_lines", "os.readlink", 1, "as islink above"),
    ("root-hygiene", "tree_lines", "open", 1, "as islink above"),
    ("root-hygiene", "scan_commit", "folder.is_dir", 1,
     "a component's folder, read only where the index holds a file under it (hq R42); a "
     "missing one is exit 2, the safe side; in a scratch repository, the script's own"),
    ("root-hygiene", "scan_merge_content", "os.environ", 1,
     "the scratch repository's git environment: no GIT_ variable, SCRATCH_ENV set"),
    ("root-hygiene", "scan_merge_content", "open", 2,
     "the scratch repository the script builds from blobs and removes"),
    ("root-hygiene", "gates", "importlib.machinery.SourceFileLoader", 1,
     "scripts/root-gates beside the script: code of the commit"),
    ("root-hygiene", "folds", "os.path.samefile", 1,
     A + "the volume's fold, one volume for both trees (hq R39's precedent)"),
    ("root-hygiene", "gated", "os.path.realpath", 2,
     "hq R42 names it: realpath only adds forms to match, so it only refuses more"),
    ("root-hygiene", "list_attribute_rows", "git check-attr", 1,
     "--cached (the index, hq R40) or --source rev (a commit); no attributes file of the user's"),
    ("root-hygiene", "run_range", "tempfile.TemporaryDirectory", 1, TMP),
    ("root-hygiene", "run_range", "open", 1,
     TMP + ": the range tip's allowlists, from its blobs"),
    ("root-hygiene", "run_tree", "tempfile.TemporaryDirectory", 1, TMP),
    ("root-hygiene", "run_tree", "open", 1,
     TMP + ": the index's .hygiene-allow, or an empty one (hq R42)"),
    ("importlock.py", "git_env", "os.environ", 1,
     A + "the override, attribute-source and config variables are dropped and set (hq R18, "
     "R25, R29)"),
    ("importlock.py", "rows", "path.exists", 1,
     "components.tsv: a scratch copy of the index's blob (hq R42); import.lock in a range: "
     "read from the working tree only where the index holds the path (R43); D2 of R43, hq "
     "R24: no blob before the gitlink test"),
    ("importlock.py", "rows", "path.read_text", 1, "as exists above"),
    ("importlock.py", "read_depends", "path.exists", 1, NO_CALLER),
]


class DiskReadTableTest(unittest.TestCase):
    def test_every_read_has_a_row_and_every_row_a_read(self):
        msgs = []
        for script, path in SCRIPTS.items():
            msgs += compare(script, path, TABLE)
        self.assertEqual(msgs, [])

    def test_each_row_has_a_reason(self):
        for row in TABLE:
            self.assertTrue(row[4].strip(), row)

    def test_one_more_read_is_red_naming_it(self):
        """A copy of each script with one os.path.exists call added: red, naming the call."""
        with tempfile.TemporaryDirectory() as tmp:
            for script, path in SCRIPTS.items():
                copy = Path(tmp) / script
                shutil.copyfile(str(path), str(copy))
                with open(str(copy), "a", encoding="utf-8") as fh:
                    fh.write("\n\ndef probe_r42():\n    return os.path.exists('x')\n")
                self.assertEqual(compare(script, copy, TABLE),
                                 ["scripts/%s: probe_r42: os.path.exists, a call with no row"
                                  % script])


if __name__ == "__main__":
    unittest.main()
