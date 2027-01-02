"""Row s2aa-gate-checkout, packet 4: the cases that split a builder's linked worktree from a clean
clone of the same commit (rows mr3g-gate-rules and mr4-gate), each through a real job of the gate.

An `_a` test has a recipe that reads its input as the root's scripts once did, with no guard: the
job in the worktree gives one answer and the job in a checkout of the commit gives the commit's, so
the test can fail. A `_b` test runs this repository's own root scripts over a made-up tree: the
gate's answer, from the worktree that holds what no commit does, is the one a clean clone gives,
the clone made in the test. A case that no longer splits says which guard closed it.

`gate run --check` refuses a worktree whose dirt it sees, so each test queues the job's own form:
the worktree alone (in place), or with it the sha and the repository's common directory. Every
repository, queue, home and cache is made up, under the test's temp folder, as in
`test_s2aa_check_job.py`."""
import os
import re
import subprocess
import time
from collections import namedtuple
from pathlib import Path

import pytest

from claude_session import gate, land
from test_nw5_check_proof import git
from test_s2aa_check_job import box, one_word, words  # noqa: F401  (box: the fixture)

TOP = Path(__file__).resolve().parents[3]
PY = "/usr/bin/python3"
LIST = ".claude/edit-gates"
LEDGER = "decision" "s"           # in two pieces for the hygiene scan's sibling group
LEDGER_FILE = "DECISION" "S.md"
TERM, SIB = "zorblax", "frobnitz"        # two made-up private terms, the second a sibling's name
OWN = "# alpha's list\n" + LEDGER_FILE + "\nCLAUDE.md\n"
ALLOW = LIST + ": sibling\n(commit identity)/*: identity\n"
BINARY = b"\0\nthe %s tool\n"

# What a `check` gave: the job's (or make's) exit, the recipe's own, and what the recipe printed.
Answer = namedtuple("Answer", "exit own said")
# The line check-affected ends a component with: its seconds are the clock's, never the tree's.
TIMED = re.compile(r"^(check-affected: ran \d+/\d+ \S+ in )\d+\.\d( s, exit -?\d+)$", re.M)


# ---- the recipe, and the three places it runs in ------------------------------------------------

def recipe(box, *lines):
    """`check` runs these lines of sh in its tree and exits their code."""
    box.hook("(", *lines, ") > %s/said 2>&1" % box.out, "own=$?",
             "echo $own > %s/own" % box.out, "exit $own")


def seen(box, code, log=""):
    own = box.out / "own"
    assert own.exists(), "the recipe never ran: exit %s\n%s" % (code, log)
    got = Answer(code, int(own.read_text()), (box.out / "said").read_text())
    own.unlink()
    assert code == (2 if got.own else 0), (got, log)         # make's exit for a red recipe is 2
    return got


def job(box, command, more):
    env = {**os.environ, **(more or {})}
    entry = gate.enqueue(box.root, os.path.realpath(box.tree), command, env, [], 600, "", None,
                         time.time())
    gate.serve(box.root, gate.Fx(idle=0, poll=0.05))
    return seen(box, box.result(entry["id"])["exit"], box.log(entry["id"]))


def in_place(box, more=None):
    """Today's form: `make check` in the worktree as it stands."""
    return job(box, one_word(box), more)


def by_checkout(box, more=None):
    """The checkout's form: `make check` in a checkout of the worktree's HEAD."""
    got = job(box, words(box, git(box.tree, "rev-parse", "HEAD")), more)
    assert box.folders() == []
    return got


