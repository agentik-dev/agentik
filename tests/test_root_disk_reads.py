"""hq R42: every read of the working tree or the machine in scripts/root-gates,
scripts/root-hygiene and scripts/importlock.py is a row of TABLE.

The test parses the three scripts with `ast` and finds each call that reads the disk or the
machine: a call named in READS, a read of `os.environ` or `sys.executable`, a subprocess that is
not git, and a git call that reads the working tree or a configuration value (`status`,
`check-attr` without `--cached`, `ls-files` without `--stage` or `--cached`, `config`, `diff`,
and, since a diff reads attributes, `diff-tree`, `log` and `show`), and each reference to a
function of the module that root-hygiene's `scanner()` or `gates()` returns (hq R44, review 10's
F3) that is not on PURE, the list of that module's functions that read nothing.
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
         "TemporaryDirectory", "mkdtemp", "mkstemp", "NamedTemporaryFile", "expanduser",
         # hq R44, review 10's N3
         "isfile", "getenv", "access", "getsize", "iterdir", "rglob"}
SUBPROCESS = {"run", "Popen", "call", "check_call", "check_output"}
GIT_READS = {"status", "check-attr", "ls-files", "config", "diff", "diff-index", "diff-files",
             # hq R44, review 10's F1: a diff reads the diff attribute
             "diff-tree", "log", "show"}
# hq R44, review 10's F3: the functions of root-hygiene that return a loaded module (commons'
# scanner, scripts/root-gates)
LOADERS = {"scanner", "gates"}
# the functions of those modules that read nothing: a reference to any other is a row of TABLE
PURE = {
    "matches": "root-gates: the edit gate's glob grammar on two strings (fnmatchcase)",
    "patterns": "root-gates: a list's text in hand split into its active lines",
    "refusals": "root-gates: the lines of a text in hand that hold a refused character",
    "refusal_note": "root-gates: a message built from its arguments",
    "size_refusal": "root-gates: a size, or the length of a text in hand, against the cap",
    "utf16": "commons' scanner: a codec test on bytes in hand",
}
# the attribute source each git argv that prints a diff names (hq R44, review 10's F1)
ATTR_SOURCE = "--attr-source"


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


def is_loader(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in LOADERS and not node.args and not node.keywords)


def bound_modules(func):
    """The names a function binds to a loader's result (`mod = scanner()`, `g, rows = gates(),
    []`)."""
    names = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                pairs = ([(target, node.value)] if not isinstance(target, ast.Tuple) else
                         list(zip(target.elts, node.value.elts))
                         if isinstance(node.value, ast.Tuple) else [])
                names.update(t.id for t, v in pairs
                             if isinstance(t, ast.Name) and is_loader(v))
    return names


def module_refs(path):
    """Counter of (function, attribute) for each reference to a function of a loaded module in
    the script, PURE's included."""
    return Counter({key: n for key, n in found(path, pure=True).items()
                    if key[1].split(".")[-1] in PURE})


def found(path, pure=False):
    """Counter of (function, call) for each read of the disk or the machine in the script."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    hits = Counter()

    def visit(node, where, mods=frozenset()):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            where = node.name if where == "<module>" else where + "." + node.name
            mods = mods | bound_modules(node)
        if isinstance(node, ast.Attribute) and not node.attr.isupper() and (
                is_loader(node.value) or (isinstance(node.value, ast.Name)
                                          and node.value.id in mods)):
            if pure or node.attr not in PURE:
                hits[(where, ast.unparse(node))] += 1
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
            visit(child, where, mods)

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
        "its allowlist is the index's (hq R42), its private list the machine's (one machine); for "
        "a commit of the range (scan_commit's environment) its git log -p reads no attribute "
        "file, so no untracked or ignored .gitattributes either (review 11's F1)")
NO_CALLER = "not called by root-gates or root-hygiene"
GIT = ("root-gates' git runner (hq R44: a call into the loaded module): git at the repository, "
       "in git_env's environment (root-gates' rows); what each argv reads of the working tree is "
       "keyed where root-hygiene builds it")
ATTRS = ("hq R44 (review 10's F1): --attr-source names the commit, so its own attributes decide "
         "and no .gitattributes of the working tree is read; the machine's attributes file is "
         "one machine's")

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
    ("root-hygiene", "git", "gates().git", 1, GIT),
    ("root-hygiene", "raw", "g.git_env", 1,
     "hq R44: root-gates' environment for git, its own rows (git_env): " + A + "the override, "
     "attribute-source and config variables are dropped and set"),
    ("root-hygiene", "index_blob", "gates().git_bytes", 1, GIT + ": the index's blob"),
    ("root-hygiene", "list_text", "gates().git_bytes", 1, GIT + ": a commit's blob"),
    ("root-hygiene", "Names.rxs", "mod.private_path", 1,
     "hq R44 (review 10's F3): commons' scanner names the machine's private list from "
     "AGENTIK_HYGIENE_PRIVATE, XDG_CONFIG_HOME and the home folder: " + A + "the scanner, run "
     "as a process, reads the same list"),
    ("root-hygiene", "Names.rxs", "mod.load_private", 1,
     "hq R44 (review 10's F3): the machine's private list, read from its file: as "
     "private_path above"),
    ("root-hygiene", "commit_lines", "git diff-tree", 1, ATTRS),
    ("root-hygiene", "changed", "git diff-tree", 1,
     ATTRS + "; --name-status prints the changed paths of two trees of the commit"),
    ("root-hygiene", "screen_gates", "g.base", 1,
     "hq R44: root-gates' base (hq R13): refs, the shallow file and a graft file, the safe side "
     "(root-gates' rows)"),
    ("root-hygiene", "screen_gates", "g.rev_of", 1, GIT + ": refs/heads/main's commit"),
    ("root-hygiene", "screen_gates", "g.base_list", 1, GIT + ": main's list, from its blob"),
    ("root-hygiene", "run_range", "gates().base", 1, "as screen_gates' g.base"),
    ("root-hygiene", "main", "gates().isolate", 1,
     "hq R44: root-gates' isolate (its own rows): the same variables as git_env, in place"),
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
    ("root-hygiene", "scan_commit", "os.environ", 1,
     A + "the scanner's environment for one commit: this process's, scrubbed at start (main's "
     "row), with GIT_ATTR_SOURCE the empty tree and core.attributesFile /dev/null (review 11's "
     "F1), so its git log -p reads no .gitattributes of the working tree and no global "
     "attributes file; HOME and XDG_CONFIG_HOME stay, so its private list is the machine's; "
     "os.environ itself is not changed"),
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
     "read from the working tree only where the index holds a regular file at the path, "
     "stage 0, mode 100644 or 100755 (R43, R44), never a link (120000) or a gitlink (160000); "
     "D2 of R43, hq R24: no blob before the gitlink test"),
    ("importlock.py", "rows", "path.read_text", 1, "as exists above"),
    ("importlock.py", "read_depends", "path.exists", 1, NO_CALLER),
    ("importlock.py", "_merges", "git log", 1,
     "hq R44: --format of messages and parents, no patch, so no attribute is read"),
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

    def test_each_pure_name_is_referenced_and_reads_nothing(self):
        """hq R44: PURE holds no stale name, and each has its line of why it reads nothing."""
        used = {key[1].split(".")[-1] for key in module_refs(SCRIPTS["root-hygiene"])}
        self.assertEqual(sorted(set(PURE) - used), [])
        for name, why in PURE.items():
            self.assertTrue(why.strip(), name)

    def test_a_diff_of_root_hygiene_names_its_attribute_source(self):
        """hq R44 (review 10's F1): each git argv of scripts/root-hygiene that runs diff-tree,
        log or show names --attr-source in the same call or literal."""
        tree = ast.parse(SCRIPTS["root-hygiene"].read_text(encoding="utf-8"))
        seen, missing = 0, []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Call, ast.List, ast.Tuple)):
                words = constants(node)
                if {"diff-tree", "log", "show"} & set(words) and any(
                        w.startswith("-") for w in words):
                    seen += 1
                    if ATTR_SOURCE not in words:
                        missing.append(ast.unparse(node)[:80])
        self.assertGreaterEqual(seen, 2)
        self.assertEqual(missing, [])

    def red_copy(self, line):
        """compare() of a copy of scripts/root-hygiene with one function probe_r44 added that
        holds line."""
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "root-hygiene"
            shutil.copyfile(str(SCRIPTS["root-hygiene"]), str(copy))
            with open(str(copy), "a", encoding="utf-8") as fh:
                fh.write("\n\ndef probe_r44():\n    %s\n" % line)
            return compare("root-hygiene", copy, TABLE)

    def test_a_call_into_the_scanners_module_on_no_list_is_red(self):
        """hq R44 (review 10's F3): a call into the scanner's module that neither PURE nor TABLE
        holds is red, named; through a bound name as well; a PURE one is not."""
        self.assertEqual(self.red_copy("return scanner().load_ignores('x')"),
                         ["scripts/root-hygiene: probe_r44: scanner().load_ignores, a call with "
                          "no row"])
        self.assertEqual(self.red_copy("mod = scanner(); return mod.private_path()"),
                         ["scripts/root-hygiene: probe_r44: mod.private_path, a call with no row"])
        self.assertEqual(self.red_copy("g, x = gates(), 1; return g.top(x)"),
                         ["scripts/root-hygiene: probe_r44: g.top, a call with no row"])
        self.assertEqual(self.red_copy("return scanner().utf16(b'x')"), [])

    def test_os_getenv_is_red(self):
        """hq R44 (review 10's N3): os.getenv and the other five names of N3 are reads."""
        for call in ("os.getenv('X')", "os.path.isfile('x')", "os.access('x', 0)",
                     "os.path.getsize('x')", "Path('x').iterdir()", "Path('x').rglob('*')"):
            with self.subTest(call=call):
                self.assertEqual(self.red_copy("return " + call),
                                 ["scripts/root-hygiene: probe_r44: %s, a call with no row"
                                  % call.rsplit("(", 1)[0]])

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
