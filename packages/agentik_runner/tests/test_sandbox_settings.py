"""agentik_runner.sandbox_settings: a worker's `--settings` document, compiled from its inputs.

Every test reads the returned document alone: nothing here starts a sandbox, a worker, git or
`claude`, and nothing reads the account's home. The worktree and the state folder are made-up
paths under a temp folder; one of each is reached through a symbolic link, so the real path is
what the document must hold.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from agentik_runner import sandbox_settings as ss

# The seven rules of the session guard, in its RULES order, and each one's replacement as
# design/57 section 5.2 spells it (the row's R4).
SEVEN = (
    ("rm", ("Bash(rm -rf /*)", "Bash(rm -rf ~*)")),
    ("init", ("Bash(git init*)",)),
    ("identity", ("Bash(git config *user.*)",)),
    ("sweep", ("Bash(git add -A*)", "Bash(git add -u*)", "Bash(git add --all*)",
               "Bash(git commit -a*)", "Bash(git commit --all*)")),
    ("push", ("Bash(git push*)",)),
    ("issue", ("Bash(gh issue *)", "Bash(gh pr *)")),
    ("reply", ()),
)
BASH_DENY = [r for _, rules in SEVEN for r in rules]

FILES = (
    "README.md",
    "Makefile",
    "scripts/build",
    "scripts/lib/helper.sh",
    "docs/guide.md",
    ".claude/edit-gates",
    "plugins/consult/.claude/edit-gates",
    "plugins/consult/features/ask.feature",
    "features/top.feature",
    "features/sub/deep.feature",
    "features/notes.md",
    "src/app.py",
)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sandbox-settings-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.wt = os.path.join(self.tmp, "real-worktree")
        self.state = os.path.join(self.tmp, "state", "agentik")
        self.git_common = os.path.join(self.tmp, "real-common-git")
        self.git_dir = os.path.join(self.git_common, "worktrees", "wt")
        os.makedirs(self.wt)
        os.makedirs(self.state)
        os.makedirs(self.git_dir)
        # The links the caller may hand in: the document holds the real paths.
        self.wt_link = os.path.join(self.tmp, "wt-link")
        self.state_link = os.path.join(self.tmp, "state-link")
        self.git_common_link = os.path.join(self.tmp, "git-common-link")
        self.git_dir_link = os.path.join(self.tmp, "git-dir-link")
        os.symlink(self.wt, self.wt_link)
        os.symlink(self.state, self.state_link)
        os.symlink(self.git_common, self.git_common_link)
        os.symlink(self.git_dir, self.git_dir_link)

    def compile(self, patterns=("Makefile", "scripts/**"), files=FILES, **kw):
        kw.setdefault("state_dir", self.state_link)
        kw.setdefault("git_dir", self.git_dir_link)
        kw.setdefault("git_common_dir", self.git_common_link)
        return ss.compile(kw.pop("worktree", self.wt_link), patterns=list(patterns),
                          files=list(files), **kw)

    def deny_write(self, compiled):
        return compiled.settings["sandbox"]["filesystem"]["denyWrite"]

    def at(self, rel):
        return os.path.join(self.wt, rel)


class R1Compile(Base):
    def test_r1_same_inputs_give_the_same_bytes(self):
        a = self.compile()
        b = self.compile(patterns=["scripts/**", "Makefile", "Makefile"], files=list(reversed(FILES)))
        self.assertEqual(json.dumps(a.settings, sort_keys=True), json.dumps(b.settings, sort_keys=True))
        self.assertEqual(a.git_config, b.git_config)

    def test_r1_returns_compiled_with_settings_and_git_config(self):
        c = self.compile()
        self.assertIsInstance(c, ss.Compiled)
        self.assertIsInstance(c.settings, dict)
        self.assertIsInstance(c.git_config, tuple)
        json.dumps(c.settings)  # the document is plain JSON

    def test_r1_reads_nothing_and_runs_nothing(self):
        # Row s2-sandbox-parent-rename, brief 3 item 3: one listing of the common directory's
        # registrations is the one read besides the real paths.
        registrations = os.path.join(self.git_common, "worktrees")
        real_listdir = os.listdir
        listed = []

        def refuse(*a, **k):
            raise AssertionError("compile read a file or ran a command")

        def listdir(path):
            if path != registrations:
                refuse()
            listed.append(path)
            return real_listdir(path)
        with mock.patch("builtins.open", refuse), mock.patch.object(subprocess, "Popen", refuse), \
                mock.patch.object(os, "listdir", listdir), mock.patch.object(os, "scandir", refuse), \
                mock.patch.object(os, "walk", refuse), mock.patch.object(os, "system", refuse):
            c = self.compile()
        self.assertIn(self.at("Makefile"), self.deny_write(c))
        self.assertEqual(listed, [registrations])

    def test_r1_state_dir_has_no_default(self):
        with self.assertRaises(TypeError):
            ss.compile(self.wt, patterns=[], files=[])

    def test_r1_a_relative_worktree_or_state_dir_is_refused(self):
        with self.assertRaises(ss.SettingsError):
            self.compile(worktree="real-worktree")
        with self.assertRaises(ss.SettingsError):
            self.compile(state_dir="state/agentik")


class R2SandboxBlock(Base):
    def test_r2_the_sandbox_is_required_and_no_command_runs_outside(self):
        sb = self.compile().settings["sandbox"]
        self.assertIs(sb["enabled"], True)
        self.assertIs(sb["failIfUnavailable"], True)
        self.assertIs(sb["allowUnsandboxedCommands"], False)

    def test_r2_one_table_places_each_key_and_names_its_source(self):
        paths = {tuple(row[0]) for row in ss.KEYS}
        for want in (("sandbox", "enabled"), ("sandbox", "failIfUnavailable"),
                     ("sandbox", "allowUnsandboxedCommands"), ("sandbox", "filesystem", "denyWrite"),
                     ("permissions", "deny")):
            self.assertIn(want, paths)
        for row in ss.KEYS:
            self.assertTrue(row[2].strip(), "no source for %r" % (row[0],))
        self.assertNotIn("allowUnsandboxedCommands", self.compile().settings)

    def test_r2_the_document_holds_nothing_else(self):
        s = self.compile().settings
        self.assertEqual(sorted(s), ["permissions", "sandbox"])
        self.assertEqual(sorted(s["sandbox"]),
                         ["allowUnsandboxedCommands", "enabled", "failIfUnavailable", "filesystem"])
        self.assertEqual(sorted(s["sandbox"]["filesystem"]), ["denyRead", "denyWrite"])
        self.assertEqual(sorted(s["permissions"]), ["deny"])


class R3DenyWrite(Base):
    def test_r3_state_dir_by_its_real_path(self):
        dw = self.deny_write(self.compile())
        self.assertIn(self.state, dw)
        self.assertNotIn(self.state_link, dw)

    def test_r3_worktree_paths_by_their_real_path(self):
        dw = self.deny_write(self.compile())
        self.assertIn(self.at("scripts/build"), dw)
        self.assertFalse([p for p in dw if p.startswith(self.wt_link + os.sep)], dw)

    def test_r3_a_link_inside_the_worktree_denies_its_target_and_itself(self):
        os.makedirs(self.at("tools"))
        os.symlink("tools", self.at("scripts"))          # a linked folder above a gated file
        os.symlink("docs/guide.md", self.at("GUIDE"))    # a tracked link
        dw = self.deny_write(self.compile(patterns=["scripts/build", "GUIDE"]))
        self.assertIn(self.at("tools/build"), dw)
        self.assertIn(self.at("docs/guide.md"), dw)
        self.assertIn(self.at("GUIDE"), dw)

    def test_r3_globs_are_expanded_and_none_reaches_the_document(self):
        dw = self.deny_write(self.compile(patterns=["scripts/**", "docs/*.md", "*.MD"]))
        for rel in ("scripts/build", "scripts/lib/helper.sh", "docs/guide.md", "README.md"):
            self.assertIn(self.at(rel), dw)
        self.assertNotIn(self.at("src/app.py"), dw)
        self.assertFalse([p for p in dw if set("*?[") & set(p)], dw)

    def test_r3_the_guard_grammar(self):
        files = FILES + ("a/b/c.txt", "x1.txt", "xy.txt")
        dw = self.deny_write(self.compile(
            patterns=["  # a comment", "", "./src/app.py", "/Makefile", "~/x", "../README.md",
                      "a/../README.md", "*.txt", "x?.txt", "a/**/c.txt", "  docs/GUIDE.md  "],
            files=files))
        self.assertIn(self.at("src/app.py"), dw)                   # ./ dropped
        self.assertNotIn(self.at("Makefile"), dw)                  # / matches nothing
        self.assertNotIn(self.at("README.md"), dw)                 # .. matches nothing
        self.assertNotIn(self.at("a/b/c.txt"), self.deny_write(self.compile(patterns=["*.txt"], files=files)))
        self.assertIn(self.at("x1.txt"), dw)                       # ? within one part
        self.assertIn(self.at("a/b/c.txt"), dw)                    # ** spans parts
        self.assertIn(self.at("docs/guide.md"), dw)                # case folded
        self.assertFalse([p for p in dw if "#" in p or p.endswith("/x")], dw)

    def test_r3_double_star_matches_zero_parts(self):
        dw = self.deny_write(self.compile(patterns=["**/c.txt"], files=("c.txt", "a/c.txt")))
        self.assertIn(self.at("c.txt"), dw)
        self.assertIn(self.at("a/c.txt"), dw)

    def test_r3_a_literal_for_an_absent_file_is_its_path(self):
        dw = self.deny_write(self.compile(patterns=["scripts/new-tool", "Makefile"]))
        self.assertIn(self.at("scripts/new-tool"), dw)
        self.assertIn(self.at("Makefile"), dw)

    def test_r3_edit_gates_at_any_depth(self):
        dw = self.deny_write(self.compile(patterns=[]))
        self.assertIn(self.at(".claude/edit-gates"), dw)
        self.assertIn(self.at("plugins/consult/.claude/edit-gates"), dw)

    def test_r3_feature_files_at_any_depth(self):
        dw = self.deny_write(self.compile(patterns=[]))
        self.assertIn(self.at("plugins/consult/features/ask.feature"), dw)
        self.assertIn(self.at("features/top.feature"), dw)
        self.assertNotIn(self.at("features/sub/deep.feature"), dw)
        self.assertNotIn(self.at("features/notes.md"), dw)

    def test_r3_sorted_with_no_duplicates(self):
        dw = self.deny_write(self.compile(patterns=["Makefile", "makefile", "*", "Makefile"]))
        self.assertEqual(dw, sorted(set(dw)))
        self.assertTrue(all(os.path.isabs(p) for p in dw))

    def test_r3_a_quote_backslash_or_control_character_fails_closed(self):
        for bad in ('a"b', "a\\b", "a\nb", "a\x00b", "a\x7fb", "a\tb"):
            with self.subTest(pattern=bad), self.assertRaises(ss.SettingsError):
                self.compile(patterns=[bad])
            with self.subTest(path=bad), self.assertRaises(ss.SettingsError):
                self.compile(patterns=["*"], files=[bad])
            with self.subTest(state=bad), self.assertRaises(ss.SettingsError):
                self.compile(state_dir=os.path.join(self.tmp, bad))

    def test_r3_a_gated_path_that_would_read_as_a_glob_fails_closed(self):
        for name in ("a[1].txt", "a*b", "a?b"):
            with self.subTest(name=name), self.assertRaises(ss.SettingsError):
                self.compile(patterns=["*"], files=[name])

    def refused_state(self, name):
        """A state folder whose real path holds `name`, handed in through a plain link."""
        real = os.path.join(self.tmp, name, "agentik")
        os.makedirs(real)
        link = os.path.join(self.tmp, "plain-state-link")
        os.symlink(real, link)
        out = []
        with self.assertRaises(ss.SettingsError) as caught:
            out.append(self.compile(state_dir=link))
        self.assertEqual(out, [])
        self.assertIn(real, str(caught.exception))

    def test_r6_a_state_dir_holding_a_star_fails_closed(self):
        self.refused_state("st*x")

    def test_r6_a_state_dir_holding_a_question_mark_fails_closed(self):
        self.refused_state("st?x")

    def test_r6_a_state_dir_holding_a_bracket_fails_closed(self):
        self.refused_state("st[ab]")

    def test_r3_an_ungated_odd_path_is_left_alone(self):
        dw = self.deny_write(self.compile(patterns=["Makefile"], files=["Makefile", "odd[1]\"name"]))
        self.assertIn(self.at("Makefile"), dw)

    def test_r3_sandbox_lists_take_one_slash_and_rules_two(self):
        c = self.compile()
        dw = self.deny_write(c)
        self.assertFalse([p for p in dw if p.startswith("//")], dw)
        edits = [r for r in c.settings["permissions"]["deny"] if r.startswith("Edit(")]
        self.assertEqual(edits, ["Edit(/%s)" % p for p in dw])
        self.assertTrue(all(r.startswith("Edit(//") for r in edits))
        self.assertFalse([r for r in c.settings["permissions"]["deny"] if r.startswith("Write(")])


class R4PermissionsDeny(Base):
    def test_r4_the_seven_rules_in_the_guard_order(self):
        self.assertEqual(tuple((n, tuple(r)) for n, r in ss.LINEGUARD_DENY), SEVEN)

    def test_r4_the_document_lists_their_union_first(self):
        deny = self.compile().settings["permissions"]["deny"]
        self.assertEqual(deny[:len(BASH_DENY)], BASH_DENY)
        self.assertEqual(len(deny), len(set(deny)))
        rest = deny[len(BASH_DENY):]
        records = os.path.join(os.path.realpath(self.state), "code-records")
        self.assertEqual(rest[-2:], ["Read(/%s)" % records, "Read(/%s/**)" % records])
        self.assertTrue(all(r.startswith("Edit(") for r in rest[:-2]))


class R5PushBlock(Base):
    NO_MAINTENANCE = (("maintenance.auto", "false"), ("gc.auto", "0"))

    def test_r5_origin_by_default(self):
        self.assertEqual(self.compile().git_config,
                         (("remote.origin.pushurl", "agentik-denies-push"),) + self.NO_MAINTENANCE)

    def test_r5_every_remote_passed(self):
        c = self.compile(remotes=("origin", "fork", "origin"))
        self.assertEqual(c.git_config, (("remote.fork.pushurl", "agentik-denies-push"),
                                         ("remote.origin.pushurl", "agentik-denies-push"))
                         + self.NO_MAINTENANCE)

    def test_r5_the_worker_starts_no_maintenance_with_no_remote(self):
        # Review 2 F3, HQ's ruling: pruning and expiry are main's work, so the worker's git
        # starts none, and the server-info setting goes, since nothing then needs it.
        self.assertEqual(self.compile(remotes=()).git_config, self.NO_MAINTENANCE)
        self.assertIn("maintenance.auto", ss.__doc__)
        self.assertNotIn("updateServerInfo", ss.__doc__)

    def test_r5_a_bad_remote_name_fails_closed(self):
        for bad in ("", "a b", "a\nb", 'a"b', "a\\b"):
            with self.subTest(remote=bad), self.assertRaises(ss.SettingsError):
                self.compile(remotes=(bad,))

    def test_r5_the_push_block_stays_out_of_the_document(self):
        self.assertNotIn("agentik-denies-push", json.dumps(self.compile().settings))


# R7's table: three paths (the state folder, the worktree root, a gated tracked path) times
# two ways of reaching them (as given; through a link whose own name is plain, for a tracked
# path a linked folder above it) times seven values its real path holds. A plain cell compiles
# and carries the real path; every other cell raises `SettingsError` naming the path, and no
# document is returned. The cells an earlier test proves are not written twice:
# state/link/plain is test_r3_state_dir_by_its_real_path, worktree/link/plain is
# test_r3_worktree_paths_by_their_real_path, gated/link/plain is
# test_r3_a_link_inside_the_worktree_denies_its_target_and_itself, and state/link/star,
# question_mark and bracket are the three test_r6_* tests.
R7_VALUES = (
    ("plain", ""),
    ("star", "*"),
    ("question_mark", "?"),
    ("bracket", "[1]"),
    ("quote", '"'),
    ("backslash", "\\"),
    ("tab", "\t"),
)
R7_PROVEN = {
    ("state", "link", "plain"), ("worktree", "link", "plain"), ("gated", "link", "plain"),
    ("state", "link", "star"), ("state", "link", "question_mark"),
    ("state", "link", "bracket"),
}


class R7Table(Base):
    def cell(self, row, way, value):
        """Build the cell's inputs; return (kwargs for compile, the real path, the named path)."""
        name = "x%sy" % value
        if row == "state":
            real = os.path.join(self.tmp, name, "agentik")
            os.makedirs(real)
            given = real
            if way == "link":
                given = os.path.join(self.tmp, "plain-state")
                os.symlink(real, given)
            return dict(state_dir=given), real, real
        if row == "worktree":
            real = os.path.join(self.tmp, name)
            os.makedirs(real)
            given = real
            if way == "link":
                given = os.path.join(self.tmp, "plain-worktree")
                os.symlink(real, given)
            kw = dict(worktree=given, patterns=["Makefile"], files=["Makefile"])
            return kw, os.path.join(real, "Makefile"), real
        # A gated tracked path, under the real worktree.
        if way == "given":
            rel = "docs/%s.md" % name
            real = self.at(rel)
            os.makedirs(os.path.dirname(real))
            named = rel
        else:
            folder = os.path.join(self.tmp, name)   # outside the worktree, reached by a link
            os.makedirs(folder)
            os.symlink(folder, self.at("docs"))
            rel = "docs/guide.md"
            real = os.path.join(folder, "guide.md")
            named = folder
        with open(real, "w"):
            pass
        return dict(worktree=self.wt, patterns=["docs/*"], files=[rel]), real, named

    def check_cell(self, row, way, label, value):
        kw, real, named = self.cell(row, way, value)
        if label == "plain":
            c = self.compile(**kw)
            self.assertIn(real, self.deny_write(c))
            self.assertIn("Edit(/%s)" % real, c.settings["permissions"]["deny"])
            return
        out = []
        with self.assertRaises(ss.SettingsError) as caught:
            out.append(self.compile(**kw))
        self.assertEqual(out, [])
        # The message carries the path through %r, so it is matched as repr spells it.
        self.assertIn(repr(named)[1:-1], str(caught.exception))