def clean_clone(box):
    """`make check` in a clean clone of the commit, elsewhere, with nothing beside it."""
    clone = box.tmp / "elsewhere" / "clone"
    clone.parent.mkdir()
    git(box.tmp, "clone", "-q", "-b", "work", str(box.path), str(clone))
    git(clone, "branch", "-q", "main", "origin/main")
    assert (clone / ".git").is_dir()
    p = subprocess.run(["make", "check"], cwd=clone, env=land.bare_env(), text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return seen(box, p.returncode, p.stdout)


def split(box, here, there, more=None):
    """(a): the recipe's exit is `here` in the worktree and `there` in the checkout."""
    was, now = in_place(box, more), by_checkout(box, more)
    assert (was.own, now.own) == (here, there), (was, now)
    return was, now


def timeless(got):
    return got._replace(said=TIMED.sub(r"\1-\2", got.said))


def same(box, want, more=None):
    """(b): the gate's answer is the clean clone's, word for word but for check-affected's seconds,
    and that is `want`."""
    theirs, ours = clean_clone(box), by_checkout(box, more)
    assert timeless(ours) == timeless(theirs)
    assert ours.own == want, ours
    return ours


SAID = ("commons\nrunner\ncheck-affected: run 1/2 commons\nran commons\n"
        "check-affected: ran 1/2 commons in 0.1 s, exit 0\ncheck-affected: run 2/2 runner\n"
        "check-affected: ran 2/2 runner in 12.0 s, exit 2\n")


@pytest.mark.parametrize("old, new, equal", [
    ("in 0.1 s", "in 0.0 s", True),
    ("in 12.0 s", "in 9.9 s", True),
    ("exit 0", "exit 1", False),
    ("ran 1/2 commons in", "ran 1/2 relay in", False),
    ("ran 1/2 commons in", "ran 1/3 commons in", False),
    ("ran commons", "ran relay", False),
    ("in 0.1 s, exit 0", "in 0.0 s, exit 0 more", False),
    ("ran 1/2 commons in 0.1 s", "root-tests: commons in 0.0 s", False)])
def test_same_leaves_out_check_affecteds_seconds_alone(monkeypatch, old, new, equal):
    """Two runs of one commit differ in the seconds that check-affected prints, and in no word."""
    assert SAID.count(old) == 1
    ours, theirs = Answer(2, 2, SAID), Answer(2, 2, SAID.replace(old, new))
    monkeypatch.setitem(globals(), "by_checkout", lambda box, more=None: ours)
    monkeypatch.setitem(globals(), "clean_clone", lambda box: theirs)
    if equal:
        assert same(None, 2) == ours
    else:
        with pytest.raises(AssertionError):
            same(None, 2)


# ---- the tree -----------------------------------------------------------------------------------

def write(top, files):
    for rel, text in files.items():
        path = top / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())


def step(box, files=None, links=None, remove=(), untrack=(), disk=True, listed=False):
    """One commit of the branch: `files` written, `links` ({path: target}) made in the index, and
    on the disk with `disk`, `remove` gone, `untrack` out of the index alone; the edit-gate list
    written again with `listed`, as its generator would."""
    tree = box.tree
    if remove:
        git(tree, "rm", "-rqf", "--", *remove)
    if untrack:
        git(tree, "rm", "-q", "--cached", "--", *untrack)
    write(tree, files or {})
    if files:
        git(tree, "add", "-f", "--", *files)
    for rel, target in (links or {}).items():
        (box.tmp / "target").write_text(target)
        blob = git(tree, "hash-object", "-w", "--no-filters", str(box.tmp / "target"))
        git(tree, "update-index", "--add", "--cacheinfo", "120000,%s,%s" % (blob, rel))
        if disk:
            git(tree, "checkout-index", "-f", "--", rel)
    if listed:
        generator(tree)
        git(tree, "add", "-f", "--", LIST)
    git(tree, "commit", "-q", "--allow-empty", "-m", "work: a step of the case")
    return git(tree, "rev-parse", "HEAD")


def generator(tree):
    return subprocess.run([PY, "-B", str(TOP / "scripts" / "root-gates")], cwd=tree,
                          env=land.bare_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True)


def on_main(box, files):
    """`files` committed on main, and main merged into the branch."""
    write(box.path, files)
    git(box.path, "add", "-f", "--", *files)
    git(box.path, "commit", "-qm", "main: the tree")
    box.join_main()


