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
from unittest import mock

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


MANAGED = "schema: agentik.repo/1\nrole: managed\n"


class TopCase(Tree):
    """R9: the top's case is the disk's, so a link that stays inside reads its file
    whatever case the caller typed (the cases of review 1's probe of B1)."""

    def setUp(self):
        super().setUp()
        self.upper = os.path.join(self.tmp, "TOP")
        if not os.path.isdir(self.upper):
            self.skipTest("a case-sensitive disk: TOP names no folder")

    def reads_managed(self, top):
        rc = read(top)
        self.assertEqual((rc.posture, rc.top, rc.path), ("managed", self.top, self.path()))

    def test_relative_link_inside_top_named_in_another_case(self):
        self.write(MANAGED, top=os.path.join(self.top, "store"), parts=("agentik", "config.yaml"))
        os.symlink(os.path.join("..", "top", "store"), os.path.join(self.top, ".claude"))
        self.reads_managed(self.upper)

    def test_absolute_link_inside_top_named_in_another_case(self):
        self.write(MANAGED, top=os.path.join(self.top, "store"), parts=("agentik", "config.yaml"))
        os.symlink(os.path.join(self.top, "store"), os.path.join(self.top, ".claude"))
        self.reads_managed(self.upper)

    def test_plain_file_top_named_in_another_case_reads_the_disk_case(self):
        self.write(MANAGED)
        self.reads_managed(self.upper)

    def test_link_text_in_another_case_stays_inside(self):
        self.write(MANAGED, top=os.path.join(self.top, "store"), parts=("agentik", "config.yaml"))
        os.symlink(os.path.join("..", "TOP", "store"), os.path.join(self.top, ".claude"))
        self.reads_managed(self.top)

    def test_main_prints_the_disk_case(self):
        self.write(MANAGED)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(main([self.upper]), 0)
        self.assertEqual(json.loads(out.getvalue())["top"], self.top)


class LinksOut(Tree):
    """R10: each of `.claude`, `agentik` and `config.yaml` is tested in turn; one whose real
    path leaves the top exits 2 naming that entry, and no folder outside it is listed."""

    def setUp(self):
        super().setUp()
        self.outside = os.path.join(self.tmp, "outside")

    def refused_naming(self, entry):
        listed = []
        listdir = os.listdir

        def spy(p):
            listed.append(os.path.realpath(p))
            return listdir(p)

        with mock.patch("os.listdir", spy), self.assertRaises(RepoConfigError) as cm:
            read(self.top)
        err = cm.exception
        self.assertEqual((err.path, err.line), (self.path(), None))
        self.assertTrue(err.reason.startswith(entry + " leaves the top"), err.reason)
        inside = self.outside + os.sep
        self.assertEqual([p for p in listed if p == self.outside or p.startswith(inside)], [])

    def test_claude_link_out_with_no_file_there(self):
        os.mkdir(self.outside)
        os.symlink(self.outside, os.path.join(self.top, ".claude"))
        self.refused_naming(".claude")

    def test_claude_dangling_link_out(self):
        os.symlink(os.path.join(self.tmp, "nowhere"), os.path.join(self.top, ".claude"))
        self.refused_naming(".claude")

    def test_claude_link_out_with_a_file_there_is_not_listed(self):
        self.write(MANAGED, top=self.outside, parts=("agentik", "config.yaml"))
        os.symlink(self.outside, os.path.join(self.top, ".claude"))
        self.refused_naming(".claude")

    def test_agentik_link_out_with_no_file_there(self):
        os.mkdir(self.outside)
        os.mkdir(os.path.join(self.top, ".claude"))
        os.symlink(self.outside, os.path.join(self.top, ".claude", "agentik"))
        self.refused_naming(".claude/agentik")

    def test_agentik_link_out_with_a_file_there(self):
        self.write(MANAGED, top=self.outside, parts=("config.yaml",))
        os.mkdir(os.path.join(self.top, ".claude"))
        os.symlink(self.outside, os.path.join(self.top, ".claude", "agentik"))
        self.refused_naming(".claude/agentik")

    def test_config_dangling_link_out_names_the_file(self):
        os.makedirs(os.path.join(self.top, ".claude", "agentik"))
        os.symlink(os.path.join(self.outside, "config.yaml"), self.path())
        self.refused_naming(".claude/agentik/config.yaml")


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
        self.refused("schema: agentik.repo/1\nrole: managed\nother: x\n", 3, "unknown key")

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


