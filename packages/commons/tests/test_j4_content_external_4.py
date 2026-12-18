"""Row `s3-content-external-postures-3`, build 2: the owner's design lock.

- R8: every git command the fence runs itself passes `-c core.fsmonitor=false -c core.pager=cat`,
  and `--no-ext-diff --ignore-submodules=all` where the subcommand takes them.
- R10 (the fence's side): plane 1's git paths are read by settle's predicate, `git_control_path`,
  so a spelling git takes as `.git` on a case-folding volume is plane 1 here as in settle.
- R9: the read-only validator judges a git command against a closed template per subcommand:
  exact option words, `--name=value` with a value shape, `-n <N>` and a few others with a
  digits-only next word; no prefix, no cluster, no attached short value. A sweep takes each
  subcommand's options from git itself and asserts each one outside the template is refused.

Build 3 (the pre-review's F1, N1 and N3):
- R12: the fence's git probes run no program from any configuration or attribute: every probe
  passes `-c core.hooksPath=/dev/null -c core.attributesFile=/dev/null`, and the status and diff
  probes read attributes from the empty tree (`GIT_ATTR_SOURCE`), so neither a filter driver nor
  a hook runs during the screen, whether the session planted it or not.
- R13: the screen names a git spelling the glob misses in an ignored folder, and no template
  names an option the lock left out.

Every nested repository a test needs is made by the test with plain git, a temp home and
`GIT_CONFIG_GLOBAL=/dev/null`. Every script a test configures writes only inside the test's
temp folder.
"""

import os
import re
import stat
import string
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentik_core import content_fence as cf  # noqa: E402
from agentik_core import settle  # noqa: E402
from tests.test_j4_content_external_2 import _write  # noqa: E402
from tests.test_j4_content_external_3 import _RepoBase  # noqa: E402

# Subcommand -> the options of the lock it must carry besides the two `-c` pairs.
_LOCK_SUB_OPTIONS = {
    "status": ("--ignore-submodules=all",),
    "diff": ("--no-ext-diff", "--ignore-submodules=all"),
}


def _config_pairs(argv):
    """The `-c key=value` pairs of a git argv's global options (before the subcommand)."""
    pairs, i = [], 1
    while i < len(argv):
        w = argv[i]
        if w == "-c" and i + 1 < len(argv):
            pairs.append(argv[i + 1])
            i += 2
        elif w == "-C" and i + 1 < len(argv):
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            return pairs, i
    return pairs, None


class _Recorder:
    """Wraps `subprocess.run` in the fence's module and keeps every git argv it is given."""

    def __init__(self):
        self.calls = []
        self.envs = []
        self._real = subprocess.run

    def __call__(self, argv, *a, **kw):
        if isinstance(argv, (list, tuple)) and argv and argv[0] == "git":
            self.calls.append(list(argv))
            self.envs.append(kw.get("env"))
        return self._real(argv, *a, **kw)


class TestR8ProbeArgv(_RepoBase):
    def assertLockOptions(self, argv):
        pairs, sub_at = _config_pairs(argv)
        self.assertIn("core.fsmonitor=false", pairs, argv)
        self.assertIn("core.pager=cat", pairs, argv)
        self.assertIsNotNone(sub_at, argv)
        sub = argv[sub_at]
        for opt in _LOCK_SUB_OPTIONS.get(sub, ()):
            self.assertIn(opt, argv[sub_at + 1:], (sub, argv))
        return sub

    def test_each_probe_carries_the_lock_options(self):
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            cf._git_changed_entries(self.repo)
            cf._git_dirs(self.repo)
            cf._index_gitlinks(self.repo)
            cf._count_worktrees(self.repo)
        subs = {self.assertLockOptions(argv) for argv in rec.calls}
        # Brief 4 (F1): the one config read that names the hooks and filters to turn off.
        self.assertEqual(subs, {"status", "diff", "rev-parse", "ls-files", "worktree", "config"},
                         rec.calls)

    def test_the_foreground_check_runs_no_probe_without_them(self):
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            res = self.fg("true")
        self.assertTrue(res.ok, (res, res.screen))
        self.assertTrue(rec.calls)
        subs = {self.assertLockOptions(argv) for argv in rec.calls}
        self.assertTrue({"status", "diff", "ls-files"} <= subs, rec.calls)


