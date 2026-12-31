"""Row s2-live-wiring-bash-hook, R5 to R8: the Bash hook runs the sweep check, a helper's push
check and the recursive `rm` check beside lineguard.

Every case is a payload through `hooks.pre_tool_use` under a temporary home, with
`lineguard.check` stubbed to pass, so each refusal shown here is the new checks' own. The
working folder is a checkout whose `CLAUDE.md` arms lineguard's `Commits` and `Pushes` titles,
since the sweep check and the push check run only where lineguard's rules cover the checkout
(build 1's decide 1); `Box(covered=False)` is a checkout that arms neither. The names are made up
and never run.
"""
import ast
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

LIB = Path(__file__).resolve().parents[1] / "plugin" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from claude_session import bashrules, hooks, instructionguard, lineguard  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
BASHRULES = LIB / "claude_session" / "bashrules.py"
SWEEP = REPO / "packages" / "commons" / "lib" / "agentik_core" / "git_sweep_guard.py"
HELPER = {"agent_id": "agent-1"}

# O3's B3 lines (probe_a.out, its 16 helper lines); `<A>` is a checkout's path
HELPER_PUSHES = (
    "git push", "git push origin main", "git send-pack origin main",
    "git subtree push --prefix=x origin main", "gh pr merge 12 --squash", "gh repo sync",
    "gh api -X POST repos/o/r/merges", "agentik session gate publish <A>",
    "agentik session gate land <A> br --push", "bash -c 'git push'", "timeout 60 git push",
    "command git push", "/usr/bin/git push", "git -C <A> push", "git  push",
    "GIT_SSH=x git push",
    # more of the same forms
    "git http-push https://example.invalid/r.git main", "gh api --method=PATCH repos/o/r/git/refs/x",
    "gh api -XPOST repos/o/r/merges", "gh api repos/o/r/merges -f base=main",
    "gh pr --repo o/r merge 3", "agentik session gate land <A> br --pu",
    "/usr/libexec/git-core/git-push origin",
)
HELPER_READS = (
    "gh pr view 12", "gh pr list", "gh api repos/o/r/pulls", "gh api -X GET repos/o/r",
    "gh api --method get repos/o/r/merges", "gh api -X GET repos/o/r/merges -f a=1",
    "gh api graphql -f query='query { viewer { login } }'", "git stash push -m wip",
    "gh repo view", "git status", "git log --oneline",
    "git config --get remote.origin.pushurl", "gh pr checks 12", "git merge-base main br",
    "agentik session gate status",
)
RM_DENIED = (
    'rm -rf "$BUILD/out"', "rm -rf $X", 'rm -r -f "${X}/y"', "rm -R $X", 'rm -fR "$X"',
    'rm --recursive "$X/a"', "rm -rf build/out && rm -rf $X", '/bin/rm -rf "$T"',
    "rm -rf $T/x; T=/tmp/x", "T=; rm -rf $T/x",
)
RM_PASSED = (
    "rm -rf build/out", 'rm -f "$X"', "rm -rf '$X'", 'rm -rf "${T:?}"', 'rm -rf "${T:?}/sub"',
    "rm $X", "ls -R $X", "git rm -r --cached src", "cat > s.sh <<'EOF'\nrm -rf $X\nEOF",
    "echo 'rm -rf $T'", "cat > run.sh <<< 'rm -rf $T'", "T=/tmp/x; rm -rf $T/x",
)