def user_config(section, name, value):
    """A line of the user's own configuration."""
    with open(os.environ["GIT_CONFIG_GLOBAL"], "a") as fh:
        fh.write("[%s]\n\t%s = %s\n" % (section, name, value))


def ignored_everywhere(box, *patterns):
    """`patterns` in the user's global excludes file, so that no status names what they hide."""
    (box.tmp / "ignore").write_text("".join(p + "\n" for p in patterns))
    user_config("core", "excludesFile", box.tmp / "ignore")


def unseen(box):
    """The worktree's dirt is in no status line."""
    assert git(box.tree, "status", "--porcelain", "--untracked-files=all") == ""


def tree_ignore(box, *patterns):
    return (box.tree / ".gitignore").read_text() + "".join(p + "\n" for p in patterns)


@pytest.fixture
def real(box, monkeypatch):  # noqa: F811
    """main holds two components, their files and the edit-gate list that root-gates writes for
    them; the private terms are in a list of the test's own."""
    private = box.tmp / "private.tsv"
    private.write_text("person\t%s\nsibling\t%s\n" % (TERM, SIB))
    monkeypatch.setenv("AGENTIK_HYGIENE_PRIVATE", str(private))
    write(box.path, {
        "components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n"
                          "beta\tpackages/beta\tsrc-beta\n",
        "plugins/alpha/" + LIST: OWN,
        "plugins/alpha/" + LEDGER_FILE: "ledger\n",
        "plugins/alpha/%s/log.jsonl" % LEDGER: "",
        "plugins/alpha/CLAUDE.md": "rules\n",
        "packages/beta/CLAUDE.md": "rules\n",
        "README.md": "readme\n",
        ".hygiene-allow": ALLOW})
    git(box.path, "add", "-f", "--", "components.tsv", "plugins", "packages", "README.md",
        ".hygiene-allow")
    out = generator(box.path)
    assert out.returncode == 0, out.stdout
    git(box.path, "add", "-f", "--", LIST)
    git(box.path, "commit", "-qm", "main: two components")
    box.join_main()
    return box


SCRIPTS = {"list": "root-gates --check", "tree": "root-hygiene --require-private",
           "range": "root-hygiene --require-private --range main..HEAD"}


def scripts(box, *names):
    """`check` runs the root's own scripts named, says each one's exit and exits the highest."""
    lines = ["worst=0"]
    for name in names:
        lines += ["%s -B %s/scripts/%s" % (PY, TOP, SCRIPTS[name]), "code=$?",
                  "echo \"%s exit $code\"" % name, "[ $code -le $worst ] || worst=$code"]
    recipe(box, *lines, "exit $worst")


def test_the_tree_is_green_where_no_case_touched_it(real):
    """The control of every `_b` test: the red it sees is the case's."""
    step(real, {"docs/more.md": "more\n"}, listed=True)
    scripts(real, "list", "tree", "range")
    same(real, 0)


# ---- review 1, F4: untracked and empty folders --------------------------------------------------

def test_r1f4_untracked_and_empty_folders_a(box):  # noqa: F811
    step(box, {"plugins/alpha/one.md": "one\n"})
    write(box.tree, {"plugins/gamma/new.md": "in no commit\n"})
    (box.tree / "plugins" / "alpha" / "spec").mkdir()
    step(box, {"list": "plugins\nplugins/alpha\nplugins/alpha/spec\nplugins/gamma\n"})
    recipe(box, "find plugins -type d | sort | diff list -")
    split(box, 0, 1)


def test_r1f4_untracked_and_empty_folders_b(real):
    """The list is as it was written from the disk: it names the folder that no commit holds."""
    new = "plugins/gamma/CLAUDE.md"
    write(real.tree, {new: "in no commit\n"})
    git(real.tree, "add", "--", new)
    before = (real.tree / LIST).read_text()
    assert generator(real.tree).returncode == 0
    assert (real.tree / LIST).read_text() != before
    git(real.tree, "rm", "-q", "--cached", "--", new)
    (real.tree / "plugins" / "alpha" / "spec").mkdir()
    git(real.tree, "add", "-f", "--", LIST)
    git(real.tree, "commit", "-qm", "work: the list")
    scripts(real, "list")
    assert "is not current" in same(real, 1).said