def _r7_test(row, way, label, value):
    def test(self):
        self.check_cell(row, way, label, value)
    test.__name__ = "test_r7_%s_%s_%s" % (row, way, label)
    return test


for _row in ("state", "worktree", "gated"):
    for _way in ("given", "link"):
        for _label, _value in R7_VALUES:
            if (_row, _way, _label) not in R7_PROVEN:
                _t = _r7_test(_row, _way, _label, _value)
                setattr(R7Table, _t.__name__, _t)


class R8UngatedNames(Base):
    """A path the document does not name never refuses `compile`; the spelling checks (a glob
    character, a leading `~`) hold for the state folder and the gated paths alone."""

    def test_r8_an_ungated_tilde_name_compiles_at_the_top_and_below(self):
        c = self.compile(patterns=["Makefile"], files=FILES + ("~notes.md", "docs/~old.md"))
        dw = self.deny_write(c)
        self.assertIn(self.at("Makefile"), dw)
        self.assertNotIn(self.at("~notes.md"), dw)
        self.assertNotIn(self.at("docs/~old.md"), dw)

    def test_r8_a_tilde_pattern_matches_nothing_and_its_file_compiles(self):
        dw = self.deny_write(self.compile(patterns=["~notes.md", "Makefile"],
                                          files=("Makefile", "~notes.md")))
        self.assertNotIn(self.at("~notes.md"), dw)
        self.assertIn(self.at("Makefile"), dw)

    def test_r8_a_gated_tilde_name_is_refused_with_its_name(self):
        out = []
        with self.assertRaises(ss.SettingsError) as caught:
            out.append(self.compile(patterns=["*.md"], files=("Makefile", "~notes.md")))
        self.assertEqual(out, [])
        self.assertIn("~notes.md", str(caught.exception))

    def test_r8_a_tracked_path_that_is_not_plain_is_still_refused(self):
        for bad in ("/abs/x.md", "./x.md", "a/../x.md", "..", "docs/", ""):
            with self.subTest(path=bad), self.assertRaises(ss.SettingsError):
                self.compile(patterns=["Makefile"], files=("Makefile", bad))