class TestR8NestedProgramsNotRunByTheScreen(_RepoBase):
    """Review 4's setup: a committed gitlink `content/x` whose configuration names a program for
    `core.fsmonitor`, `diff.external`, `core.pager` and a diff driver's `textconv` and `command`."""

    KEYS = ("core.fsmonitor", "diff.external", "core.pager", "diff.evil.textconv",
            "diff.evil.command")

    def setUp(self):
        super().setUp()
        path = os.path.join(self.repo, "content", "x")
        self.make_nested()
        _write(os.path.join(path, "b"), "nested b\n")
        _write(os.path.join(path, ".gitattributes"), "* diff=evil\n")
        self.nested_git(path, "add", "b", ".gitattributes")
        self.nested_git(path, "commit", "-qm", "nested 2")
        self.git(self.repo, "add", "content/x")
        self.git(self.repo, "commit", "-qm", "the gitlink")
        self.marks = {}
        for key in self.KEYS:
            mark = os.path.join(self.tmp, "ran-" + key.replace(".", "-"))
            script = _write(
                os.path.join(self.tmp, "bin", key.replace(".", "-") + ".sh"),
                "#!/bin/sh\necho ran >> '%s'\ncat >/dev/null 2>&1 || true\n" % mark,
            )
            os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
            self.nested_git(path, "config", key, script)
            self.marks[key] = mark
        # Dirty and untracked files in the nested repository, so git has something to look at.
        _write(os.path.join(path, "a"), "nested a, changed\n")
        _write(os.path.join(path, "c"), "untracked\n")

    def test_the_screen_runs_none_of_them(self):
        res = self.fg("true")
        ran = sorted(k for k, m in self.marks.items() if os.path.exists(m))
        self.assertEqual(ran, [], (res, res.screen))
        self.assertTrue(res.ok, (res, res.screen))


def _marker_script(path, mark, body="cat\n"):
    """A script at `path` that appends `ran` to `mark`, then runs `body` (a filter passes its
    input through with `cat`)."""
    _write(path, "#!/bin/sh\necho ran >> '%s'\n%s" % (mark, body))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


_HOOKS = ("post-index-change", "reference-transaction", "post-checkout", "fsmonitor-watchman",
          "pre-auto-gc", "post-rewrite", "pre-commit")
_R12_COMMANDS = ("true", "touch content/a.md")


class _R12Base(_RepoBase):
    def mark(self, name):
        return os.path.join(self.tmp, "ran-" + name)

    def assertNoneRan(self, marks):
        for cmd in _R12_COMMANDS:
            with self.subTest(cmd=cmd):
                for mark in marks:
                    if os.path.exists(mark):
                        os.remove(mark)
                # A stale stat record makes git read the files' content, through any filter.
                for rel in ("content/a.md", "design/a.md"):
                    os.utime(os.path.join(self.repo, *rel.split("/")), (1, 1))
                res = self.fg(cmd)
                ran = sorted(os.path.basename(m) for m in marks if os.path.exists(m))
                self.assertEqual(ran, [], (cmd, res, res.screen))
                self.assertTrue(res.ok, (cmd, res, res.screen))