# ---- review 5, F1, and review 6, F1: links in the index alone -----------------------------------

def test_r5f1_index_only_link_a(box):  # noqa: F811
    at = "plugins/alpha/" + LEDGER
    step(box, {"packages/f": "f\n"}, links={at: "../../packages"}, disk=False)
    assert not os.path.lexists(box.tree / at)
    recipe(box, "[ ! -L %s ] || exit 2" % at)
    split(box, 0, 2)


def test_r5f1_index_only_link_b(real):
    at = "plugins/alpha/" + LEDGER
    step(real, remove=[at], links={at: "../../packages"}, disk=False, listed=True)
    assert not os.path.lexists(real.tree / at)
    scripts(real, "list")
    assert repr(at) in same(real, 2).said


# the link, its target, and the glob of a line that reaches it
GLOBS = {"top": ("lnk", "plugins", "*"), "depth": ("tools/lnk", "../plugins", "*/*"),
         "own list": ("plugins/alpha/dec", "../../packages", "plugins/alpha/*"),
         "own folder": ("plugins/alpha/.claude", "../../packages", "plugins/*/.claude")}


@pytest.mark.parametrize("shape", sorted(GLOBS))
def test_r6f1_glob_reached_link_a(box, shape):  # noqa: F811
    at, target, glob = GLOBS[shape]
    step(box, {"plugins/alpha/f": "f\n", "packages/f": "f\n", "tools/f": "f\n"},
         links={at: target}, disk=False)
    recipe(box, "for p in %s; do if [ -L \"$p\" ] && [ -d \"$p\" ]; then exit 2; fi; done" % glob)
    split(box, 0, 2)


@pytest.mark.parametrize("shape", sorted(GLOBS))
def test_r6f1_glob_reached_link_b(real, shape):
    at, target, _ = GLOBS[shape]
    files = {"plugins/alpha/" + LIST: OWN + "*/one.md\n"} if shape == "own list" else None
    step(real, files, remove=[at] if shape == "own folder" else (), links={at: target}, disk=False,
         listed=True)
    scripts(real, "list")
    assert at in same(real, 2).said


# ---- review 7 -----------------------------------------------------------------------------------

def test_r7f1_link_to_dot_git(real):
    """`.git` is a file in every linked worktree, the checkout too, and a folder in a clone:
    root-gates' own reading of the index alone gives the clone's answer here."""
    step(real, links={"lnk": ".git"}, listed=True)
    assert (real.tree / "lnk").is_file()
    scripts(real, "list")
    assert "'lnk'" in same(real, 2).said


def beside(box, name):
    """A path beside the worktree, which `../<name>` in it names."""
    return box.tree.parent / name


def test_r7f1_link_leaving_a(box):  # noqa: F811
    step(box, links={"lnk": "../ext"})
    beside(box, "ext").mkdir()
    recipe(box, "[ ! -d lnk ] || exit 2")
    split(box, 2, 0)


def test_r7f1_link_leaving_b(real):
    step(real, links={"lnk": "../ext"}, listed=True)
    beside(real, "ext").mkdir()
    scripts(real, "list")
    assert "'lnk'" in same(real, 2).said


def test_r7f2_top_venv_a(box):  # noqa: F811
    step(box, {".gitignore": ".claude/worktrees/\n"})
    (box.tree / ".venv").mkdir()
    write(box.tree, {".venv/pyvenv.cfg": "home = /usr/bin\n"})
    assert git(box.tree, "status", "--porcelain") == "?? .venv/"
    recipe(box, "[ ! -e .venv ] || exit 1")
    split(box, 1, 0)


# ---- review 8 -----------------------------------------------------------------------------------

def test_r8f1_folded_link(real):
    step(real, links={"plugins/alpha/agents.md": "../../README.md"}, listed=True)
    scripts(real, "list")
    said = same(real, 2).said
    assert "'plugins/alpha/AGENTS.md'" in said and "'plugins/alpha/agents.md'" in said


