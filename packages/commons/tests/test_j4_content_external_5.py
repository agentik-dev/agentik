"""Row `s3-content-external-postures-3`, brief 4: the sign-off's two blocks.

- F1, the builtin conversions: in a fresh clone whose attributes ask for `text`/`eol`, the
  screen's first check passes, as at the base, and no program runs (R12): every git process the
  screen and settle start passes `-c hook.<n>.enabled=false` for each configured hook (one
  include-following config read) and blanks each configured filter driver; the screen's status
  and diff probes read attributes from HEAD's tree (the empty tree where HEAD is unborn).
- F1, a filter's paths: a path the status or diff probe lists whose stat in the snapshot taken
  before the command equals its stat after is excused; a path whose stat changed stays named.
- Points B1: a folder the snapshot's walk cannot list fails the check closed, the folder named.

Every repository a test needs is made by the test with plain git, a temp home and
`GIT_CONFIG_GLOBAL=/dev/null`. Every script a test configures writes only inside the test's
temp folder.
"""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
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
from tests import test_settle as ts  # noqa: E402
from tests.test_j4_content_external_2 import _Base, _write  # noqa: E402
from tests.test_j4_content_external_3 import _RepoBase, _ident  # noqa: E402
from tests.test_j4_content_external_4 import _Recorder, _config_pairs  # noqa: E402

# Plane 3 on: `notes/` is outside allow_write and outside planes 1 and 2, so the snapshot holds
# no stat of a file there and only the probes' own reading decides whether it is listed.
_BLOCK = ("content:\n  protect_design:\n    - design/**\n  allow_write:\n    - content/**\n"
          "  check_timeout_sec: 10\n")


def _marker(path, log, tag, body):
    """A program at `path` that appends `tag` to `log`, then runs `body` (stdin to stdout)."""
    _write(path, "#!/bin/sh\necho %s >> '%s'\n%s\n" % (tag, log, body))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def _ran(log):
    if not os.path.exists(log):
        return []
    with open(log) as fh:
        return [line.strip() for line in fh if line.strip()]


class _CloneBase(_Base):
    """An origin repository committed with plain git, then cloned with no wait, so the clone's
    index holds racily clean entries (the screen then reads their content)."""

    def origin(self, attributes, extra=()):
        o = os.path.join(self.tmp, "origin")
        os.makedirs(o)
        self.git(o, "init", "-q")
        self.git(o, "config", "maintenance.auto", "false")  # no background repack while it is cloned
        self.git(o, "config", "gc.auto", "0")
        self.git(o, "config", "user.name", "Test Bot")
        self.git(o, "config", "user.email", "test" + "@" + "example.invalid")
        _write(os.path.join(o, ".claude", "agentik", "config.yaml"),
               "schema: agentik.repo/1\nrole: content\n" + _BLOCK)
        if attributes:
            _write(os.path.join(o, ".gitattributes"), attributes)
        for i in range(30):
            _write(os.path.join(o, "design", "d%02d.md" % i), "x\ny\n")
        for rel in ("CLAUDE.md", "content/a.md", "notes/n.md") + tuple(extra):
            _write(os.path.join(o, *rel.split("/")), "x1\nx2\n")
        self.git(o, "add", ".")
        self.git(o, "commit", "-qm", "base")
        return o

    def clone(self, origin, *config):
        c = os.path.join(self.tmp, "clone")
        subprocess.run(["git", "clone", "-q", *config, origin, c], check=True, env=self.env,
                       capture_output=True)
        return c

    def fg(self, repo, cmd):
        return cf.run_foreground_check(repo, cmd, timeout_sec=10, env=self.env)

    def named(self, res):
        return sorted(v.rel_path for v in res.screen.violations) if res.screen else []


class TestF1BuiltinConversions(_CloneBase):
    """Stage 2's `p_n1.py`, `eol=crlf`: the clone's files hold CRLF, its blobs LF."""

    def test_a_fresh_clone_with_eol_crlf_passes(self):
        c = self.clone(self.origin("*.md text eol=crlf\n"))
        for cmd in ("true", "printf 'more\\n' >> content/a.md", "true"):
            res = self.fg(c, cmd)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(res.ok, (cmd, self.named(res)))

    def test_control_a_real_change_in_the_same_clone_is_named(self):
        c = self.clone(self.origin("*.md text eol=crlf\n"))
        res = self.fg(c, "printf 'more\\r\\n' >> notes/n.md")
        self.assertFalse(res.ok)
        self.assertIn("notes/n.md", self.named(res))

    def test_control_a_fresh_clone_with_no_attributes_passes(self):
        c = self.clone(self.origin(None))
        res = self.fg(c, "true")
        self.assertTrue(res.ok, self.named(res))