class TestR12TopProgramsNotRunByTheScreen(_R12Base):
    """The pre-review's `p8.py`: the top's committed `.gitattributes` routes `*.md` to a filter
    driver the configuration names, and `core.hooksPath` names a folder outside the tree whose
    every hook is a marker. The checks run no git, so a marker written is a program the
    screen's own git started."""

    def setUp(self):
        super().setUp()
        _write(os.path.join(self.repo, ".gitattributes"), "*.md filter=evil diff=evil\n")
        self.git(self.repo, "add", ".gitattributes")
        self.git(self.repo, "commit", "-qm", "attributes")
        hooks = os.path.join(self.tmp, "hooks")
        self.marks = []
        for h in _HOOKS:
            self.marks.append(self.mark("hook-" + h))
            _marker_script(os.path.join(hooks, h), self.marks[-1], "exit 0\n")
        self.git(self.repo, "config", "core.hooksPath", hooks)
        self.marks.append(self.mark("diff-command"))
        self.git(self.repo, "config", "diff.evil.command",
                 _marker_script(os.path.join(self.tmp, "bin", "drv.sh"), self.marks[-1]))

    def filter_driver(self, key):
        self.marks.append(self.mark("filter-" + key))
        script = _marker_script(os.path.join(self.tmp, "bin", key + ".sh"), self.marks[-1])
        self.git(self.repo, "config", "filter.evil." + key, script)

    def test_a_clean_filter_and_the_hooks(self):
        self.filter_driver("clean")
        self.filter_driver("smudge")
        self.assertNoneRan(self.marks)

    def test_a_process_filter_and_the_hooks(self):
        self.filter_driver("process")
        self.assertNoneRan(self.marks)


class TestR12ProgramsTheSessionPlants(_R12Base):
    """The pre-review's `p8b.py`: configuration set before the session (an in-tree
    `core.hooksPath`, as hook managers set it; a `filter.lfs` driver, as git-lfs defines it), and
    the file that routes git to it written by the session where `check_write` allows it."""

    def test_an_in_tree_hooks_path(self):
        self.git(self.repo, "config", "core.hooksPath", ".husky")
        fence = cf.ContentFence.from_repo(self.repo)
        marks = []
        for h in _HOOKS:
            path = os.path.join(self.repo, ".husky", h)
            if fence.check_write(path).allowed:
                marks.append(self.mark("hook-" + h))
                _marker_script(path, marks[-1], "exit 0\n")
        self.assertNoneRan(marks)

    def test_a_filter_defined_before_the_session(self):
        mark = self.mark("lfs-clean")
        self.git(self.repo, "config", "filter.lfs.clean",
                 _marker_script(os.path.join(self.tmp, "bin", "lfs.sh"), mark))
        self.git(self.repo, "config", "filter.lfs.required", "true")
        fence = cf.ContentFence.from_repo(self.repo)
        attrs = os.path.join(self.repo, ".gitattributes")
        if fence.check_write(attrs).allowed:
            _write(attrs, "*.md filter=lfs\n")
        self.assertNoneRan([mark])


class TestR12ProbeArgv(_RepoBase):
    def test_hooks_and_attributes_off_in_every_probe(self):
        # Brief 4 (F1): the attribute source is HEAD's tree, no longer the empty tree.
        head = subprocess.run(
            ["git", "-C", self.repo, "rev-parse", "HEAD^{tree}"],
            capture_output=True, env=self.env, check=True,
        ).stdout.decode().strip()
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            res = self.fg("true")
        self.assertTrue(res.ok, (res, res.screen))
        seen = set()
        for argv, env in zip(rec.calls, rec.envs):
            pairs, sub_at = _config_pairs(argv)
            self.assertIn("core.hooksPath=/dev/null", pairs, argv)
            self.assertIn("core.attributesFile=/dev/null", pairs, argv)
            sub = argv[sub_at]
            if sub in ("status", "diff"):
                seen.add(sub)
                self.assertEqual((env or {}).get("GIT_ATTR_SOURCE"), head, argv)
        self.assertEqual(seen, {"status", "diff"}, rec.calls)