class Box:
    """A temporary home, state folder and working folder, with lineguard passing; the working
    folder is a checkout, which arms `Commits` and `Pushes` where `covered`."""

    def __init__(self, covered=True):
        self.covered = covered

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(os.path.realpath(self.tmp.name))
        (root / "h" / ".claude").mkdir(parents=True)
        (root / "w" / ".git").mkdir(parents=True)
        if self.covered:
            (root / "w" / "CLAUDE.md").write_text(
                "# A checkout\n\n5. **Pushes.** The session pushes.\n"
                "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
        self.cwd = str(root / "w")
        self.env = {"HOME": str(root / "h"), "XDG_STATE_HOME": str(root / "state"),
                    "PATH": "/usr/bin:/bin"}
        self.patches = [mock.patch.dict(os.environ, self.env),
                        mock.patch.object(lineguard, "check", return_value=None)]
        for p in self.patches:
            p.start()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def run(self, command, **more):
        payload = {"session_id": "s1", "transcript_path": "/t.jsonl",
                   "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command.replace("<A>", self.cwd)},
                   "tool_use_id": "toolu_1", "cwd": self.cwd, **more}
        return hooks.pre_tool_use(payload, self.env)


def decision(out):
    h = (out or {}).get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


class SweepHookTest(unittest.TestCase):
    """R5: the sweep check, after lineguard and before instructionguard."""

    def test_sweep_denied_with_lineguard_stubbed(self):
        with Box() as box:
            for line, form, more in (("git add -A", "git add -A", {}),
                                     ("git commit -am wip", "git commit -a", HELPER),
                                     ("true | git add .", "git add .", {})):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **more))
                    self.assertEqual(got, "deny")
                    self.assertIn(form, reason)
                    self.assertIn("sweep", reason)

    def test_sweep_runs_after_lineguard_and_before_instructionguard(self):
        with Box() as box:
            refused = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                              "permissionDecision": "deny",
                                              "permissionDecisionReason": "lineguard's"}}
            with mock.patch.object(lineguard, "check", return_value=refused):
                self.assertEqual(decision(box.run("git add -A")), ("deny", "lineguard's"))
            with mock.patch.object(instructionguard, "check", return_value={}) as guard:
                self.assertEqual(decision(box.run("git add -A"))[0], "deny")
                guard.assert_not_called()

    def test_sweep_check_error_denies(self):
        from agentik_core import git_sweep_guard
        with Box() as box, mock.patch.object(git_sweep_guard, "check",
                                             side_effect=RuntimeError("boom")):
            got, reason = decision(box.run("git add a.txt"))
            self.assertEqual(got, "deny")
            self.assertIn("RuntimeError", reason)

    def test_uncovered_checkout_sweep_passes(self):
        with Box(covered=False) as box:
            for line, more in (("git add -A", {}), ("git commit -am wip", HELPER),
                               ("true | git add .", {})):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **more))[0], "deny")

    def test_other_checkout_by_c_is_refused_too(self):
        """Accepted over-refusal (ruling at build 2): the sweep check reads the text, so a
        sweep from a covered working folder into another checkout by `git -C` is refused,
        where lineguard reads the target and passes an uncovered one."""
        with Box() as box:
            for line in ("git -C ../open add -A", 'git -C "$T" commit -am wip'):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line))
                    self.assertEqual(got, "deny")
                    self.assertIn("sweep", reason)

    def test_covered_target_by_c_or_cd_from_uncovered_cwd_denied(self):
        """Review 1 B3: coverage is read for the working folder and for each folder a `-C` or
        `cd` of the line names; the checks run where any of them is covered."""
        with Box(covered=False) as box:
            other = Path(box.cwd).parent / "c"
            (other / ".git").mkdir(parents=True)
            (other / "CLAUDE.md").write_text(
                "# Another checkout\n\n5. **Pushes.** The session pushes.\n"
                "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
            for line, more, said in (
                    ("git -C %s add -A" % other, {}, "sweep"),
                    ('cd "%s" && git add -A' % other, {}, "sweep"),
                    ("cd ../c && git commit -am wip", {}, "sweep"),
                    ("git -C '%s' push" % other, HELPER, "a helper never pushes"),
                    ("cd %s && git push origin main" % other, HELPER, "a helper never pushes")):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **more))
                    self.assertEqual(got, "deny")
                    self.assertIn(said, reason)
            for line in ("cd ../nowhere && git add -A", "git -C %s add -A" % box.cwd):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def _other(self, box) -> Path:
        """A covered checkout beside the uncovered working folder."""
        other = Path(box.cwd).parent / "c"
        (other / ".git").mkdir(parents=True)
        (other / "CLAUDE.md").write_text(
            "# Another checkout\n\n5. **Pushes.** The session pushes.\n"
            "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
        return other

    def _denied(self, box, cases):
        for line, more, said in cases:
            with self.subTest(line=line):
                got, reason = decision(box.run(line, **more))
                self.assertEqual(got, "deny")
                self.assertIn(said, reason)

    def test_covered_target_by_git_dir_from_uncovered_cwd_denied(self):
        """Ruling at build 3: B3's class holds a `GIT_DIR=` prefix (and git's `--git-dir`): its
        folder's checkout is read for coverage, as a `-C` or `cd` folder is."""
        with Box(covered=False) as box:
            other = self._other(box)
            self._denied(box, (
                ("GIT_DIR=%s/.git GIT_WORK_TREE=%s git add -A" % (other, other), {}, "sweep"),
                ("GIT_DIR=../c/.git git commit -am wip", {}, "sweep"),
                ('GIT_DIR="%s/.git" git push' % other, HELPER, "a helper never pushes"),
                ("git --git-dir=%s/.git add -A" % other, {}, "sweep")))
            for line in ("GIT_DIR=../nowhere/.git git add -A", "GIT_DIR=.git git add -A"):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def test_covered_target_by_gate_folder_from_uncovered_cwd_denied(self):
        """Ruling at build 3: B3's class holds the folder a gate verb names
        (`agentik session gate <verb> <folder> ...`): its checkout is read for coverage."""
        with Box(covered=False) as box:
            other = self._other(box)
            self._denied(box, (
                ("agentik session gate publish %s" % other, HELPER, "a helper never pushes"),
                ("agentik session gate land '%s' br --push" % other, HELPER,
                 "a helper never pushes"),
                ("agentik session gate run ../c --label r -- git push", HELPER,
                 "a helper never pushes")))
            for line in ("agentik session gate publish ../nowhere",
                         "agentik session gate run %s --label r -- git push" % box.cwd):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **HELPER))[0], "deny")

    def test_named_add_passes(self):
        with Box() as box:
            for line in ("git add a.txt b.txt", "git commit -m wip a.txt", "git log | cat"):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")


