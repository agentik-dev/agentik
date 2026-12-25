"""Row J4 (`s3-content-external-postures`): tests for R1, R2, and R3 in `agentik_core`.

Covers:
- R1: `repo_config.py` `content:` schema (`protect_design`, `allow_write`, `check_timeout_sec`).
- R2: `content_fence.py` 3-plane fence, deepest-existing-parent realpath, `**` segment globbing,
      read-only shell validators, git diff/status screen, Draft 155 instruction-file check,
      and bounded `run_foreground_check` with 0 detached worktrees.
- R3: `external_target.py` `<product-repo>/targets/<name>/` resolution via git common-dir realpath
      from root/subdir/worktree, ambiguity exit 2, non-network config enforcement, zero writes,
      and live uncached porcelain verification of 0 suite/`.augment/` files.
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from tests._timing import scaled  # noqa: E402
from agentik_core import repo_config  # noqa: E402
from agentik_core.repo_config import RepoConfigError, main as repo_config_main, read as read_repo_config  # noqa: E402
from agentik_core.content_fence import (  # noqa: E402
    ContentFence,
    glob_match,
    is_readonly_validator,
    normalize_repo_path,
    run_foreground_check,
    screen_git_changes,
    validate_instruction_files,
)
from agentik_core.external_target import (  # noqa: E402
    ExternalTargetError,
    git_common_dir,
    git_toplevel,
    main as external_target_main,
    resolve_external_target,
    verify_external_clean,
)


def _clean_git_env():
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
    }


def _git(cwd, *args):
    proc = subprocess.run(
        ["git", "-C", cwd, *args],
        capture_output=True,
        text=True,
        env=_clean_git_env(),
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(path):
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "Test Bot")
    _git(path, "config", "user.email", "test" + "@" + "example.invalid")


def _write_file(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


class _TempRepoMixin(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="j4-core-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write_cfg(self, repo, text):
        return _write_file(os.path.join(repo, ".claude", "agentik", "config.yaml"), text)


class TestR1RepoConfigContentSchema(_TempRepoMixin):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "site-content")
        os.makedirs(self.repo)
        self.cfg_path = os.path.join(self.repo, ".claude", "agentik", "config.yaml")

    def _refused(self, text, expected_line, expected_word):
        self.write_cfg(self.repo, text)
        with self.assertRaises(RepoConfigError) as cm:
            read_repo_config(self.repo)
        err = cm.exception
        self.assertEqual(err.path, self.cfg_path)
        self.assertEqual(err.line, expected_line, str(err))
        self.assertIn(expected_word, err.reason)
        self.assertTrue(str(err).startswith(f"{self.cfg_path}:{expected_line}: "), str(err))

        out, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(stderr):
            rc = repo_config_main([self.repo])
        self.assertEqual((rc, out.getvalue()), (2, ""))
        self.assertTrue(stderr.getvalue().startswith(f"{self.cfg_path}:{expected_line}: "), stderr.getvalue())

    def test_content_block_valid_with_all_keys(self):
        self.write_cfg(
            self.repo,
            "schema: agentik.repo/1\n"
            "role: content\n"
            "content:\n"
            "  protect_design:\n"
            "    - design/**\n"
            "    - styles/*.css\n"
            "  allow_write:\n"
            "    - content/**/*.md\n"
            "  check_timeout_sec: 45\n",
        )
        rc = read_repo_config(self.repo)
        self.assertEqual(rc.posture, "content")
        self.assertEqual(rc.content["protect_design"], ["design/**", "styles/*.css"])
        self.assertEqual(rc.content["allow_write"], ["content/**/*.md"])
        self.assertEqual(rc.content["check_timeout_sec"], 45)

    def test_content_defaults_when_omitted_or_empty(self):
        self.write_cfg(self.repo, "schema: agentik.repo/1\nrole: content\n")
        rc = read_repo_config(self.repo)
        self.assertEqual(rc.content["protect_design"], [])
        self.assertEqual(rc.content["allow_write"], [])
        self.assertEqual(rc.content["check_timeout_sec"], 120)

        self.write_cfg(self.repo, "schema: agentik.repo/1\nrole: content\ncontent:\n")
        rc2 = read_repo_config(self.repo)
        self.assertEqual(rc2.content["check_timeout_sec"], 120)

    def test_content_before_role_is_accepted_when_role_content(self):
        self.write_cfg(
            self.repo,
            "content:\n"
            "  check_timeout_sec: 5\n"
            "schema: agentik.repo/1\n"
            "role: content\n",
        )
        rc = read_repo_config(self.repo)
        self.assertEqual(rc.content["check_timeout_sec"], 5)

    def test_content_timeout_bounds_5_to_600(self):
        for val in (5, 120, 600):
            with self.subTest(val=val):
                self.write_cfg(
                    self.repo,
                    f"schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: {val}\n",
                )
                self.assertEqual(read_repo_config(self.repo).content["check_timeout_sec"], val)

        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: 4\n",
            4,
            "5",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: 601\n",
            4,
            "600",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: true\n",
            4,
            "integer",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: false\n",
            4,
            "integer",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: '120'\n",
            4,
            "integer",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: 12.5\n",
            4,
            "integer",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: null\n",
            4,
            "integer",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec:\n",
            4,
            "integer",
        )

    def test_content_refused_outside_role_content(self):
        self._refused(
            "schema: agentik.repo/1\nrole: product\ncontent:\n  check_timeout_sec: 60\n",
            3,
            "content",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: managed\ncontent:\n  check_timeout_sec: 60\n",
            3,
            "content",
        )
        self._refused(
            "content:\n  check_timeout_sec: 60\n",
            1,
            "content",
        )

    def test_content_unknown_key_and_wrong_types_refused(self):
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent: flat\n",
            3,
            "mapping",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  unknown_opt: 1\n",
            4,
            "unknown key",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  protect_design: '*.css'\n",
            4,
            "list",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  protect_design:\n    - 42\n",
            5,
            "glob",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  allow_write:\n    - true\n",
            5,
            "glob",
        )
        for bad_glob in ("/design/**", "~/design/**", "../design/**", "design/../theme/**", ".", "./"):
            with self.subTest(bad_glob=bad_glob):
                self._refused(
                    f"schema: agentik.repo/1\nrole: content\ncontent:\n  protect_design:\n    - '{bad_glob}'\n",
                    5,
                    "repo-relative glob",
                )

    def test_parser_limits_preserved_with_content(self):
        self.assertEqual(repo_config.MAX_DEPTH, 64)
        self.assertEqual(repo_config.MAX_DIGITS, 4000)
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  check_timeout_sec: " + "9" * 4001 + "\n",
            4,
            "digits",
        )
        self._refused(
            "schema: agentik.repo/1\nrole: content\ncontent:\n  protect_design:\n    - a\x07b\n",
            5,
            "U+0007",
        )


class TestR2ContentFenceAndDraft155(_TempRepoMixin):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "content-site")
        _init_git_repo(self.repo)
        self.write_cfg(
            self.repo,
            "schema: agentik.repo/1\n"
            "role: content\n"
            "content:\n"
            "  protect_design:\n"
            "    - design/**\n"
            "    - content/protected/*.md\n"
            "  allow_write:\n"
            "    - content/**/*.md\n"
            "  check_timeout_sec: %d\n" % int(scaled(10)),
        )
        _write_file(os.path.join(self.repo, ".claude", "edit-gates"), "CLAUDE.md\nscripts/deploy.sh\n")
        _write_file(os.path.join(self.repo, "CLAUDE.md"), "# Site instructions\n")
        _write_file(os.path.join(self.repo, "design", "theme.css"), "body {}\n")
        _write_file(os.path.join(self.repo, "content", "posts", "hello.md"), "# Hello\n")
        _write_file(os.path.join(self.repo, "content", "protected", "lock.md"), "# Lock\n")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-q", "-m", "initial")

    def test_segment_aware_double_star_globbing(self):
        self.assertTrue(glob_match("content/index.md", "content/*.md"))
        self.assertFalse(glob_match("content/sub/index.md", "content/*.md"))
        self.assertTrue(glob_match("content/index.md", "content/**/*.md"))
        self.assertTrue(glob_match("content/sub/index.md", "content/**/*.md"))
        self.assertTrue(glob_match("content/a/b/c.md", "content/**/*.md"))
        self.assertFalse(glob_match("content/a/b/c.css", "content/**/*.md"))
        self.assertTrue(glob_match("CLAUDE.md", "**/CLAUDE.md"))
        self.assertTrue(glob_match("sub/CLAUDE.md", "**/CLAUDE.md"))
        self.assertTrue(glob_match("design/tokens/color.css", "design/**"))
        self.assertTrue(glob_match("a/b", "a/**/b"))
        self.assertTrue(glob_match("a/x/y/b", "a/**/b"))
        self.assertFalse(glob_match("a/xb", "a/**/b"))
        # POSIX literal backslash and trailing whitespace stay inside single segment
        self.assertTrue(glob_match("design/evil\\x.css", "design/*.css"))
        self.assertFalse(glob_match("content/evil.md   ", "content/*.md"))

    def test_three_plane_precedence(self):
        fence = ContentFence.from_repo(self.repo)

        # Plane 1: edit-gated paths always denied (even if allow_write covers everything)
        d_claude = fence.check_write("CLAUDE.md")
        self.assertFalse(d_claude.allowed)
        self.assertEqual(d_claude.plane, "plane1_edit_gates")

        d_deploy = fence.check_write("scripts/deploy.sh")
        self.assertFalse(d_deploy.allowed)
        self.assertEqual(d_deploy.plane, "plane1_edit_gates")

        d_cfg = fence.check_write(".claude/agentik/config.yaml")
        self.assertFalse(d_cfg.allowed)
        self.assertEqual(d_cfg.plane, "plane1_edit_gates")

        # Plane 2 beats Plane 3: content/protected/lock.md matches BOTH protect_design and allow_write
        d_prot = fence.check_write("content/protected/lock.md")
        self.assertFalse(d_prot.allowed)
        self.assertEqual(d_prot.plane, "plane2_protect_design")

        d_design = fence.check_write("design/theme.css")
        self.assertFalse(d_design.allowed)
        self.assertEqual(d_design.plane, "plane2_protect_design")

        # Plane 3: allowed inside allow_write, denied outside
        d_ok = fence.check_write("content/posts/hello.md")
        self.assertTrue(d_ok.allowed)
        self.assertIsNone(d_ok.plane)

        d_new = fence.check_write("content/new-section/nested/post.md")
        self.assertTrue(d_new.allowed)

        d_out = fence.check_write("README.md")
        self.assertFalse(d_out.allowed)
        self.assertEqual(d_out.plane, "plane3_allow_write")

    def test_empty_allow_write_allows_non_protected_paths(self):
        fence = ContentFence(
            self.repo,
            protect_design=("design/**",),
            allow_write=(),
        )
        self.assertTrue(fence.check_write("README.md").allowed)
        self.assertFalse(fence.check_write("design/a.css").allowed)
        self.assertFalse(fence.check_write("CLAUDE.md").allowed)
        d_git = fence.check_write(".git/hooks/pre-commit")
        self.assertFalse(d_git.allowed)
        self.assertEqual(d_git.plane, "plane1_edit_gates")

    def test_edit_gates_fail_closed_and_symlink_target_protected(self):
        # Symlinked .claude/edit-gates protects both the link and its resolved target
        eg_repo = os.path.join(self.tmp, "eg-sym")
        _init_git_repo(eg_repo)
        self.write_cfg(
            eg_repo,
            "schema: agentik.repo/1\nrole: content\ncontent:\n  allow_write:\n    - content/**\n",
        )
        _write_file(os.path.join(eg_repo, "content", "gates.txt"), "locked.txt\n")
        os.symlink("../content/gates.txt", os.path.join(eg_repo, ".claude", "edit-gates"))
        fence_sym = ContentFence.from_repo(eg_repo)
        d_backing = fence_sym.check_write("content/gates.txt")
        self.assertFalse(d_backing.allowed)
        self.assertEqual(d_backing.plane, "plane1_edit_gates")

        # Invalid pattern in .claude/edit-gates fails closed on Plane 1
        os.unlink(os.path.join(eg_repo, ".claude", "edit-gates"))
        _write_file(os.path.join(eg_repo, ".claude", "edit-gates"), "/content/bad-abs.md\n")
        fence_bad = ContentFence.from_repo(eg_repo)
        d_closed = fence_bad.check_write("content/ok.md")
        self.assertFalse(d_closed.allowed)
        self.assertEqual(d_closed.plane, "plane1_edit_gates")
        self.assertIn("fail-closed", d_closed.reason)

        # Escaping .claude/edit-gates symlink fails closed on Plane 1
        outside_gates = _write_file(os.path.join(self.tmp, "outside-gates.txt"), "")
        os.unlink(os.path.join(eg_repo, ".claude", "edit-gates"))
        os.symlink(outside_gates, os.path.join(eg_repo, ".claude", "edit-gates"))
        fence_esc = ContentFence.from_repo(eg_repo)
        self.assertFalse(fence_esc.check_write("content/ok.md").allowed)

    def test_deepest_existing_parent_realpath_symlink_escape_denied(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.repo, "content", "escape-dir"))
        os.symlink(
            os.path.join(self.repo, "design", "theme.css"),
            os.path.join(self.repo, "content", "posts", "sneaky.md"),
        )
        fence = ContentFence.from_repo(self.repo)

        # Non-existent file under symlink pointing outside repo root
        d_ext = fence.check_write("content/escape-dir/deep/new.md")
        self.assertFalse(d_ext.allowed)
        self.assertEqual(d_ext.plane, "escape")

        # Symlink inside allow_write pointing to protect_design file
        d_design_link = fence.check_write("content/posts/sneaky.md")
        self.assertFalse(d_design_link.allowed)
        self.assertEqual(d_design_link.plane, "plane2_protect_design")

        # Non-existent traversal path escaping allow_write into protect_design
        d_nonexist_trav = fence.check_write("content/posts/sub/../../../design/new.css")
        self.assertFalse(d_nonexist_trav.allowed)
        self.assertEqual(d_nonexist_trav.plane, "plane2_protect_design")

        # Dangling symlink inside allow_write pointing into protect_design
        os.symlink(
            "../../design/future.css",
            os.path.join(self.repo, "content", "posts", "dangling_theme.md"),
        )
        d_dangling = fence.check_write("content/posts/dangling_theme.md")
        self.assertFalse(d_dangling.allowed)
        self.assertEqual(d_dangling.plane, "plane2_protect_design")

        # Dot-dot escape
        resolved, rel = normalize_repo_path(self.repo, "content/../../outside/file.md")
        self.assertIsNone(rel)
        self.assertTrue(resolved.startswith(outside))
        self.assertFalse(fence.check_write("content/../../outside/file.md").allowed)

    def test_readonly_shell_validator_and_git_screen(self):
        self.assertTrue(is_readonly_validator("git status"))
        self.assertTrue(is_readonly_validator("git diff --stat"))
        self.assertTrue(is_readonly_validator(["ls", "-la", "content"]))
        self.assertTrue(is_readonly_validator("grep -rn hello content | wc -l"))
        self.assertTrue(is_readonly_validator("find content -name '*.md'"))

        self.assertFalse(is_readonly_validator("echo hack > CLAUDE.md"))
        self.assertFalse(is_readonly_validator("tee design/theme.css"))
        self.assertFalse(is_readonly_validator("rm -f content/posts/hello.md"))
        self.assertFalse(is_readonly_validator("find content -delete"))
        self.assertFalse(is_readonly_validator("git reset --hard HEAD"))
        self.assertFalse(is_readonly_validator("sed -i '' 's/a/b/' design/theme.css"))
        self.assertFalse(is_readonly_validator("env rm -rf CLAUDE.md"))
        self.assertFalse(is_readonly_validator("command rm -rf CLAUDE.md"))
        self.assertFalse(is_readonly_validator("cat <(rm -rf CLAUDE.md)"))
        self.assertFalse(is_readonly_validator("./cat"))
        self.assertFalse(is_readonly_validator("/tmp/evil/ls"))
        self.assertFalse(is_readonly_validator("git diff --output=CLAUDE.md"))
        self.assertFalse(is_readonly_validator("git --config-env=core.pager=EVIL log"))
        self.assertFalse(is_readonly_validator("markdownlint --fix CLAUDE.md"))
        self.assertFalse(is_readonly_validator("xmllint --output CLAUDE.md a.xml"))
        self.assertFalse(is_readonly_validator("uniq a.txt CLAUDE.md"))
        self.assertFalse(is_readonly_validator("rg --pre /bin/rm hello content"))
        # Row s3-content-external-postures-2 R4: `env` is refused in every form.
        self.assertFalse(is_readonly_validator("env LC_ALL=C grep -rn hello content"))
        self.assertTrue(is_readonly_validator("command -v rg"))
        self.assertTrue(is_readonly_validator("/usr/bin/grep hello CLAUDE.md"))

        # Clean tree passes screen
        res_clean = screen_git_changes(self.repo)
        self.assertTrue(res_clean.ok)
        self.assertEqual(res_clean.violations, ())

        # Allowed edit passes screen
        _write_file(os.path.join(self.repo, "content", "posts", "hello.md"), "# Updated\n")
        self.assertTrue(screen_git_changes(self.repo).ok)

        # Shell-written design edit is caught by screen
        _write_file(os.path.join(self.repo, "design", "theme.css"), "body { color: red; }\n")
        res_bad = screen_git_changes(self.repo)
        self.assertFalse(res_bad.ok)
        self.assertEqual(len(res_bad.violations), 1)
        self.assertEqual(res_bad.violations[0].plane, "plane2_protect_design")

        # Broken .git fails closed instead of returning ok=True
        broken = os.path.join(self.tmp, "broken-git")
        os.makedirs(broken)
        self.write_cfg(broken, "schema: agentik.repo/1\nrole: content\n")
        _write_file(os.path.join(broken, ".git"), "gitdir: /nonexistent/gitdir\n")
        res_err = screen_git_changes(broken)
        self.assertFalse(res_err.ok)
        self.assertEqual(res_err.violations[0].plane, "git_error")

    def test_draft_155_instruction_file_symlink_matrix(self):
        def make_case(name, role_yaml):
            d = os.path.join(self.tmp, f"d155-{name}")
            os.makedirs(d)
            if role_yaml is not None:
                self.write_cfg(d, role_yaml)
            return d

        content_yaml = "schema: agentik.repo/1\nrole: content\n"
        managed_yaml = "schema: agentik.repo/1\nrole: managed\n"
        product_yaml = "schema: agentik.repo/1\nrole: product\n"

        # 1. Allowed exception: role: content, no ledger, exact readlink("AGENTS.md") == "CLAUDE.md", exact-case regular CLAUDE.md
        d_ok = make_case("allowed", content_yaml)
        _write_file(os.path.join(d_ok, "CLAUDE.md"), "# ok\n")
        os.symlink("CLAUDE.md", os.path.join(d_ok, "AGENTS.md"))
        r_ok = validate_instruction_files(d_ok)
        self.assertTrue(r_ok.ok, r_ok.errors)
        self.assertTrue(r_ok.agents_is_allowed_symlink)

        # 2. Regular files pass in managed/product/unconfigured
        for tag, yml in (("reg-managed", managed_yaml), ("reg-product", product_yaml), ("reg-unconf", None)):
            d = make_case(tag, yml)
            _write_file(os.path.join(d, "CLAUDE.md"), "# c\n")
            _write_file(os.path.join(d, "AGENTS.md"), "# a\n")
            r = validate_instruction_files(d)
            self.assertTrue(r.ok, r.errors)
            self.assertFalse(r.agents_is_allowed_symlink)

        # 3. Refused for non-content roles (managed, product, unconfigured)
        for tag, yml in (("sym-managed", managed_yaml), ("sym-product", product_yaml), ("sym-unconf", None)):
            d = make_case(tag, yml)
            _write_file(os.path.join(d, "CLAUDE.md"), "# c\n")
            os.symlink("CLAUDE.md", os.path.join(d, "AGENTS.md"))
            self.assertFalse(validate_instruction_files(d).ok, tag)

        # 4. Refused when ledger file or ledger folder exists (case-insensitive)
        ledger_lo = "decision" + "s"
        ledger_hi = ledger_lo.upper()
        for tag, item, is_dir in (
            ("ledger-upper", ledger_hi + ".md", False),
            ("ledger-lower", ledger_lo + ".md", False),
            ("ledger-dir-lower", ledger_lo, True),
            ("ledger-dir-upper", ledger_hi, True),
        ):
            d = make_case(tag, content_yaml)
            _write_file(os.path.join(d, "CLAUDE.md"), "# c\n")
            if is_dir:
                os.makedirs(os.path.join(d, item))
            else:
                _write_file(os.path.join(d, item), "# ledger\n")
            os.symlink("CLAUDE.md", os.path.join(d, "AGENTS.md"))
            self.assertFalse(validate_instruction_files(d).ok, tag)

        # 5. Refused when readlink text is not exact "CLAUDE.md"
        for tag, link_text in (("dot-slash", "./CLAUDE.md"), ("lower-link", "claude.md")):
            d = make_case(tag, content_yaml)
            _write_file(os.path.join(d, "CLAUDE.md"), "# c\n")
            os.symlink(link_text, os.path.join(d, "AGENTS.md"))
            self.assertFalse(validate_instruction_files(d).ok, tag)

        # 6. Refused when CLAUDE.md is itself a symlink
        d_chain = make_case("claude-sym", content_yaml)
        _write_file(os.path.join(d_chain, "REAL.md"), "# real\n")
        os.symlink("REAL.md", os.path.join(d_chain, "CLAUDE.md"))
        os.symlink("CLAUDE.md", os.path.join(d_chain, "AGENTS.md"))
        self.assertFalse(validate_instruction_files(d_chain).ok)

        # 7. Refused when CLAUDE.md exists only in wrong case (claude.md)
        d_wrong_case = make_case("wrong-case", content_yaml)
        _write_file(os.path.join(d_wrong_case, "claude.md"), "# lower\n")
        os.symlink("CLAUDE.md", os.path.join(d_wrong_case, "AGENTS.md"))
        self.assertFalse(validate_instruction_files(d_wrong_case).ok)

        # 8. Refused when CLAUDE.md is missing
        d_missing = make_case("missing-claude", content_yaml)
        os.symlink("CLAUDE.md", os.path.join(d_missing, "AGENTS.md"))
        self.assertFalse(validate_instruction_files(d_missing).ok)

    def test_foreground_check_bounded_timeout_and_zero_worktrees(self):
        before_wt = _git(self.repo, "worktree", "list", "--porcelain")
        ok_res = run_foreground_check(self.repo, [sys.executable, "-c", "print('ok')"], timeout_sec=scaled(scaled(5)))
        self.assertTrue(ok_res.ok)
        self.assertEqual(ok_res.returncode, 0)
        self.assertFalse(ok_res.timed_out)
        self.assertEqual(ok_res.worktrees_created, 0)
        self.assertIn("ok", ok_res.stdout)
        self.assertEqual(_git(self.repo, "worktree", "list", "--porcelain"), before_wt)

        # Timeout enforcement (bounded, fast test with 0.3s)
        to_res = run_foreground_check(
            self.repo,
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout_sec=0.3,
        )
        self.assertFalse(to_res.ok)
        self.assertTrue(to_res.timed_out)
        self.assertEqual(to_res.returncode, 124)
        self.assertEqual(to_res.worktrees_created, 0)

        # Config check_timeout_sec clamps caller timeout_sec (the repo's is int(scaled(10)))
        clamped = run_foreground_check(self.repo, [sys.executable, "-c", "print('fast')"], timeout_sec=120)
        self.assertTrue(clamped.ok)
        self.assertEqual(clamped.timeout_sec, int(scaled(10)))

        for bad_to in (0, -1, True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                run_foreground_check(self.repo, [sys.executable, "-c", "pass"], timeout_sec=bad_to)

        # Corrupt config.yaml propagates RepoConfigError rather than failing open without fence
        bad_cfg_repo = os.path.join(self.tmp, "bad-cfg-fg")
        _init_git_repo(bad_cfg_repo)
        self.write_cfg(bad_cfg_repo, "schema: agentik.repo/1\nrole: content\ncontent: {bad: 1}\n")
        with self.assertRaises(RepoConfigError):
            run_foreground_check(bad_cfg_repo, [sys.executable, "-c", "pass"], timeout_sec=5)


class TestR3ExternalTargetDriver(_TempRepoMixin):
    def setUp(self):
        super().setUp()
        self.product = os.path.join(self.tmp, "product-one")
        self.ext = os.path.join(self.tmp, "ext-app")
        self.ext_wt = os.path.join(self.tmp, "ext-app-wt")
        _init_git_repo(self.product)
        _init_git_repo(self.ext)

        _write_file(os.path.join(self.ext, "src", "app.py"), "print('hi')\n")
        _git(self.ext, "add", ".")
        _git(self.ext, "commit", "-q", "-m", "init ext")
        _git(self.ext, "worktree", "add", "-q", self.ext_wt, "-b", "feat-wt")

        self.write_cfg(
            self.product,
            "schema: agentik.repo/1\n"
            "role: product\n"
            "targets:\n"
            "  ext-app:\n"
            f"    repo: {self.ext}\n"
            "    branch: main\n"
            "    checks: make test\n",
        )
        _write_file(
            os.path.join(self.product, "targets", "ext-app", "prompt.md"),
            "External target rules: stay clean.\n",
        )
        _write_file(
            os.path.join(self.product, "targets", "ext-app", "config.yaml"),
            "check_timeout_sec: 90\nbranch: main\n",
        )

    def test_resolves_from_root_subdir_and_worktree_via_common_dir(self):
        subdir = os.path.join(self.ext, "src")
        wt_subdir = os.path.join(self.ext_wt, "src")
        common = git_common_dir(self.ext)
        self.assertEqual(git_common_dir(subdir), common)
        self.assertEqual(git_common_dir(self.ext_wt), common)
        self.assertEqual(git_common_dir(wt_subdir), common)

        for loc in (self.ext, subdir, self.ext_wt, wt_subdir):
            with self.subTest(loc=loc):
                t = resolve_external_target(loc, product_roots=[self.product])
                self.assertIsNotNone(t)
                self.assertEqual(t.name, "ext-app")
                self.assertEqual(t.product_root, self.product)
                self.assertIn("stay clean", t.prompt_text)
                self.assertEqual(t.config["check_timeout_sec"], 90)

    def test_the_toplevel_is_git_s_answer_less_one_line_feed(self):
        """Row s3-config-flow-to-block R8: every other blank of the top's name is the name's."""
        for name in ("plain", "ends in a blank ", "ends in two  ", "a tab\t", "a feed\n", "two feeds\n\n",
                     "a return\r", " leads", "\t leads", "in\nside", " both \n"):
            with self.subTest(name=name):
                top = os.path.join(os.path.realpath(self.tmp), "tops", name)
                _init_git_repo(top)
                below = os.path.join(top, " a ")
                os.makedirs(below)
                for folder in (top, below):
                    self.assertEqual(git_toplevel(folder), top)
        self.assertIsNone(git_toplevel(os.path.join(self.tmp, "tops")))
        self.assertIsNone(git_toplevel(""))

    def test_unconfigured_checkout_without_matching_target_returns_none(self):
        other = os.path.join(self.tmp, "other-repo")
        _init_git_repo(other)
        self.assertIsNone(resolve_external_target(other, product_roots=[self.product]))

    def test_ambiguous_product_root_match_exits_2(self):
        product2 = os.path.join(self.tmp, "product-two")
        _init_git_repo(product2)
        self.write_cfg(
            product2,
            "schema: agentik.repo/1\n"
            "role: product\n"
            "targets:\n"
            "  dup-app:\n"
            f"    repo: {self.ext}\n",
        )
        _write_file(os.path.join(product2, "targets", "dup-app", "prompt.md"), "dup\n")

        with self.assertRaises(ExternalTargetError) as cm:
            resolve_external_target(self.ext, product_roots=[self.product, product2])
        self.assertEqual(cm.exception.exit_code, 2)
        self.assertIn("ambiguous", str(cm.exception).lower())

        out, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(stderr):
            rc = external_target_main([self.ext, "--product-root", self.product, "--product-root", product2])
        self.assertEqual(rc, 2)
        self.assertIn("ambiguous", stderr.getvalue().lower())

    def test_refuses_forbidden_network_and_billing_keys_with_file_line(self):
        cfg = _write_file(
            os.path.join(self.product, "targets", "ext-app", "config.yaml"),
            "branch: main\napi_proxy_url: https://proxy.example.invalid\n",
        )
        with self.assertRaises(ExternalTargetError) as cm:
            resolve_external_target(self.ext, product_roots=[self.product])
        self.assertEqual(cm.exception.exit_code, 2)
        self.assertIn(f"{cfg}:2:", str(cm.exception))

        _write_file(cfg, "branch: main\nspend_cap_usd: 50\n")
        with self.assertRaises(ExternalTargetError) as cm2:
            resolve_external_target(self.ext, product_roots=[self.product])
        self.assertEqual(cm2.exception.exit_code, 2)
        self.assertIn(f"{cfg}:2:", str(cm2.exception))

        _write_file(cfg, "branch: main\napi-proxy-url: https://proxy.example.invalid\n")
        with self.assertRaises(ExternalTargetError) as cm3:
            resolve_external_target(self.ext, product_roots=[self.product])
        self.assertEqual(cm3.exception.exit_code, 2)
        self.assertIn(f"{cfg}:2:", str(cm3.exception))

    def test_refuses_targets_dir_symlink_escaping_product_root(self):
        outside_targets = os.path.join(self.tmp, "outside-targets")
        _write_file(os.path.join(outside_targets, "ext-app", "prompt.md"), "escaped\n")
        shutil.rmtree(os.path.join(self.product, "targets"))
        os.symlink(outside_targets, os.path.join(self.product, "targets"))
        with self.assertRaises(ExternalTargetError) as cm:
            resolve_external_target(self.ext, product_roots=[self.product])
        self.assertEqual(cm.exception.exit_code, 2)
        self.assertIn("escapes", str(cm.exception))

    def test_zero_files_written_and_uncached_porcelain_clean_check(self):
        before = sorted(os.listdir(self.ext))
        t = resolve_external_target(self.ext, product_roots=[self.product])
        self.assertIsNotNone(t)
        res = verify_external_clean(self.ext)
        self.assertTrue(res.clean)
        self.assertEqual(res.offending_paths, ())
        self.assertEqual(sorted(os.listdir(self.ext)), before)

        # Untracked .augment/ file is detected live
        aug = _write_file(os.path.join(self.ext, ".augment", "rules.md"), "rule\n")
        res_aug = verify_external_clean(self.ext)
        self.assertFalse(res_aug.clean)
        self.assertIn(".augment/rules.md", res_aug.offending_paths)

        # Untracked .claude/ file is detected live
        cl = _write_file(os.path.join(self.ext, ".claude", "settings.json"), "{}\n")
        res_both = verify_external_clean(self.ext)
        self.assertFalse(res_both.clean)
        self.assertIn(".claude/settings.json", res_both.offending_paths)

        # Removing both immediately returns clean (proving uncached)
        os.unlink(aug)
        os.rmdir(os.path.dirname(aug))
        os.unlink(cl)
        os.rmdir(os.path.dirname(cl))
        self.assertTrue(verify_external_clean(self.ext).clean)

        # Nested subdirectory .augment/ and git-ignored .augment/ are also caught
        nested_aug = _write_file(os.path.join(self.ext, "src", ".augment", "rules.md"), "rule\n")
        self.assertFalse(verify_external_clean(self.ext).clean)
        os.unlink(nested_aug)
        os.rmdir(os.path.dirname(nested_aug))

        excl = _write_file(os.path.join(self.ext, ".git", "info", "exclude"), ".augment/\n")
        ign_aug = _write_file(os.path.join(self.ext, ".augment", "ignored.md"), "rule\n")
        res_ign = verify_external_clean(self.ext)
        self.assertFalse(res_ign.clean)
        os.unlink(ign_aug)
        os.rmdir(os.path.dirname(ign_aug))
        _write_file(excl, "")
        self.assertTrue(verify_external_clean(self.ext).clean)


if __name__ == "__main__":
    unittest.main()
