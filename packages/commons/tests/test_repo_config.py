"""Row s2-prep-repo-config: one strict reader of `.claude/agentik/config.yaml`.

`agentik_core.repo_config.read(top)` names a checkout's posture (`product`, `managed`,
`content` or `unconfigured`), refuses anything outside block YAML and any unknown key as
`<path>:<line>: <reason>` (exit 2 from `main`), and says where the session's ceilings come
from. Every tree here is a temp folder with made-up content; no test reads the real home or
this repository's own config file.
"""
import ast
import dataclasses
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

from agentik_core import repo_config  # noqa: E402
from agentik_core.repo_config import RepoConfig, RepoConfigError, main, read  # noqa: E402

PYTHON = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else sys.executable
SOURCE = ROOT / "lib" / "agentik_core" / "repo_config.py"

PRODUCT = """\
schema: agentik.repo/1
role: product   # the driver
edit_gates: .claude/edit-gates
structural:
  - Makefile
  - "scripts/*"
targets:
  site-one:
    branch: main
    checks: 'make check'
"""


class Tree(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="repo-config-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.top = os.path.join(self.tmp, "top")
        os.mkdir(self.top)

    def write(self, text, top=None, parts=(".claude", "agentik", "config.yaml")):
        d = os.path.join(top or self.top, *parts[:-1])
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, parts[-1])
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def path(self):
        return os.path.join(self.top, ".claude", "agentik", "config.yaml")

    def refused(self, text, line, word):
        """The text exits 2 naming the file and the line, with `word` in the reason."""
        self.write(text)
        with self.assertRaises(RepoConfigError) as cm:
            read(self.top)
        err = cm.exception
        self.assertEqual(err.path, self.path())
        self.assertEqual(err.line, line, str(err))
        self.assertIn(word, err.reason)
        self.assertTrue(str(err).startswith(f"{self.path()}:{line}: "), str(err))
        return err


class Postures(Tree):
    def test_product(self):
        self.write(PRODUCT)
        rc = read(self.top)
        self.assertEqual((rc.posture, rc.role, rc.schema), ("product", "product", "agentik.repo/1"))
        self.assertEqual(rc.edit_gates, ".claude/edit-gates")
        self.assertEqual(rc.structural, ("Makefile", "scripts/*"))
        self.assertEqual(rc.targets, {"site-one": {"branch": "main", "checks": "make check"}})
        self.assertEqual(rc.path, self.path())
        self.assertEqual(rc.top, self.top)

    def test_managed(self):
        self.write("schema: agentik.repo/1\nrole: managed\n")
        rc = read(self.top)
        self.assertEqual((rc.posture, rc.role), ("managed", "managed"))
        self.assertEqual((rc.edit_gates, rc.structural, rc.targets), (None, (), None))

    def test_content(self):
        self.write("schema: 'agentik.repo/1'\nrole: \"content\"\n")
        self.assertEqual(read(self.top).posture, "content")

    def test_unconfigured_absent(self):
        rc = read(self.top)
        self.assertEqual((rc.posture, rc.role, rc.path, rc.schema), ("unconfigured", None, None, None))
        self.assertEqual((rc.sections, rc.ceilings_source), ({}, "profile"))

    def test_unconfigured_ceilings_alone(self):
        self.write("# ceilings alone\nsession:\n  ceilings:\n    turns: 400\n    context: 0.8\n")
        rc = read(self.top)
        self.assertEqual((rc.posture, rc.role), ("unconfigured", None))
        self.assertEqual(rc.sections, {"session": {"ceilings": {"turns": 400, "context": 0.8}}})
        self.assertEqual(rc.path, self.path())

    def test_unconfigured_schema_without_role(self):
        self.write("schema: agentik.repo/1\n")
        self.assertEqual(read(self.top).posture, "unconfigured")

    def test_wrong_case_folders_read_unconfigured(self):
        for n, parts in enumerate(((".Claude", "agentik", "config.yaml"),
                                   (".claude", "Agentik", "config.yaml"),
                                   (".claude", "agentik", "Config.yaml"))):
            with self.subTest(parts=parts):
                top = os.path.join(self.tmp, f"case-{n}")     # distinct on a case-blind disk
                os.mkdir(top)
                self.write("schema: agentik.repo/1\nrole: managed\n", top=top, parts=parts)
                self.assertEqual(read(top).posture, "unconfigured")

    def test_top_through_a_link_reads_its_real_path(self):
        self.write("schema: agentik.repo/1\nrole: managed\n")
        link = os.path.join(self.tmp, "link")
        os.symlink(self.top, link)
        rc = read(link)
        self.assertEqual((rc.top, rc.path, rc.posture), (self.top, self.path(), "managed"))

    def test_claude_link_out_of_the_top_exits_2(self):
        outside = os.path.join(self.tmp, "outside")
        os.mkdir(outside)
        self.write("schema: agentik.repo/1\nrole: managed\n", top=outside, parts=("agentik", "config.yaml"))
        os.symlink(outside, os.path.join(self.top, ".claude"))
        with self.assertRaises(RepoConfigError) as cm:
            read(self.top)
        self.assertEqual(cm.exception.path, self.path())
        self.assertIn("leaves the top", cm.exception.reason)

    def test_file_link_out_of_the_top_exits_2(self):
        other = os.path.join(self.tmp, "other.yaml")
        with open(other, "w", encoding="utf-8") as f:
            f.write("schema: agentik.repo/1\nrole: managed\n")
        os.makedirs(os.path.join(self.top, ".claude", "agentik"))
        os.symlink(other, self.path())
        with self.assertRaises(RepoConfigError) as cm:
            read(self.top)
        self.assertIn("leaves the top", cm.exception.reason)

    def test_nothing_written(self):
        self.write(PRODUCT)
        before = sorted((p, os.lstat(os.path.join(d, p)).st_mtime_ns)
                        for d, _ds, fs in os.walk(self.tmp) for p in fs)
        read(self.top)
        after = sorted((p, os.lstat(os.path.join(d, p)).st_mtime_ns)
                       for d, _ds, fs in os.walk(self.tmp) for p in fs)
        self.assertEqual(before, after)