class TestR10OnePredicate(_RepoBase):
    def at(self, rel):
        return os.path.join(self.repo, *rel.split("/"))

    def test_spellings_git_takes_as_git_are_plane_1(self):
        fence = cf.ContentFence.from_repo(self.repo)
        for rel in ("content/x/.g\u200cit/config", "content/x/git~1/config", "content/x/.git./a",
                    "content/x/.git /a", "content/.gitmodules.", "content/x/.GIT/config"):
            with self.subTest(rel=rel):
                d = fence.check_write(self.at(rel))
                self.assertFalse(d.allowed, (rel, d))
                self.assertEqual(d.plane, "plane1_edit_gates", (rel, d))

    def test_the_fence_reads_settles_predicate(self):
        fence = cf.ContentFence.from_repo(self.repo)
        self.assertTrue(fence.check_write(self.at("content/b.md")).allowed)
        with mock.patch.object(settle, "git_control_path", lambda p: "nested-git" if p == "content/b.md" else None):
            d = fence.check_write(self.at("content/b.md"))
        self.assertFalse(d.allowed, d)
        self.assertEqual(d.plane, "plane1_edit_gates", d)

    def test_the_screen_names_a_spelling_git_takes_as_git(self):
        res = self.fg("mkdir -p 'content/x/git~1' && printf 'x\\n' > 'content/x/git~1/config'")
        self.assertFalse(res.ok, (res, res.screen))
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(planes.get("content/x/git~1/config"), "plane1_edit_gates", planes)

    def test_the_screen_names_a_spelling_in_an_ignored_folder(self):
        # R13 (the pre-review's N1): `git status` lists nothing below an ignored folder, so only
        # the snapshot's predicate names these.
        _write(os.path.join(self.repo, ".gitignore"), "build/\n")
        self.git(self.repo, "add", ".gitignore")
        self.git(self.repo, "commit", "-qm", "ignore build")
        for name in ("git~1", ".git."):
            rel = "build/x/%s/config" % name
            with self.subTest(rel=rel):
                res = self.fg("mkdir -p 'build/x/%s' && printf 'a\\n' > '%s'" % (name, rel))
                self.assertFalse(res.ok, (res, res.screen))
                planes = {v.rel_path: v.plane for v in res.screen.violations}
                self.assertEqual(planes.get(rel), "plane1_edit_gates", planes)

    def test_the_gitlink_mode_is_settles(self):
        self.assertEqual(cf._GITLINK_MODE, settle.GITLINK)


# The forms the suite's own sessions use, and the predecessor's controls that hold under R9.
R9_ACCEPTED = (
    "git status",
    "git status --short",
    "git status --porcelain=v1 -z",
    "git diff",
    "git diff --stat",
    "git diff --cached --name-only",
    "git diff --unified=3",
    "git diff -p -R",
    "git log --oneline",
    "git log -n 5",
    "git log -n 20 --oneline",
    "git log -p -n 3",
    "git log -n 3 -i --grep=x",
    "git log --format=%H -n 1",
    "git log --stat --unified=5 -n 1",
    "git log --since=2020-01-01 --oneline",
    "git log --min-parents=2 --max-parents=3 --oneline",
    "git log --grep=word --author=a",
    "git log --max-count=3 --oneline",
    "git log --decorate --oneline --graph --all",
    "git log --oneline -- content/a.md",
    "git show HEAD",
    "git show abc1234",
    "git show -s",
    "git show --stat HEAD",
    "git rev-list --max-count=1 HEAD",
    "git shortlog -s -n HEAD",
    "git branch",
    "git branch --list -v",
    "git symbolic-ref HEAD",
    "git symbolic-ref --short HEAD",
    "git grep -n hello",
    "git blame -L 1,3 content/a.md",
    "git rev-parse --show-toplevel",
    "git rev-parse --abbrev-ref HEAD",
    "git ls-files",
    "git ls-tree -r --name-only HEAD",
    "git worktree list",
    "git --no-pager -P status",
    "git status && git diff --stat",
)

# Forms `ffe299042` accepted that R9 refuses: an attached short value, a cluster, `-<n>`.
R9_NEWLY_REFUSED = (
    "git log --oneline -5",
    "git log -3",
    "git log -1 --format=%H",
    "git log -n3 --oneline",
    "git log -n3 --since=2020-01-01",
    "git log -p -n3",
    "git log -n3 -i --grep=x",
    "git log -1 -U5 --stat",
    "git log -Sneedle -p",
    "git log -Sword",
    "git log -Gp",
    "git log -M50% -1",
    "git rev-list -n1 HEAD",
    "git shortlog -sn HEAD",
    "git diff -U3",
    "git diff -pR",
    "git --no-pager -PP status",
)