class PushHookTest(unittest.TestCase):
    """R6: a helper's push, on `agent_id`, in a checkout lineguard's push rule covers."""

    def test_helper_push_lines_denied(self):
        with Box() as box:
            for line in HELPER_PUSHES:
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **HELPER))
                    self.assertEqual(got, "deny")
                    self.assertIn("a helper never pushes", reason)

    def test_main_thread_push_passes(self):
        with Box() as box:
            for line in ("git push", "git push origin main", "gh pr merge 12 --squash",
                         "agentik session gate publish <A>"):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def test_helper_gate_operands_after_end_of_options_pass(self):
        """The base's pass (sq2b R3): a gate verb's plain words after `--` are its operands; a
        command after them, or an expansion among them, is still read."""
        t = "agentik session gate train r b1 s1 m1 b2 s2 m2"
        with Box() as box:
            for line in (t + " -- --push", "agentik session gate land <A> br -- --push"):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **HELPER))[0], "deny")
            for line in (t + " --push", t + " -- --push; git push", t + ' -- "$(git push)"',
                         t + " -- `git push`", t + " -- --push | git push"):
                with self.subTest(line=line):
                    self.assertEqual(decision(box.run(line, **HELPER))[0], "deny")

    def test_uncovered_checkout_helper_push_passes(self):
        with Box(covered=False) as box:
            for line in HELPER_PUSHES:
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **HELPER))[0], "deny")

    def test_helper_push_as_data_is_refused_too(self):
        """Accepted over-refusal (R6, ruling at build 2): a helper's line that only names a
        push, as data or as a help request, is refused."""
        with Box() as box:
            for line in ("echo push", "git log --grep=push", 'git commit -m "then git push"',
                         "gh pr merge --help", "echo gh pr merge 1"):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **HELPER))
                    self.assertEqual(got, "deny")
                    self.assertIn("a helper never pushes", reason)

    def test_helper_gh_api_comment_post_is_refused_too(self):
        """Accepted over-refusal (R6, ruling at build 2): any `gh api` method but GET is a
        write the push check refuses, a comment's POST too, which moves no branch."""
        with Box() as box:
            got, reason = decision(box.run(
                "gh api -X POST repos/o/r/issues/3/comments -f body=x", **HELPER))
            self.assertEqual(got, "deny")
            self.assertIn("a helper never pushes", reason)

    def test_helper_gh_api_any_write_method_denied(self):
        """Review 1 B1: every method a `gh api` line names is read (gh takes the last), and
        any one but GET refuses."""
        with Box() as box:
            for line in ("gh api --method GET -X POST repos/o/r/merges",
                         "gh api -X GET repos/o/r/pulls/1/merge -X PUT",
                         "gh api -X GET --method=PUT repos/o/r/pulls/1/merge -f merge_method=squash"):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **HELPER))
                    self.assertEqual(got, "deny")
                    self.assertIn("a helper never pushes", reason)

    def test_helper_read_only_gh_passes(self):
        with Box() as box:
            for line in HELPER_READS:
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **HELPER))[0], "deny")