class R9GitEntry(Base):
    """A worker cannot point its worktree at another git directory: the worktree's `.git`
    entry, a file in a linked worktree or a folder in a checkout, is denied by its real path."""

    def test_r9_a_worktree_whose_git_is_a_file_denies_it(self):
        # The pointer a linked worktree holds, written by hand: no git runs here.
        with open(self.at(".git"), "w") as fh:
            fh.write("gitdir: %s\n" % os.path.join(self.tmp, "main", ".git", "worktrees", "wt"))
        c = self.compile()
        dw = self.deny_write(c)
        self.assertIn(self.at(".git"), dw)
        self.assertIn("Edit(/%s)" % self.at(".git"), c.settings["permissions"]["deny"])
        self.assertFalse([p for p in dw if p.startswith(self.wt_link + os.sep)], dw)

    def test_r9_the_probe_pointer_rewrite_is_the_denied_write(self):
        # The reviewer's probe plants a git folder inside the worktree, then rewrites the
        # pointer: the planted folder is the worker's to write, the pointer is not.
        with open(self.at(".git"), "w") as fh:
            fh.write("gitdir: /elsewhere\n")
        dw = self.deny_write(self.compile())
        self.assertIn(self.at(".git"), dw)
        self.assertFalse([p for p in dw if p.startswith(self.at(".cache-x"))], dw)

    def test_r9_a_checkout_whose_git_is_a_folder_denies_the_folder(self):
        os.makedirs(self.at(".git"))
        self.assertIn(self.at(".git"), self.deny_write(self.compile()))

    def test_r9_a_linked_git_entry_denies_itself_and_its_target(self):
        target = os.path.join(self.tmp, "pointer-elsewhere")
        with open(target, "w") as fh:
            fh.write("gitdir: /elsewhere\n")
        os.symlink(target, self.at(".git"))
        dw = self.deny_write(self.compile())
        self.assertIn(self.at(".git"), dw)
        self.assertIn(target, dw)