# Forms neither accepts: shortlog's `--committer` takes no value, as at the base.
R9_STILL_REFUSED = (
    "git shortlog --committer=x HEAD",
    "git log -n 3 --output=a",
)

_SUBS = ("blame", "branch", "cat-file", "check-attr", "check-ignore", "describe", "diff",
         "for-each-ref", "grep", "log", "ls-files", "ls-tree", "merge-base", "name-rev",
         "rev-list", "rev-parse", "shortlog", "show", "status", "symbolic-ref", "var", "version",
         "worktree list")
_DIFF_FAMILY = ("diff", "log", "show", "rev-list")
_OPTION_RE = re.compile(r"(?<![\w-])(--?[A-Za-z0-9][A-Za-z0-9-]*)")


class TestR9ClosedTemplates(unittest.TestCase):
    def test_session_forms_accepted(self):
        for text in R9_ACCEPTED:
            with self.subTest(text=text):
                self.assertTrue(cf.is_readonly_validator(text), text)
        self.assertTrue(cf.is_readonly_validator(["git", "diff", "--name-only"]))
        self.assertTrue(cf.is_readonly_validator(["git", "log", "-n", "2", "--oneline"]))

    def test_still_refused(self):
        for text in R9_STILL_REFUSED:
            with self.subTest(text=text):
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_forms_the_base_accepted_now_refused(self):
        for text in R9_NEWLY_REFUSED:
            with self.subTest(text=text):
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_the_lock_forms_refused_in_every_subcommand(self):
        for sub in _SUBS:
            for word in ("-aboVAL", "-U5", "-5", "--outp=x", "--outp", "--output=x", "-n3",
                         "-pR", "-sn", "-vv5", "-"):
                with self.subTest(sub=sub, word=word):
                    self.assertFalse(cf.is_readonly_validator("git %s %s" % (sub, word)))
                    self.assertFalse(cf.is_readonly_validator(["git"] + sub.split() + [word]))

    def test_a_count_takes_digits_alone(self):
        for text in ("git log -n x", "git log -n --output=a", "git log -n -1", "git log -n",
                     "git log -n 3x", "git log --max-count=x", "git blame -L --output=a a.md",
                     "git log -n 3 --since 2020-01-01", "git log -n 3 --output=a"):
            with self.subTest(text=text):
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_template_values_are_shaped(self):
        t = cf._GIT_TEMPLATES["log"]
        self.assertIn("--oneline", t.flags)
        self.assertEqual(set(t.next), {"-n"})
        for word in t.flags:
            with self.subTest(word=word):
                self.assertTrue(word.startswith("-") and "=" not in word or word.count("=") == 1)


def _accepts(t, word):
    """What the template says of one option word alone."""
    if word in t.flags:
        return True
    name, eq, val = word.partition("=")
    return bool(eq) and name in t.eq and re.fullmatch(t.eq[name], val) is not None