class RmHookTest(unittest.TestCase):
    """R7: a recursive `rm` whose operand starts with a `$` expansion."""

    def test_rm_variable_operand_denied(self):
        with Box() as box:
            for line in RM_DENIED:
                for more in ({}, HELPER):
                    with self.subTest(line=line, helper=bool(more)):
                        got, reason = decision(box.run(line, **more))
                        self.assertEqual(got, "deny")
                        self.assertIn("${", reason)

    def test_rm_variable_set_empty_or_from_an_expansion_denied(self):
        """Review 1 B2: the exemption for a variable the line sets holds only where an
        assignment starts a simple command in the same shell with a non-empty literal value,
        no `$`, backquote or glob in it."""
        with Box() as box:
            for line in ('T=""; rm -rf "$T/out"', "T=''; rm -rf $T/out",
                         'T=$BUILD; rm -rf "$T/out"', 'echo T=1; rm -rf "$T/out"',
                         '(T=/tmp/x); rm -rf "$T/out"', 'T=$(mktemp -d); rm -rf "$T/out"',
                         'T=`pwd`; rm -rf $T/x', "T=/tmp/*; rm -rf $T/x",
                         'T="${X}y"; rm -rf "$T/out"'):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line))
                    self.assertEqual(got, "deny")
                    self.assertIn("${", reason)

    def test_rm_variable_set_to_a_literal_passes(self):
        with Box() as box:
            for line in ("T=/tmp/x; rm -rf $T/x", "T='/tmp/x y' && rm -rf \"$T/out\"",
                         'T="/tmp/x"\nrm -rf "$T"'):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def test_rm_literal_operand_passes(self):
        with Box() as box:
            for line in RM_PASSED:
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")


class ImportTest(unittest.TestCase):
    """R8: no parser module behind the new checks."""

    def test_new_checks_import_no_parser(self):
        for path in (BASHRULES, SWEEP):
            names = set()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names.update(a.name.split(".")[-1] for a in node.names)
                elif isinstance(node, ast.ImportFrom):
                    names.update(a.name for a in node.names)
                    names.update((node.module or "").split("."))
            with self.subTest(path.name):
                self.assertFalse(names & {"lineguard", "shellreader", "instructionguard"},
                                 names)