class FlowAndSyntax(Tree):
    """R2: block YAML alone; each refusal names the file and the line."""

    def test_flow_mapping(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nsession: {ceilings: 1}\n", 3, "flow")

    def test_flow_list(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nstructural: [a, b]\n", 3, "flow")

    def test_flow_list_item(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nstructural:\n  - {a: 1}\n", 4, "flow")

    def test_tab(self):
        self.refused("schema: agentik.repo/1\nrole:\tmanaged\n", 2, "tab")

    def test_anchor(self):
        self.refused("schema: agentik.repo/1\nrole: &r managed\n", 2, "anchor")

    def test_alias(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nedit_gates: *r\n", 3, "alias")

    def test_tag(self):
        self.refused("schema: !!str agentik.repo/1\n", 1, "tag")

    def test_literal_block_scalar(self):
        self.refused("schema: agentik.repo/1\nedit_gates: |\n  a\n", 2, "multi-line")

    def test_folded_block_scalar(self):
        self.refused("schema: agentik.repo/1\nedit_gates: >-\n  a\n", 2, "multi-line")

    def test_plain_continuation(self):
        self.refused("schema: agentik.repo/1\nedit_gates: a\n  b\n", 3, "multi-line")

    def test_document_marker(self):
        self.refused("---\nschema: agentik.repo/1\n", 1, "document marker")

    def test_document_end(self):
        self.refused("schema: agentik.repo/1\n...\n", 2, "document marker")

    def test_duplicate_key(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nrole: product\n", 3, "duplicate")

    def test_duplicate_inner_key(self):
        self.refused("session:\n  ceilings: 1\n  ceilings: 2\n", 3, "duplicate")

    def test_unknown_key(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nsuite: x\n", 3, "unknown key")

    def test_bad_indentation(self):
        self.refused("schema: agentik.repo/1\n  role: managed\n", 2, "indentation")

    def test_top_level_list(self):
        self.refused("- a\n", 1, "mapping")

    def test_list_of_mappings(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nstructural:\n  - a: 1\n", 4, "list")

    def test_comments_and_blank_lines_pass(self):
        self.write("# head\n\nschema: agentik.repo/1  # the schema\n\nrole: managed\n# tail\n")
        self.assertEqual(read(self.top).posture, "managed")


class Keys(Tree):
    """R3: the known keys and their values."""

    def test_schema_other(self):
        self.refused("schema: agentik.repo/2\nrole: managed\n", 1, "agentik.repo/1")

    def test_role_other(self):
        self.refused("schema: agentik.repo/1\nrole: library\n", 2, "role")

    def test_role_unknown(self):
        self.refused("schema: agentik.repo/1\nrole: unknown\n", 2, "role")

    def test_role_null(self):
        self.refused("schema: agentik.repo/1\nrole:\n", 2, "role")

    def test_old_mode_key(self):
        self.refused("schema: agentik.repo/1\nmode: external\n", 2, "mode")

    def test_role_without_schema(self):
        self.refused("# no schema\nrole: managed\n", 2, "schema")

    def test_targets_under_managed(self):
        self.refused("schema: agentik.repo/1\nrole: managed\ntargets:\n  a:\n    b: 1\n", 3, "unknown key")

    def test_targets_with_no_role(self):
        self.refused("targets:\n  a:\n    b: 1\n", 1, "unknown key")

    def test_targets_before_role_is_judged_by_the_role(self):
        self.write("targets:\n  a:\n    b: 1\nschema: agentik.repo/1\nrole: product\n")
        self.assertEqual(read(self.top).targets, {"a": {"b": 1}})

    def test_target_not_a_mapping(self):
        self.refused("schema: agentik.repo/1\nrole: product\ntargets:\n  a: 1\n", 4, "mapping")

    def test_section_not_a_mapping(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nrelay: on\n", 3, "mapping")

    def test_structural_not_a_list(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nstructural: Makefile\n", 3, "list")

    def test_edit_gates_not_a_string(self):
        self.refused("schema: agentik.repo/1\nrole: managed\nedit_gates: 3\n", 3, "string")

    def test_inner_section_keys_are_not_judged(self):
        self.write("schema: agentik.repo/1\nrole: managed\nrelay:\n  anything: 1\n"
                   "tiers:\n  t1:\n    model: m\ngate:\n  wall: 5\nrespeak:\n  x: y\n")
        rc = read(self.top)
        self.assertEqual(sorted(rc.sections), ["gate", "relay", "respeak", "tiers"])
        self.assertEqual(rc.sections["tiers"], {"t1": {"model": "m"}})


class Ceilings(Tree):
    """R5: `ceilings_source` is `config` where `session:` sets ceilings, else `profile`."""

    def test_ceilings(self):
        self.write("session:\n  ceilings:\n    turns: 10\n")
        self.assertEqual(read(self.top).ceilings_source, "config")

    def test_ceilings_1m(self):
        self.write("schema: agentik.repo/1\nrole: managed\nsession:\n  ceilings_1m:\n    turns: 10\n")
        self.assertEqual(read(self.top).ceilings_source, "config")

    def test_profile(self):
        self.write("schema: agentik.repo/1\nrole: managed\nsession:\n  profile: builder\n")
        self.assertEqual(read(self.top).ceilings_source, "profile")

    def test_profile_with_no_session(self):
        self.write("schema: agentik.repo/1\nrole: managed\n")
        self.assertEqual(read(self.top).ceilings_source, "profile")

    def test_no_environment_read(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertFalse(names & {"environ", "getenv", "environb"}, names)


class Shape(Tree):
    """R6: a frozen dataclass, standard library only, nothing from plugins/."""

    def test_fields(self):
        self.assertEqual([f.name for f in dataclasses.fields(RepoConfig)],
                         ["top", "path", "posture", "role", "schema", "edit_gates", "structural",
                          "targets", "sections", "ceilings_source"])

    def test_frozen(self):
        rc = read(self.top)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rc.posture = "product"

    def test_imports_stdlib_alone(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                self.assertEqual(n.level, 0)
                mods.add(n.module.split(".")[0])
        allowed = {"__future__", "dataclasses", "json", "os", "re", "stat", "sys", "typing"}
        self.assertLessEqual(mods, allowed)

    def test_error_carries_path_line_reason(self):
        err = RepoConfigError("/x/config.yaml", 4, "unknown key 'a'")
        self.assertEqual((err.path, err.line, err.reason), ("/x/config.yaml", 4, "unknown key 'a'"))
        self.assertEqual(str(err), "/x/config.yaml:4: unknown key 'a'")


class Main(Tree):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_ok_prints_json(self):
        self.write(PRODUCT)
        rc, out, err = self.run_main([self.top])
        self.assertEqual((rc, err), (0, ""))
        doc = json.loads(out)
        self.assertEqual((doc["posture"], doc["structural"]), ("product", ["Makefile", "scripts/*"]))
        self.assertEqual(doc["ceilings_source"], "profile")

    def test_refusal_prints_one_line_and_returns_2(self):
        self.write("schema: agentik.repo/1\nrole: managed\nsession: {a: 1}\n")
        rc, out, err = self.run_main([self.top])
        self.assertEqual((rc, out), (2, ""))
        self.assertEqual(err.count("\n"), 1)
        self.assertTrue(err.startswith(self.path() + ":3: "), err)

    def test_usage(self):
        for argv in ([], ["a", "b"]):
            with self.subTest(argv=argv):
                rc, out, err = self.run_main(argv)
                self.assertEqual((rc, out), (2, ""))
                self.assertIn("usage", err)

    def test_top_not_a_directory(self):
        rc, _out, err = self.run_main([os.path.join(self.tmp, "absent")])
        self.assertEqual(rc, 2)
        self.assertIn("not a directory", err)

    def test_module_run_isolated(self):
        """`python3 -I -m agentik_core.repo_config <top>`, lib put on the path by hand."""
        self.write("schema: agentik.repo/1\nrole: managed\nmode: external\n")
        code = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                "runpy.run_module('agentik_core.repo_config', run_name='__main__', alter_sys=True)")
        p = subprocess.run([PYTHON, "-I", "-c", code, LIB, self.top], capture_output=True,
                           text=True, timeout=60, cwd=self.tmp)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertTrue(p.stderr.startswith(self.path() + ":3: "), p.stderr)
        self.write("schema: agentik.repo/1\nrole: content\n")
        p = subprocess.run([PYTHON, "-I", "-c", code, LIB, self.top], capture_output=True,
                           text=True, timeout=60, cwd=self.tmp)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout)["posture"], "content")


if __name__ == "__main__":
    unittest.main()