class R10GitDirectories(Base):
    """R7 and Settled Open 1 (s2-hardening-post-8091, hq ADR 157): `git_dir` and
    `git_common_dir` are required keyword-only real-path inputs, and their twelve git control
    entries join `denyWrite` and `permissions.deny` alongside `<worktree>/.git`."""

    COMMON_ENTRIES = (
        "hooks", "config", "config.worktree", "commondir", "info", "packed-refs", "HEAD",
        "index", "shallow", "refs/heads/main", "refs/tags", "refs/replace",
        "objects/info/alternates", "objects/info/http-alternates",
    )
    WORKTREE_ENTRIES = ("config", "config.worktree", "commondir", "gitdir", "hooks", "locked")

    def test_r10_git_dir_and_git_common_dir_have_no_default(self):
        with self.assertRaises(TypeError):
            ss.compile(self.wt, patterns=[], files=[], state_dir=self.state,
                       git_common_dir=self.git_common)
        with self.assertRaises(TypeError):
            ss.compile(self.wt, patterns=[], files=[], state_dir=self.state,
                       git_dir=self.git_dir)
        with self.assertRaises(TypeError):
            ss.compile(self.wt, self.git_dir, self.git_common, patterns=[], files=[],
                       state_dir=self.state)

    def test_r10_git_dir_and_git_common_dir_pass_real(self):
        with self.assertRaises(ss.SettingsError):
            self.compile(git_dir="relative/gitdir")
        with self.assertRaises(ss.SettingsError):
            self.compile(git_common_dir="relative/common")
        for arg in ("git_dir", "git_common_dir"):
            for bad in ("~/git", "g*d", "g?d", "g[1]d", 'g"d', "g\\d", "g\td"):
                with self.subTest(arg=arg, given=bad), self.assertRaises(ss.SettingsError):
                    full = bad if bad.startswith("~") else os.path.join(self.tmp, bad)
                    self.compile(**{arg: full})
                if not bad.startswith("~"):
                    real = os.path.join(self.tmp, "target-" + arg + "-" + bad)
                    os.makedirs(real, exist_ok=True)
                    plain_link = os.path.join(self.tmp, "link-" + arg + "-%d" % abs(hash(bad)))
                    if os.path.lexists(plain_link):
                        os.unlink(plain_link)
                    os.symlink(real, plain_link)
                    with self.subTest(arg=arg, target=bad), self.assertRaises(ss.SettingsError):
                        self.compile(**{arg: plain_link})

    def test_r10_linked_worktree_emits_all_git_entries_whether_present_or_absent(self):
        c = self.compile(patterns=[])
        dw = self.deny_write(c)
        perms = c.settings["permissions"]["deny"]
        self.assertIn(self.at(".git"), dw)
        for rel in self.COMMON_ENTRIES:
            want = os.path.join(self.git_common, rel)
            self.assertIn(want, dw)
            self.assertIn("Edit(/%s)" % want, perms)
        for rel in self.WORKTREE_ENTRIES:
            want = os.path.join(self.git_dir, rel)
            self.assertIn(want, dw)
            self.assertIn("Edit(/%s)" % want, perms)
        for link_prefix in (self.git_common_link + os.sep, self.git_dir_link + os.sep):
            self.assertFalse([p for p in dw if p.startswith(link_prefix)], dw)
        # Worker commit paths remain open.
        for writable in (
            os.path.join(self.git_common, "objects"),
            os.path.join(self.git_common, "refs", "heads", "work"),
            os.path.join(self.git_dir, "index"),
            os.path.join(self.git_dir, "HEAD"),
            os.path.join(self.git_dir, "ORIG_HEAD"),
            os.path.join(self.git_common, "objects", "info"),
            os.path.join(self.git_common, "objects", "info", "packs"),
            os.path.join(self.git_common, "logs", "refs", "heads", "work"),
            os.path.join(self.git_common, "worktrees"),
            self.git_dir,
        ):
            self.assertNotIn(writable, dw)

    def test_r10_main_log_is_denied_where_its_folder_stands(self):
        # Review 2 F2: the move-blocking rules refuse the creation of each folder above a
        # denied path, so where `<common>/logs/refs/heads` is absent main's log is left out.
        log = os.path.join(self.git_common, "logs", "refs", "heads", "main")
        dw = self.deny_write(self.compile(patterns=[]))
        self.assertNotIn(log, dw)
        self.assertFalse([p for p in dw if "/logs" in p], dw)
        os.makedirs(os.path.dirname(log))
        self.assertIn(log, self.deny_write(self.compile(patterns=[])))

    def test_r10_each_other_registration_is_denied_whole_and_the_own_is_not(self):
        # Brief 3 item 3 (read A2 finding 2): each registration that stands under
        # `<common>/worktrees` when the document is compiled, a folder, a file or a link
        # (denied as itself and as its target), but the worker's own.
        regs = os.path.join(self.git_common, "worktrees")
        os.makedirs(os.path.join(regs, "other"))
        with open(os.path.join(regs, "stray"), "w") as fh:
            fh.write("")
        elsewhere = os.path.join(self.tmp, "elsewhere-registration")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(regs, "linked"))
        c = self.compile(patterns=[])
        dw, perms = self.deny_write(c), c.settings["permissions"]["deny"]
        for want in (os.path.join(regs, "other"), os.path.join(regs, "stray"),
                     os.path.join(regs, "linked"), elsewhere):
            self.assertIn(want, dw)
            self.assertIn("Edit(/%s)" % want, perms)
        self.assertNotIn(self.git_dir, dw)
        self.assertNotIn(regs, dw)
        # A link that names the worker's own registration is its own, and stays writable.
        os.symlink(self.git_dir, os.path.join(regs, "alias"))
        self.assertNotIn(os.path.join(regs, "alias"), self.deny_write(self.compile(patterns=[])))

    def test_r10_a_registration_linked_to_the_workers_own_folders_is_denied_as_its_name(self):
        # Review 2 F4: a link under `worktrees/` whose target is the worker's git folder or
        # worktree, a folder above one or a path inside one, is denied as itself alone.
        regs = os.path.join(self.git_common, "worktrees")
        logs = os.path.join(self.git_dir, "logs")
        os.makedirs(logs)
        targets = {"to-regs": regs, "to-common": self.git_common, "to-logs": logs,
                   "to-wt": self.wt, "to-above": self.tmp, "to-root": "/"}
        for name, target in targets.items():
            os.symlink(target, os.path.join(regs, name))
        dw = self.deny_write(self.compile(patterns=[]))
        for name, target in targets.items():
            with self.subTest(link=name):
                self.assertIn(os.path.join(regs, name), dw)
                self.assertNotIn(target, dw)
        self.assertNotIn(self.git_dir, dw)

    def test_r10_a_registration_named_as_a_glob_fails_closed_and_the_message_names_it(self):
        path = os.path.join(self.git_common, "worktrees", "a[b")
        os.makedirs(path)
        with self.assertRaises(ss.SettingsError) as cm:
            self.compile(patterns=[])
        self.assertIn(repr(path), str(cm.exception))

    def test_r10_no_registrations_folder_gives_none_and_an_unlistable_one_fails_closed(self):
        dot_git = self.at(".git")
        os.makedirs(dot_git)
        dw = self.deny_write(self.compile(git_dir=dot_git, git_common_dir=dot_git, patterns=[]))
        self.assertFalse([p for p in dw if "/worktrees" in p], dw)

        def denied(path):
            raise PermissionError(13, "Permission denied", path)
        with mock.patch.object(os, "listdir", denied), self.assertRaises(ss.SettingsError):
            self.compile(patterns=[])

    def test_r10_a_main_checkout_denies_every_registration(self):
        dot_git = self.at(".git")
        os.makedirs(os.path.join(dot_git, "worktrees", "one"))
        dw = self.deny_write(self.compile(git_dir=dot_git, git_common_dir=dot_git, patterns=[]))
        self.assertIn(os.path.join(dot_git, "worktrees", "one"), dw)

    def test_r10_linked_entries_in_git_dirs_deny_both_node_and_target(self):
        ext_hooks = os.path.join(self.tmp, "shared-hooks")
        ext_refs = os.path.join(self.tmp, "shared-refs")
        ext_wt_cfg = os.path.join(self.tmp, "shared-wt-config")
        os.makedirs(ext_hooks)
        os.makedirs(os.path.join(ext_refs, "heads"))
        with open(ext_wt_cfg, "w") as fh:
            fh.write("")
        os.symlink(ext_hooks, os.path.join(self.git_common, "hooks"))
        os.symlink(ext_refs, os.path.join(self.git_common, "refs"))
        os.symlink(ext_wt_cfg, os.path.join(self.git_dir, "config.worktree"))
        dw = self.deny_write(self.compile(patterns=[]))
        self.assertIn(os.path.join(self.git_common, "hooks"), dw)
        self.assertIn(ext_hooks, dw)
        self.assertIn(os.path.join(ext_refs, "heads", "main"), dw)
        self.assertIn(os.path.join(ext_refs, "tags"), dw)
        self.assertIn(os.path.join(self.git_dir, "config.worktree"), dw)
        self.assertIn(ext_wt_cfg, dw)

    def test_r10_main_checkout_with_git_folder_emits_all_entries_sorted_without_duplicates(self):
        dot_git = self.at(".git")
        os.makedirs(dot_git)
        a = self.compile(worktree=self.wt, git_dir=dot_git, git_common_dir=dot_git, patterns=[])
        b = self.compile(worktree=self.wt, git_dir=dot_git, git_common_dir=dot_git, patterns=[])
        dw = self.deny_write(a)
        self.assertEqual(dw, sorted(set(dw)))
        self.assertEqual(json.dumps(a.settings, sort_keys=True),
                         json.dumps(b.settings, sort_keys=True))
        self.assertIn(dot_git, dw)
        for rel in set(self.COMMON_ENTRIES) | set(self.WORKTREE_ENTRIES):
            self.assertIn(os.path.join(dot_git, rel), dw)

    def test_r10_docstring_names_the_denied_git_entries(self):
        doc = ss.__doc__ or ""
        for entry in ("hooks", "config", "config.worktree", "info", "packed-refs", "HEAD",
                      "refs/heads/main", "refs/tags", "commondir", "gitdir",
                      "logs/refs/heads/main", "objects/info/alternates",
                      "objects/info/http-alternates", "`worktrees/`", "locked", "ORIG_HEAD"):
            self.assertIn(entry, doc)


if __name__ == "__main__":
    unittest.main()