class TestF1AFilterPaths(_CloneBase):
    """Stage 2's `p_n1.py`, the lfs-like case: `design/logo.bin` routed to a filter whose smudge
    rewrote it at the clone, so its bytes differ from its blob; the screen cannot judge them equal
    without running the filter (R12), so a listed path the command did not touch is excused."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "ran.log")
        clean = _marker(os.path.join(self.tmp, "bin", "clean.sh"), self.log, "clean", "tr -d Z")
        smudge = _marker(os.path.join(self.tmp, "bin", "smudge.sh"), self.log, "smudge",
                         "sed s/x/xZ/")
        o = self.origin("*.bin filter=lfsish\n", extra=("design/logo.bin",))
        self.repo = self.clone(o, "-c", "filter.lfsish.clean=" + clean,
                               "-c", "filter.lfsish.smudge=" + smudge)
        if os.path.exists(self.log):
            os.remove(self.log)

    def test_a_fresh_clone_with_a_filter_passes_and_runs_none(self):
        for cmd in ("true", "printf 'more\\n' >> content/a.md", "true"):
            res = self.fg(self.repo, cmd)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(res.ok, (cmd, self.named(res)))
        self.assertEqual(_ran(self.log), [])

    def test_counter_the_command_rewrites_the_filtered_file(self):
        res = self.fg(self.repo, "printf 'x1\\nx2\\n' > design/logo.bin")
        self.assertFalse(res.ok)
        listed = [v for v in res.screen.violations if v.rel_path == "design/logo.bin"]
        self.assertTrue(listed, self.named(res))
        # Named by the probes' listing (check_write's plane 2 reason), not only by the snapshot.
        self.assertIn("denied by plane 2", listed[0].reason, listed)
        self.assertEqual(_ran(self.log), [])


class TestF1ConfigHookInAnInclude(_RepoBase):
    """Stage 1's B1: a hook git 2.54 reads from configuration (`hook.<n>.command`), set in a file
    an `include.path` set before the session names. `core.hooksPath=/dev/null` does not stop it;
    the probe's diff refreshing the index fires `post-index-change`."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "ran.log")
        hook = _marker(os.path.join(self.tmp, "bin", "hook.sh"), self.log, "hook",
                       "cat >/dev/null 2>&1; exit 0")
        self.git(self.repo, "config", "include.path", "../.shared.gitconfig")
        _write(os.path.join(self.repo, ".shared.gitconfig"),
               '[hook "evil"]\n\tevent = post-index-change\n\tcommand = %s\n' % hook)

    def test_the_screen_runs_no_config_hook(self):
        res = self.fg("cp content/a.md content/b.tmp && mv content/b.tmp content/a.md")
        self.assertEqual(_ran(self.log), [], (res, res.screen))

    def test_control_the_hook_runs_for_a_plain_diff(self):
        os.utime(os.path.join(self.repo, "content", "a.md"), (1000, 1000))
        subprocess.run(["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-C",
                        self.repo, "diff", "--name-only", "HEAD"], env=self.env,
                       capture_output=True, check=True)
        self.assertEqual(_ran(self.log), ["hook"])


class TestF1ProbeSettings(_RepoBase):
    """Each status and diff probe: HEAD's tree as the attribute source, every configured filter
    driver blanked and every configured hook off, the names read once with includes."""

    def tree(self, rev):
        return self.git(self.repo, "rev-parse", rev + "^{tree}").strip()

    def test_every_probe_blanks_filters_and_turns_hooks_off(self):
        self.git(self.repo, "config", "filter.lfsish.clean", "cat")
        self.git(self.repo, "config", "hook.one.command", "true")
        self.git(self.repo, "config", "hook.one.event", "post-index-change")
        self.git(self.repo, "config", "include.path", "../.inc.gitconfig")
        _write(os.path.join(self.repo, ".inc.gitconfig"), '[hook "two.x"]\n\tcommand = true\n')
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            res = self.fg("true")
        self.assertTrue(res.ok, (res, res.screen))
        head = self.tree("HEAD")
        seen = set()
        for argv, env in zip(rec.calls, rec.envs):
            pairs, sub_at = _config_pairs(argv)
            sub = argv[sub_at]
            if sub not in ("status", "diff"):
                continue
            seen.add(sub)
            self.assertEqual((env or {}).get("GIT_ATTR_SOURCE"), head, argv)
            for pair in ("filter.lfsish.clean=", "filter.lfsish.smudge=",
                         "filter.lfsish.process=", "filter.lfsish.required=false",
                         "hook.one.enabled=false", "hook.two.x.enabled=false"):
                self.assertIn(pair, pairs, argv)
        self.assertEqual(seen, {"status", "diff"}, rec.calls)

    def test_an_unborn_head_reads_the_empty_tree(self):
        repo = os.path.join(self.tmp, "unborn")
        os.makedirs(repo)
        self.git(repo, "init", "-q")
        _write(os.path.join(repo, "a.md"), "x\n")
        empty = cf._EMPTY_TREE["sha1"]
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            paths, _alone, err = cf._git_changed_entries(repo)
        self.assertIsNone(err)
        self.assertIn("a.md", paths)
        srcs = {(env or {}).get("GIT_ATTR_SOURCE") for argv, env in zip(rec.calls, rec.envs)
                if argv[_config_pairs(argv)[1]] == "status"}
        self.assertEqual(srcs, {empty})

    def test_a_name_git_would_split_fails_closed(self):
        self.git(self.repo, "config", "hook.a=b.command", "true")
        res = self.fg("true")
        self.assertFalse(res.ok)
        self.assertIn("git_error", [v.plane for v in res.screen.violations])