# ---- review 9: an input file that the user's excludes file alone hides --------------------------

def test_r9f1_components_a(box):  # noqa: F811
    text = "alpha\tplugins/alpha\tx\n"
    step(box, {"components.tsv": text, "list": "plugins/alpha\n"})
    ignored_everywhere(box, "/components.tsv")
    step(box, untrack=["components.tsv"])
    unseen(box)
    recipe(box, "cut -f2 components.tsv | diff list -")
    split(box, 0, 1)


def test_r9f1_components_b(real):
    ignored_everywhere(real, "/components.tsv")
    step(real, {"plugins/alpha/notes.md": "a %s note\n" % TERM}, untrack=["components.tsv"])
    unseen(real)
    scripts(real, "list", "tree")
    said = same(real, 1).said
    assert "list exit 1" in said and "tree exit 1" in said


ALLOWED = "notes.md: person\n"


def test_r9f3_allow_a(box):  # noqa: F811
    step(box, {".hygiene-allow": ALLOWED, "notes.md": "a %s note\n" % TERM})
    ignored_everywhere(box, "/.hygiene-allow")
    step(box, untrack=[".hygiene-allow"])
    unseen(box)
    recipe(box, "for f in $(git grep -l %s); do grep -q \"^$f:\" .hygiene-allow || exit 1; done"
           % TERM)
    split(box, 0, 1)


def test_r9f3_allow_b(real):
    ignored_everywhere(real, "/.hygiene-allow")
    write(real.tree, {".hygiene-allow": ALLOW + ALLOWED})
    step(real, {"notes.md": "a %s note\n" % TERM}, untrack=[".hygiene-allow"])
    unseen(real)
    scripts(real, "tree")
    assert "notes.md" in same(real, 1).said


# ---- reviews 10 and 11: what a range reads ------------------------------------------------------

NO_BINARY = ("if git log -p main..HEAD -- notes | grep -aq '^Binary files\\|^+.*%s'; "
             "then exit 1; fi")


def test_r10f1_diff_attribute_a(box):  # noqa: F811
    """The rule that spares a component's own name reads a diff's lines; on a binary file it can
    read none, so the row stands."""
    ignored_everywhere(box, "/.gitattributes")
    step(box, {"notes/x.bin": BINARY % SIB.encode()})
    step(box, remove=["notes/x.bin"])
    write(box.tree, {".gitattributes": "* diff\n"})
    unseen(box)
    recipe(box, NO_BINARY % TERM)
    split(box, 0, 1)


def test_r10f1_diff_attribute_b(real):
    ignored_everywhere(real, "/.gitattributes")
    step(real, {"components.tsv": (real.tree / "components.tsv").read_text()
                + "%s\tplugins/%s\tsrc\n" % (SIB, SIB),
                "plugins/%s/README.md" % SIB: "a component\n"}, listed=True)
    step(real, {"notes/x.bin": BINARY % SIB.encode()})
    step(real, remove=["notes/x.bin"])
    write(real.tree, {".gitattributes": "* diff\n"})
    unseen(real)
    scripts(real, "range")
    assert "notes/x.bin  sibling" in same(real, 1).said


LOCK = "alpha\tplugins/alpha\t%s\t%s\n"


def locked(box):
    """A commit with a private term, then `import.lock` a link to a file beside the worktree that
    pins the commit after it, as if both came from a source."""
    step(box, {"notes.md": "a %s note\n" % TERM})
    tip = step(box, remove=["notes.md"], links={"import.lock": "../lock"})
    beside(box, "lock").write_text(LOCK % (tip, git(box.tree, "rev-parse", "HEAD^{tree}")))
    unseen(box)


def test_r10f2_lock_link_a(box):  # noqa: F811
    locked(box)
    recipe(box, "pins=$([ ! -e import.lock ] || cut -f3 import.lock)",
           "if git log -p main..HEAD --not $pins | grep -aq '^+.*%s'; then exit 1; fi" % TERM)
    split(box, 0, 1)