class EarlierRulesTest(unittest.TestCase):
    """The check of the branch's first cut: the hook's earlier Bash rules for a helper (hw2's
    sleep in a loop, hw9's heavy run) still run, in their text, with the new checks wired."""

    def _helpers(self, box, heavy):
        from claude_session import resolver, store
        sdir = resolver.session_dir(resolver.state_dir(box.env), "s1")
        s = {"profile": "frontier", "posture": "signal",
             "helpers": {"wait": "refuse", "heavy": heavy, "heavy_read": 0}}
        store._write_private(sdir / "resolved.json", json.dumps({"session": s}))
        resolver.save_request(sdir, box.cwd, "frontier", None)

    def test_sleep_loop_still_denied(self):
        with Box() as box:
            self._helpers(box, ["make *"])
            for line in ("while :; do sleep 5; done", "for i in 1 2 3; do sleep 30; done"):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **HELPER))
                    self.assertEqual(got, "deny")
                    self.assertIn("an agent is never the wait (a sleep in a loop)", reason)

    def test_heavy_run_still_told(self):
        with Box() as box:
            self._helpers(box, ["make *"])
            out = box.run("make check", **HELPER)
            said = (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""
            self.assertIn("this run is listed as heavy for this repo", said)



# The two-stage read's B1: an assignment for one command, or one sent to a subshell by `&` or
# `|`, sets nothing for a later `rm`, which bash then runs on `/out`
RM_SET_FOR_ONE_COMMAND = (
    'BUILD=/tmp/b make clean; rm -rf "$BUILD/out"', 'BUILD=/tmp/b rm -rf "$BUILD/out"',
    'T=/tmp/x & rm -rf "$T/out"', 'T=/tmp/x | rm -rf "$T/out"', 'T=/tmp/x |& rm -rf "$T/out"',
    'T=/tmp/x true && rm -rf "$T/out"', 'true | T=/tmp/x; rm -rf "$T/out"',
)
# its unbroken controls: an assignment that is a whole simple command in the same shell
RM_SET_IN_THE_SHELL = (
    'T=/tmp/x; rm -rf "$T/out"', 'T=/tmp/x && rm -rf "$T/out"', 'T=/tmp/x\nrm -rf "$T/out"',
    'true; T=/tmp/x ; rm -rf "$T/out"', 'T=/tmp/x; ls "$T" "${T}"; rm -rf "$T/out"',
    'D=$(date); T=/tmp/x; rm -rf "$T/out"', 'if true; then :; fi; T=/tmp/x; rm -rf "$T/out"',
    'sleep 1 &\nT=/tmp/x\nrm -rf "$T/out"',
)
# Review 2's B2: an assignment that may not run (after `&&` or `||`, inside a compound command,
# a group or a function) or one a later word of the line unsets or empties leaves the variable
# empty at the `rm` in bash; each is refused at the rule itself
RM_SET_VOIDED = (
    'false && T=/tmp/x; rm -rf "$T/out"', 'true || T=/tmp/x; rm -rf "$T/out"',
    '[ -d /nonexistent ] && T=/tmp/x; rm -rf "$T/out"', 'T=/tmp/x; unset T; rm -rf "$T/out"',
    'T=/tmp/x; T=; rm -rf "$T/out"', 'T=/tmp/x;T=;rm -rf "$T/out"',
    'T=/tmp/x; T=""; rm -rf "$T/out"', 'T=/tmp/x\nT=\nrm -rf "$T/out"',
    'T=/tmp/x; unset -v T; rm -rf "$T/out"', 'false && T=/tmp/x; rm -rf "${T}/out"',
    'false && T=/tmp/x; rm -r -f $T/out', 'false && T=/tmp/x; rm --recursive "$T/out"',
    'T=/tmp/x; T=; /bin/rm -rf "$T/out"', 'T=/tmp/x; T=; command rm -rf "$T/out"',
    "T=/tmp/x; T=''; rm -rf $T/out", 'T=/tmp/x; T=$U; rm -rf "$T/out"',
    'false &&\nT=/tmp/x\nrm -rf "$T/out"', 'if false; then T=/tmp/x; fi; rm -rf "$T/out"',
    'if false\nthen\nT=/tmp/x\nfi\nrm -rf "$T/out"',
    'while false; do T=/tmp/x; done; rm -rf "$T/out"',
    'f() { T=/tmp/x; }; rm -rf "$T/out"', '( T=/tmp/x; ); rm -rf "$T/out"',
    'T=/tmp/x; read T < /dev/null; rm -rf "$T/out"',
)
# and lines whose assignment the rule cannot tell runs, refused though bash may set it there
RM_SET_UNSURE = (
    'true && T=/tmp/x ; rm -rf "$T/out"', 'false ||\nT=/tmp/x\nrm -rf "$T/out"',
    'echo \\\nT=/tmp/x; rm -rf "$T/out"',
)


def _bash_operand(line: str) -> str:
    """What `/bin/bash` hands the `rm` of `line` as its operand: `rm -rf` becomes a `printf`
    and `make` and `ls` become `true`, so nothing is removed, built or listed, whatever the
    machine holds at the paths the line names, and neither variable is set."""
    import subprocess
    line = line.replace("make clean", "true clean").replace('ls "$T"', 'true "$T"')
    line = line.replace("rm -rf", "printf '<%s>'")
    env = {"PATH": "/usr/bin:/bin", "LANG": "C"}
    with tempfile.TemporaryDirectory() as scratch:
        done = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", line], cwd=scratch,
                              env=env, capture_output=True, text=True, timeout=30)
    return done.stdout