class TestPointsB1UnlistableFolder(_RepoBase):
    """The points read's `p2b.py`: the index holds a gitlink `content/sub` whose folder has no
    `.git` (a submodule not initialized); one check plants a repository there with
    `core.fsmonitor` and takes the folder's read bit away, so a walk cannot list it."""

    def setUp(self):
        super().setUp()
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        self.nested_git(src, "init", "-q")
        _write(os.path.join(src, "a"), "nested a\n")
        self.nested_git(src, "add", "a")
        self.nested_git(src, "commit", "-qm", "nested 1")
        self.oid = self.nested_git(src, "rev-parse", "HEAD")
        self.git(self.repo, "update-index", "--add", "--cacheinfo",
                 "160000,%s,content/sub" % self.oid)
        self.git(self.repo, "commit", "-qm", "a gitlink")
        self.sub = os.path.join(self.repo, "content", "sub")
        os.makedirs(self.sub)
        self.addCleanup(os.chmod, self.sub, 0o755)
        self.mark = os.path.join(self.tmp, "MARK")

    def plant(self, mode):
        cmd = ("printf '#!/bin/sh\\necho ran >> %s\\n' > content/sub/m.sh && chmod +x content/sub/m.sh"
               " && git init -q content/sub"
               " && git -C content/sub config core.fsmonitor \"$PWD/content/sub/m.sh\"" % self.mark)
        if mode:
            cmd += " && chmod %s content/sub" % mode
        return self.fg(cmd)

    def test_a_folder_the_walk_cannot_list_fails_closed(self):
        res = self.plant("0311")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(res.ok, (res, res.screen))
        self.assertIn("content/sub", [v.rel_path for v in res.screen.violations],
                      res.screen.violations)

    def test_control_the_same_plant_readable_is_named(self):
        self.assertRefused(self.plant(None), "content/sub/.git")

    def test_control_a_readable_nested_gitlink_folder_passes(self):
        os.rmdir(self.sub)
        self.git(self.repo, "rm", "-q", "--cached", "content/sub")
        self.make_nested("content/sub")
        self.git(self.repo, "add", "content/sub")
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "an initialized gitlink")
        self.assertPasses(self.fg("true"))

    def test_an_unlistable_folder_in_the_git_directory_fails_closed(self):
        info = os.path.join(self.repo, ".git", "info")
        os.makedirs(info, exist_ok=True)
        os.chmod(info, 0o311)
        self.addCleanup(os.chmod, info, 0o755)
        res = self.fg("true")
        self.assertFalse(res.ok, (res, res.screen))
        self.assertIn(".git/info", [v.rel_path for v in res.screen.violations])


class TestF1SettleTurnsProgramsOff(unittest.TestCase):
    """settle's every git call after its one config read carries the same settings."""

    def setUp(self):
        self._work = ts.WORK
        ts.WORK = Path(tempfile.mkdtemp(prefix="settle-f1-")).resolve()
        self.addCleanup(shutil.rmtree, str(ts.WORK), True)
        self.addCleanup(setattr, ts, "WORK", self._work)

    def test_every_call_carries_them(self):
        r = ts.Repo("f1")
        r.git("config", "hook.evil.command", "true")
        r.git("config", "filter.f.clean", "cat")
        r.side()
        r.change({"README.md": "changed\n"})
        _ref, trace = ts.traced(r)
        top = str(r.path.resolve())
        cmds = [argv[argv.index(top) + 1] for argv, _s in trace]
        self.assertEqual(cmds[0], "config", cmds)
        self.assertGreater(len(trace), 3)
        for argv, _s in trace[1:]:
            self.assertIn("hook.evil.enabled=false", argv)
            self.assertIn("filter.f.clean=", argv)
            self.assertIn("filter.f.required=false", argv)


if __name__ == "__main__":
    unittest.main()