def test_r10f2_lock_link_b(real):
    locked(real)
    scripts(real, "range")
    assert "notes.md  person" in same(real, 1).said


SCANNER = {"s1, at the top": (".gitattributes", "* diff\n"),
           "s2, at depth": ("notes/.gitattributes", "x.bin diff\n")}


def appended(box, case):
    """main's binary file holds a private term; the branch adds a line to it, then removes it."""
    ignored_everywhere(box, ".gitattributes")
    data = BINARY % TERM.encode()
    on_main(box, {"notes/x.bin": data, "notes/kept.md": "kept\n"})
    step(box, {"notes/x.bin": data + b"more\n"})
    step(box, remove=["notes/x.bin"])
    at, rule = SCANNER[case]
    write(box.tree, {at: rule})
    unseen(box)


@pytest.mark.parametrize("case", sorted(SCANNER))
def test_r11f1_scanner_diff_a(box, case):  # noqa: F811
    appended(box, case)
    recipe(box, NO_BINARY % TERM)
    split(box, 0, 1)


@pytest.mark.parametrize("case", sorted(SCANNER))
def test_r11f1_scanner_diff_b(real, case):
    appended(real, case)
    scripts(real, "range")
    assert "notes/x.bin  person" in same(real, 1).said


# ---- probe N5: an ignored .gitattributes that unsets, or sets, an attribute of a list -----------

ALPHA = "plugins/alpha/"
# the commit's files (`.gitignore` is added to the tree's), the worktree's own file, and the
# user's excludes file
N5 = {
    "d1a": ({".gitattributes": LIST + " text\n", ".claude/.gitignore": ".gitattributes\n"},
            {".claude/.gitattributes": "edit-gates -text\n"}, None),
    "d1b": ({".gitattributes": ALPHA + LIST + " eol=lf\n",
             ".gitignore": "/plugins/alpha/.gitattributes\n"},
            {ALPHA + ".gitattributes": LIST + " !eol\n"}, None),
    "d1c": ({".gitattributes": "plugins/*/" + LIST + " text\n",
             ".gitignore": "/plugins/alpha/.claude/*\n!/plugins/alpha/" + LIST + "\n"},
            {ALPHA + ".claude/.gitattributes": "edit-gates -text\n"}, None),
    "d1d": ({".gitattributes": LIST + " text\n"},
            {".claude/.gitattributes": "edit-gates -text\n"}, ".gitattributes"),
    "d1e": ({".gitattributes": "[attr]listy text eol=lf\n" + LIST + " listy\n",
             ".claude/.gitignore": ".gitattributes\n"},
            {".claude/.gitattributes": "edit-gates -text -eol\n"}, None),
    "d2a": ({".claude/.gitignore": ".gitattributes\n"},
            {".claude/.gitattributes": "edit-gates text eol=crlf\n"}, None),
}
D1 = [name for name in sorted(N5) if name < "d2"]
ATTRIBUTES = ("if git check-attr text eol -- %s %s | grep ': \\(set\\|lf\\|crlf\\)$'; then exit 1; "
              "fi" % (LIST, ALPHA + LIST))


def n5(box, case, listed=False):
    files, own, everywhere = N5[case]
    files = dict(files)
    if ".gitignore" in files:
        files[".gitignore"] = tree_ignore(box) + files[".gitignore"]
    step(box, files, listed=listed)
    if everywhere:
        ignored_everywhere(box, everywhere)
    write(box.tree, own)
    unseen(box)


@pytest.mark.parametrize("case", D1)
def test_n5_d1_a(box, case):  # noqa: F811
    n5(box, case)
    recipe(box, ATTRIBUTES)
    split(box, 0, 1)


def refused(said):
    """Both scripts read the commit's attribute on a list."""
    first, second = said.split("list exit 1\n")
    assert "git check-attr reads" in first and "git check-attr reads" in second, said
    assert second.endswith("tree exit 1\n"), said