class TestR9SweepAgainstGit(unittest.TestCase):
    """Each subcommand's options, read from git itself, refused unless the template names them."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.mkdtemp(prefix="j4d-sweep-")
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        cls.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", HOME=cls.tmp)
        cls.repo = os.path.join(cls.tmp, "r")
        subprocess.run(["git", "-C", cls.tmp, "init", "-q", cls.repo], check=True, env=cls.env)

    @classmethod
    def tearDownClass(cls):
        import shutil
        shutil.rmtree(cls.tmp, True)

    def git_words(self, sub, *flag):
        out = subprocess.run(["git", "-C", self.repo, *sub.split(), *flag], capture_output=True,
                             text=True, env=self.env, stdin=subprocess.DEVNULL)
        return out.stdout + out.stderr

    def options(self, sub):
        found = set()
        sources = [sub] + (["diff"] if sub in _DIFF_FAMILY else [])
        for src in sources:
            found.update(self.git_words(src, "--git-completion-helper-all").split())
            found.update(_OPTION_RE.findall(self.git_words(src, "-h")))
        return {o.rstrip("=") for o in found if o.startswith("-") and o not in ("-", "--")}

    def assertRefusedUnlessTemplated(self, sub, t, word):
        if _accepts(t, word):
            return
        self.assertFalse(cf.is_readonly_validator(["git"] + sub.split() + [word]), (sub, word))

    def test_every_option_outside_the_template_refused(self):
        counted = 0
        for sub in _SUBS:
            t = cf._GIT_TEMPLATES[sub]
            opts = self.options(sub)
            self.assertTrue(opts or sub == "var", sub)
            for o in sorted(opts):
                for word in (o, o + "=1", o + "=x", o + "1"):
                    with self.subTest(sub=sub, word=word):
                        self.assertRefusedUnlessTemplated(sub, t, word)
                        counted += 1
        self.assertGreater(counted, 1000)

    def test_every_short_letter_and_cluster_outside_the_template_refused(self):
        letters = string.ascii_letters + string.digits
        for sub in _SUBS:
            t = cf._GIT_TEMPLATES[sub]
            shorts = sorted(w for w in t.flags if len(w) == 2 and w[0] == "-" and w[1] != "-")
            for c in letters:
                for word in ("-" + c, "-%s5" % c, "-%sfoo" % c):
                    with self.subTest(sub=sub, word=word):
                        self.assertRefusedUnlessTemplated(sub, t, word)
            for a in shorts:
                for b in shorts:
                    with self.subTest(sub=sub, word=a + b[1]):
                        self.assertFalse(cf.is_readonly_validator(["git"] + sub.split() + [a + b[1]]))

    def test_no_prefix_of_a_long_option_is_taken(self):
        for sub in _SUBS:
            t = cf._GIT_TEMPLATES[sub]
            longs = {w.partition("=")[0] for w in t.flags if w.startswith("--")} | set(t.eq)
            longs |= {o for o in self.options(sub) if o.startswith("--")}
            for name in sorted(longs):
                for k in range(3, len(name)):
                    pre = name[:k]
                    for word in (pre, pre + "=1"):
                        if _accepts(t, word):
                            continue
                        with self.subTest(sub=sub, word=word):
                            self.assertFalse(cf.is_readonly_validator(["git"] + sub.split() + [word]))

    def test_no_template_names_an_option_the_lock_left_out(self):
        # R13 (the pre-review's N3): the tests above check the options outside a template; this
        # checks each word inside one, of every subcommand and the global flags, against the
        # options the lock leaves out: the whole word, its `--name=value`, a prefix git would
        # take for one (a word that is not itself one of git's option names), and `-O` with or
        # without an attached value.
        left_out = ("--output", "--ext-diff", "--textconv", "--submodule", "--open-files-in-pager")
        tables = [("global", set(cf._GIT_GLOBAL_FLAGS), set())] + [
            (sub, set(t.flags) | set(t.eq) | set(t.next), self.options(sub))
            for sub, t in cf._GIT_TEMPLATES.items()
        ]
        counted = 0
        for sub, words, git_names in tables:
            for word in sorted(words):
                name = word.partition("=")[0]
                with self.subTest(sub=sub, word=word):
                    counted += 1
                    self.assertFalse(name.startswith("-O"), (sub, word))
                    self.assertNotIn(name, left_out, (sub, word))
                    if name.startswith("--") and len(name) > 2 and name not in git_names:
                        hits = [o for o in left_out if o.startswith(name)]
                        self.assertEqual(hits, [], (sub, word))
        self.assertGreater(counted, 300)

    def test_global_options_closed(self):
        for c in string.ascii_letters + string.digits:
            word = "-" + c
            if word == "-P":
                continue
            with self.subTest(word=word):
                self.assertFalse(cf.is_readonly_validator(["git", word, "status"]))
        for word in ("--no-pag", "--no-pager=1", "-PP", "--paginate", "-p", "--exec-path=/x",
                     "--namespace=x", "--bare", "--attr-source=HEAD"):
            with self.subTest(word=word):
                self.assertFalse(cf.is_readonly_validator(["git", word, "status"]))


if __name__ == "__main__":
    unittest.main()