class Agents(Tree):
    """Row s2-agents-job-provider, J2: the section `agents` names providers and declares none."""

    def refused_reason(self, text, line, *words):
        self.write(text)
        with self.assertRaises(RepoConfigError) as got:
            read(self.top)
        self.assertEqual((got.exception.path, got.exception.line), (self.path(), line))
        for word in words:
            self.assertIn(word, got.exception.reason)

    def test_both_keys_are_read(self):
        self.write("agents:\n  provider: box\n  types:\n    review: other\n    mend: box\n")
        rc = read(self.top)
        self.assertEqual(rc.sections, {"agents": {"provider": "box", "types": {
            "review": "other", "mend": "box"}}})
        self.assertEqual((rc.posture, rc.ceilings_source), ("unconfigured", "profile"))

    def test_each_key_alone_and_an_empty_section(self):
        for text, want in (("agents:\n  provider: box\n", {"agents": {"provider": "box"}}),
                           ("agents:\n  types:\n    review: box\n",
                            {"agents": {"types": {"review": "box"}}}), ("agents:\n", {})):
            with self.subTest(text):
                self.write(text)
                self.assertEqual(read(self.top).sections, want)

    def test_any_other_key_is_refused(self):
        for key in ("url", "headers_env", "credential_env", "kind", "model", "providers",
                    "local_default", "X-Api-Key"):
            with self.subTest(key):
                self.refused_reason("role: managed\nschema: agentik.repo/1\nagents:\n"
                                    "  provider: box\n  %s: x\n" % key, 5, repr(key), "`agents`")

    def test_another_kind_of_value_is_refused(self):
        for text, line, word in (
                ("agents: box\n", 1, "block mapping"), ("agents:\n  - box\n", 1, "block mapping"),
                ("agents:\n  provider: 3\n", 2, "string"), ("agents:\n  provider:\n", 2, "string"),
                ("agents:\n  provider: true\n", 2, "string"),
                ("agents:\n  provider:\n    url: x\n", 2, "string"),
                ("agents:\n  provider:\n    - box\n", 2, "string"),
                ("agents:\n  types: box\n", 2, "block mapping"),
                ("agents:\n  types:\n", 2, "block mapping"),
                ("agents:\n  types:\n    - box\n", 2, "block mapping"),
                ("agents:\n  types:\n    review: box\n    mend: 4\n", 4, "string"),
                ("agents:\n  types:\n    review:\n", 3, "string"),
                ("agents:\n  types:\n    review:\n      url: x\n", 3, "string")):
            with self.subTest(text):
                self.refused_reason(text, line, word)

    def test_read_lines_says_each_keys_line(self):
        self.write("# a word\nagents:\n  types:\n    review: box\n  provider: box\n")
        rc, where = repo_config.read_lines(self.top)
        self.assertEqual(rc, read(self.top))
        self.assertEqual((where[("agents", "types", "review")], where[("agents", "provider")]),
                         (4, 5))

    def test_read_lines_with_no_file(self):
        self.assertEqual(repo_config.read_lines(self.top), (read(self.top), {}))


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


BASE = "schema: agentik.repo/1\nrole: managed\n"


def nested(levels):
    """A ceilings-only file's `session:` nested to `levels` block mappings, the top's counted:
    `session` sits in level 1 at line 3 and level n opens at line n + 2."""
    keys = "".join(" " * i + f"k{i}:\n" for i in range(1, levels - 1))
    return BASE + "session:\n" + keys + " " * (levels - 1) + "z: 1\n"