@pytest.mark.parametrize("case", D1)
def test_n5_d1_b(real, case):
    n5(real, case, listed=True)
    scripts(real, "list", "tree")
    refused(same(real, 1).said)


def test_n5_d2a_a(box):  # noqa: F811
    n5(box, "d2a")
    recipe(box, ATTRIBUTES)
    split(box, 1, 0)


def test_n5_d2a_b(real):
    n5(real, "d2a", listed=True)
    scripts(real, "list", "tree")
    same(real, 0)


# ---- the row's "Why": the repository's own files, a mark, and the user's attributes -------------

def set_attribute(at):
    return "[ \"$(git check-attr text -- Makefile)\" = 'Makefile: text: set' ] || exit %d" % at


def info(box, name, text):
    path = box.path / ".git" / "info" / name
    path.parent.mkdir(exist_ok=True)
    with open(path, "a") as fh:
        fh.write(text)


def test_info_files_attributes(box):  # noqa: F811
    info(box, "attributes", "Makefile text\n")
    recipe(box, set_attribute(1))
    split(box, 0, 1)


def test_info_files_exclude(box):  # noqa: F811
    info(box, "exclude", "/hidden\n")
    write(box.tree, {"hidden": "in no commit\n"})
    unseen(box)
    recipe(box, "git check-ignore -q hidden")
    split(box, 0, 1)


def test_index_mark(box):  # noqa: F811
    step(box, {"f.txt": "the commit's\n"})
    git(box.tree, "update-index", "--skip-worktree", "f.txt")
    write(box.tree, {"f.txt": "edited\n"})
    unseen(box)
    recipe(box, "cat f.txt")
    was, now = split(box, 0, 0)
    assert (was.said, now.said) == ("edited\n", "the commit's\n")


@pytest.mark.parametrize("by", ["its setting", "its place"])
def test_global_attributes(box, by):  # noqa: F811
    at = box.tmp / "attributes"
    if by == "its setting":
        user_config("core", "attributesFile", at)
    else:
        at = Path(os.environ["HOME"]) / ".config" / "git" / "attributes"
        at.parent.mkdir(parents=True)
    at.write_text("Makefile text\n")
    recipe(box, set_attribute(1))
    split(box, 0, 1)


# ---- mr4-gate, N1 to N3: what check-affected selects, and whether it runs it --------------------

AFFECTED = "%s -B %s/scripts/check-affected" % (PY, TOP)


def selecting(box):
    """main holds three components; the branch changes `commons`, which `runner` depends on."""
    files = {"components.tsv": "commons\tone\tx\nrunner\ttwo\ty\nrelay\tthree\tz\n",
             "depends.tsv": "commons\nrunner\tcommons\nrelay\n",
             ".gitignore": tree_ignore(box, "cache.txt")}
    for name, prefix in (("commons", "one"), ("runner", "two"), ("relay", "three")):
        files[prefix + "/Makefile"] = "check:\n\t@echo ran %s\n\t@test ! -e broken\n" % name
    step(box, files)
    git(box.path, "merge", "-q", "--ff-only", "work")
    step(box, {"one/a": "a\n"})


def ran(got):
    return [ln[4:] for ln in got.said.splitlines() if ln.startswith("ran ")]