class LastRoundTest(unittest.TestCase):
    """The two-stage Opus read at `c5b3171b0`: B1 and B2, and its F1 and F4 (surviving mutants
    in the coverage reader), each with lineguard stubbed, so the refusal is the new rules'."""

    def test_rm_variable_set_for_one_command_or_a_subshell_denied(self):
        with Box() as box:
            for line in RM_SET_FOR_ONE_COMMAND:
                with self.subTest(line=line):
                    if "|&" not in line:     # /bin/bash 3.2 has no `|&`; bash 4 reads it as `|`
                        self.assertEqual(_bash_operand(line), "</out>")
                    for more in ({}, HELPER):
                        got, reason = decision(box.run(line, **more))
                        self.assertEqual(got, "deny")
                        self.assertIn("refused by the rm check", reason)

    def test_rm_variable_set_then_voided_denied(self):
        """Review 2's B2, at the rule itself and through the hook with lineguard stubbed."""
        with Box() as box:
            for line in RM_SET_VOIDED + RM_SET_UNSURE:
                with self.subTest(line=line):
                    if "rm -rf" in line and "/bin/rm" not in line and line in RM_SET_VOIDED:
                        self.assertEqual(_bash_operand(line), "</out>")
                    self.assertIn("refused by the rm check", bashrules.check(line) or "")
                    for more in ({}, HELPER):
                        got, reason = decision(box.run(line, **more))
                        self.assertEqual(got, "deny")
                        self.assertIn("refused by the rm check", reason)

    def test_rm_variable_set_in_the_shell_passes(self):
        with Box() as box:
            for line in RM_SET_IN_THE_SHELL:
                with self.subTest(line=line):
                    self.assertEqual(_bash_operand(line), "</tmp/x/out>")
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def _covered_beside(self, box, *parts) -> Path:
        """A covered checkout at `parts` under the folder beside the uncovered working folder."""
        other = Path(box.cwd).parent.joinpath(*parts)
        (other / ".git").mkdir(parents=True)
        (other / "CLAUDE.md").write_text(
            "# Another checkout\n\n5. **Pushes.** The session pushes.\n"
            "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
        return other

    def test_covered_target_after_a_chain_of_cd_denied(self):
        """B2: each `cd` moves the folder a later relative `cd` or `git -C` is read from."""
        with Box(covered=False) as box:
            other = self._covered_beside(box, "p", "w")
            for top in (str(other.parent), "../p", "'%s'" % other.parent):
                for line, more, said in (
                        ("cd %s && cd w && git add -A" % top, {}, "sweep"),
                        ("cd %s && git -C w add -A" % top, {}, "sweep"),
                        ("cd %s; cd w; git commit -am wip" % top, {}, "sweep"),
                        ("cd %s && cd w && git push" % top, HELPER, "a helper never pushes"),
                        ("cd %s && git -C w push origin main" % top, HELPER,
                         "a helper never pushes")):
                    with self.subTest(line=line):
                        got, reason = decision(box.run(line, **more))
                        self.assertEqual(got, "deny")
                        self.assertIn(said, reason)

    def test_covered_target_read_from_the_cwd_too_denied(self):
        """Review 2's F3: a `cd` in a subshell or one that fails moves nothing, so a relative
        folder after it is read from the call's folder too, as well as from the moved one."""
        with Box(covered=False) as box:
            sub = Path(box.cwd) / "sub"
            (sub / ".git").mkdir(parents=True)
            (sub / "CLAUDE.md").write_text(
                "# Another checkout\n\n5. **Pushes.** The session pushes.\n"
                "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
            self.assertIn("sweep", decision(box.run("cd sub && git add -A"))[1])  # the control
            for line in ("(cd /nonexistent-x) && cd sub && git add -A",
                         "cd /nonexistent-x; cd sub && git add -A",
                         "(cd /nonexistent-x); git -C sub add -A"):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line))
                    self.assertEqual(got, "deny")
                    self.assertIn("sweep", reason)

    def test_covered_target_named_whole_still_denied(self):
        """B2's unbroken controls: the covered checkout named whole by `cd` or `git -C`."""
        with Box(covered=False) as box:
            other = self._covered_beside(box, "p", "w")
            for line, more, said in (
                    ("cd %s && git add -A" % other, {}, "sweep"),
                    ("git -C %s add -A" % other, {}, "sweep"),
                    ("cd ../p/w && git add -A", {}, "sweep"),
                    ("git -C %s push" % other, HELPER, "a helper never pushes")):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **more))
                    self.assertEqual(got, "deny")
                    self.assertIn(said, reason)
            for line, more in (("git add -A", {}), ("cd %s && cd x && git add -A" % other.parent, {}),
                               ("cd ../p && git -C x push", HELPER)):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line, **more))[0], "deny")

    def test_covered_target_through_home_denied(self):
        """F1: a folder named from `~`, `$HOME` or `${HOME}` is read from the call's home."""
        with Box(covered=False) as box:
            home = Path(box.env["HOME"])
            other = home / "code" / "w"
            (other / ".git").mkdir(parents=True)
            (other / "CLAUDE.md").write_text(
                "# A checkout\n\n5. **Pushes.** The session pushes.\n"
                "36. **Commits.** Commit by explicit path.\n", encoding="utf-8")
            # Each folder is named relative to the call's home, built from the box's own home.
            rel = other.relative_to(home).as_posix()
            gone = (other.parent / "nowhere").relative_to(home).as_posix()
            for line, more, said in (
                    ("cd ~/%s && git add -A" % rel, {}, "sweep"),
                    ("git -C $HOME/%s add -A" % rel, {}, "sweep"),
                    ('cd "${HOME}/%s" && git commit -am wip' % rel, {}, "sweep"),
                    ("git -C $HOME/%s push" % rel, HELPER, "a helper never pushes"),
                    ("cd ~/%s && git push origin main" % rel, HELPER, "a helper never pushes")):
                with self.subTest(line=line):
                    got, reason = decision(box.run(line, **more))
                    self.assertEqual(got, "deny")
                    self.assertIn(said, reason)
            for line in ("cd ~/%s && git add -A" % gone, "git -C $HOME add -A"):
                with self.subTest(line=line):
                    self.assertNotEqual(decision(box.run(line))[0], "deny")

    def test_cwd_not_absolute_reads_no_coverage(self):
        """F4: a cwd that is not an absolute path free of NUL is no folder to read: coverage is
        read from neither it nor the process's own folder, even where that is a covered
        checkout's parent; the control is the same checkout named by its absolute path. Row
        s2-bash-hook-invalid-cwd R1, R2: the hook now denies such a call on the cwd itself."""
        with Box() as box:
            before = os.getcwd()
            os.chdir(Path(box.cwd).parent)
            try:
                for cwd in ("w", "./w", box.cwd + "\0"):
                    payload = {"cwd": cwd, "tool_input": {"command": "git add -A"}}
                    with self.subTest(cwd=cwd):
                        self.assertFalse(hooks._covered(payload, box.env, "sweep"))
                        got, reason = decision(box.run("git add -A", cwd=cwd))
                        self.assertEqual(got, "deny")
                        self.assertIn("cwd", reason)
                        self.assertNotIn("sweep", reason)
                payload = {"cwd": box.cwd, "tool_input": {"command": "git add -A"}}
                self.assertTrue(hooks._covered(payload, box.env, "sweep"))
                self.assertEqual(decision(box.run("git add -A"))[0], "deny")
            finally:
                os.chdir(before)


if __name__ == "__main__":
    unittest.main()