class Limits(Tree):
    """R14 to R17 (the batch read's B1 to B4): a C1 control or a line separator anywhere, a
    nesting or an integer past the reader's bounds, a float that is not finite and a plain
    scalar opening with `]`, `}` or `,` each exit 2 with the line; `main` prints strict JSON."""

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def refused_by_main(self, text, line):
        """`main` returns 2 with one `<path>:<line>: ` line on stderr and nothing on stdout."""
        self.write(text)
        rc, out, err = self.run_main([self.top])
        self.assertEqual((rc, out), (2, ""), err)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertTrue(err.startswith(f"{self.path()}:{line}: "), err)

    # R14 (B1, B4's C1 half)
    def test_line_separator_in_a_comment_does_not_hide_a_key(self):
        for sep in ("\u0085", "\u2028", "\u2029"):
            with self.subTest(sep=f"U+{ord(sep):04X}"):
                self.refused("schema: agentik.repo/1\nedit_gates: x # c" + sep + "role: product\n",
                             2, f"U+{ord(sep):04X}")

    def test_c1_control_in_a_value(self):
        self.refused(BASE + "edit_gates: a\u0080b\n", 3, "U+0080")
        self.refused(BASE + "# a\u009f\n", 3, "U+009F")

    def test_c0_and_del_controls_in_a_value_and_a_comment(self):
        self.refused(BASE + "edit_gates: a\x00b\n", 3, "U+0000")
        self.refused(BASE + "edit_gates: a\x1fb\n", 3, "U+001F")
        self.refused(BASE + "# a\x7f\n", 3, "U+007F")

    def test_first_character_past_c1_passes(self):
        self.write(BASE + "edit_gates: a\u00a0b  # \u00e9\n")
        self.assertEqual(read(self.top).edit_gates, "a\u00a0b")

    # R15 (B2): at most 64 levels, at most 4,000 digits
    def test_500_levels_exit_2(self):
        self.refused(nested(500), 67, "nest")
        self.refused_by_main(nested(500), 67)

    def test_64_levels_read_and_65_exit_2(self):
        self.write(nested(64))
        self.assertEqual(read(self.top).ceilings_source, "profile")
        self.refused(nested(65), 67, "nest")
        seq64 = (BASE + "session:\n"
                 + "".join(" " * i + f"k{i}:\n" for i in range(1, 63))
                 + " " * 63 + "- 1\n")
        self.write(seq64)
        self.assertEqual(read(self.top).ceilings_source, "profile")
        seq65 = (BASE + "session:\n"
                 + "".join(" " * i + f"k{i}:\n" for i in range(1, 64))
                 + " " * 64 + "- 1\n")
        self.refused(seq65, 67, "nest")

    def test_5000_digit_integer_exits_2(self):
        text = BASE + "session:\n  ceilings:\n    turns: " + "9" * 5000 + "\n"
        self.refused(text, 5, "digits")
        self.refused_by_main(text, 5)

    def test_4000_digit_integer_reads(self):
        self.write(BASE + "session:\n  ceilings:\n    turns: -" + "9" * 4000 + "\n")
        rc, out, err = self.run_main([self.top])
        self.assertEqual((rc, err), (0, ""))
        turns = json.loads(out)["sections"]["session"]["ceilings"]["turns"]
        self.assertEqual(turns, -int("9" * 4000))
        self.write(BASE + "session:\n  ceilings:\n    turns: +" + "9" * 4000 + "\n")
        self.assertEqual(read(self.top).sections["session"]["ceilings"]["turns"], int("9" * 4000))
        self.refused(BASE + "edit_gates: x\nstructural:\n  - +" + "1" * 4001 + "\n", 5, "digits")

    # R16 (B3)
    def test_float_overflow_exits_2(self):
        for tok in ("1.0e999", "-1.0e999"):
            with self.subTest(tok=tok):
                text = BASE + "session:\n  ceilings:\n    context: " + tok + "\n"
                self.refused(text, 5, "finite")
                self.refused_by_main(text, 5)

    def test_inf_and_nan_words_stay_strings(self):
        self.write(BASE + "session:\n  a: .inf\n  b: .nan\n  c: -.inf\n")
        self.assertEqual(read(self.top).sections["session"], {"a": ".inf", "b": ".nan", "c": "-.inf"})

    def test_main_prints_strict_json(self):
        self.write(BASE)
        bad = dataclasses.replace(read(self.top), sections={"session": {"x": float("nan")}})
        with mock.patch.object(repo_config, "read", return_value=bad):
            rc, out, err = self.run_main([self.top])
        self.assertEqual((rc, out), (2, ""))
        self.assertEqual(err.count("\n"), 1, err)

    # R17 (B4): the batch read's four rows
    def test_plain_scalar_opening_with_a_flow_indicator(self):
        rows = ((BASE + "edit_gates: ]x\n", 3, "]"), (BASE + "edit_gates: }\n", 3, "}"),
                (BASE + "edit_gates: ,x\n", 3, ","), (BASE + "structural:\n  - ]\n", 4, "]"))
        for text, line, ch in rows:
            with self.subTest(text=text):
                self.refused(text, line, f"`{ch}`")
        self.write(BASE + "edit_gates: x],}\n")
        self.assertEqual(read(self.top).edit_gates, "x],}")


if __name__ == "__main__":
    unittest.main()