def no_run(box):
    """The caller's `MAKEFLAGS=n` alone: make prints the recipe, runs nothing and exits 0."""
    before = box.count()
    p = subprocess.run(["make", "check"], cwd=box.tree, env={**land.bare_env(), "MAKEFLAGS": "n"},
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert p.returncode == 0 and box.count() == before and not (box.out / "own").exists()


def test_mr4_n1_n2_n3_makeflags(box):  # noqa: F811
    """N1 splits no more: `land.DROPPED` holds the name, so the job in place runs the recipe."""
    selecting(box)
    recipe(box, AFFECTED + " --run")
    no_run(box)
    was, now = split(box, 0, 0, {"MAKEFLAGS": "n"})
    assert ran(was) == ran(now) == ["commons", "runner"] and "MAKEFLAGS" in land.DROPPED


def test_mr4_n1_makeflags_b(box):  # noqa: F811
    """A broken component is red under a caller's `MAKEFLAGS=n`, as in a clean clone."""
    selecting(box)
    step(box, {"two/broken": "x\n"})
    recipe(box, AFFECTED + " --run")
    no_run(box)
    assert ran(same(box, 2, {"MAKEFLAGS": "n"})) == ["commons", "runner"]


def test_mr4_n1_n2_n3_gitignore(box):  # noqa: F811
    """N2: the worktree's edit of the root `.gitignore` shows a file that the commit's hides, and
    its component is selected."""
    selecting(box)
    write(box.tree, {"three/cache.txt": "in no commit\n"})
    unseen(box)
    write(box.tree, {".gitignore": ".claude/worktrees/\n"})
    recipe(box, AFFECTED)
    was, now = split(box, 0, 0)
    assert was.said.split() == ["commons", "runner", "relay", "root"]
    assert now.said.split() == ["commons", "runner"]


def test_mr4_n1_n2_n3_marked(box):  # noqa: F811
    """N3: a marked edit of `depends.tsv` takes a component out of the selection, unseen."""
    selecting(box)
    git(box.tree, "update-index", "--assume-unchanged", "depends.tsv")
    write(box.tree, {"depends.tsv": "commons\nrunner\nrelay\n"})
    unseen(box)
    recipe(box, AFFECTED)
    was, now = split(box, 0, 0)
    assert (was.said.split(), now.said.split()) == (["commons"], ["commons", "runner"])


# ---- the refuter's F15: an intent-to-add entry, and the repository's own configuration ----------

def test_r2n1_intent_to_add_a(box):  # noqa: F811
    write(box.tree, {"plugins/alpha/CLAUDE.md": "in no commit\n"})
    git(box.tree, "add", "-N", "plugins/alpha/CLAUDE.md")
    write(box.tree, {"list": "plugins/alpha/CLAUDE.md\n"})
    git(box.tree, "add", "list")
    git(box.tree, "commit", "-qm", "work: the list by its path", "--", "list")
    recipe(box, "git ls-files --cached -- plugins | diff list -")
    split(box, 0, 1)


def test_r2n1_intent_to_add_b(real):
    write(real.tree, {"docs/CLAUDE.md": "in no commit\n"})
    git(real.tree, "add", "-N", "docs/CLAUDE.md")
    assert generator(real.tree).returncode == 0
    git(real.tree, "commit", "-qm", "work: the list by its path", "--", LIST)
    assert git(real.tree, "ls-tree", "HEAD", "docs") == ""
    scripts(real, "list")
    assert "is not current" in same(real, 1).said


def attr_tree(box, listed=False):
    """`attr.tree` names a commit that lacks the branch's attributes."""
    step(box, {".gitattributes": LIST + " text\n"}, listed=listed)
    git(box.path, "config", "attr.tree", box.main())


def no_symlinks(box, listed=False):
    """With `core.symlinks` false git writes a tracked link as a plain file, and says nothing."""
    git(box.path, "config", "core.symlinks", "false")
    step(box, {"plugins/alpha/f": "f\n"}, links={"lnk": "plugins"}, listed=listed)
    assert (box.tree / "lnk").is_file() and not (box.tree / "lnk").is_symlink()


def test_config_file_attr_tree_a(box):  # noqa: F811
    attr_tree(box)
    unseen(box)
    recipe(box, ATTRIBUTES)
    split(box, 0, 1)


def test_config_file_attr_tree_b(real):
    attr_tree(real, listed=True)
    unseen(real)
    scripts(real, "list", "tree")
    refused(same(real, 1).said)


def test_config_file_symlinks_a(box):  # noqa: F811
    no_symlinks(box)
    unseen(box)
    recipe(box, "[ ! -L lnk ] || exit 2")
    split(box, 0, 2)


def test_config_file_symlinks_b(real):
    no_symlinks(real, listed=True)
    unseen(real)
    scripts(real, "list")
    assert "'lnk'" in same(real, 2).said
