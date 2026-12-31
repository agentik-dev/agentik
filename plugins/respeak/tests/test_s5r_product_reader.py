"""Row s5r-product-reader: the shipped audience profile `product`, the reader on the product side
who decides what the product does and reads no code.

Every case runs `respeak-config.sh` as the skill does, in a temp HOME and a temp project folder.
The no-profile cases compare the shipped plugin against a copy of it whose config lacks the
`product` entry, which is the config before this row: the outputs differ only by that entry.
Run: python3 -m unittest tests.test_s5r_product_reader -v
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from _timing import scaled

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PLUGIN = os.path.join(REPO, "plugin")
CLI = os.path.join(PLUGIN, "scripts", "respeak-config.sh")
SHIPPED = os.path.join(PLUGIN, "config", "respeak.config.yaml")
EXAMPLE = os.path.join(REPO, "examples", "layered")
FIELDS = ("profile", "default_mode", "tech_level", "reading_level_grade", "address")


def without_product(text):
    """The shipped config's text less the `product:` entry of `profiles:` and its fields."""
    lines = text.splitlines(keepends=True)
    start = [i for i, line in enumerate(lines) if line.startswith("  product:")]
    if len(start) != 1:
        return text, 0  # no entry, or more than one: the strip test says which
    end = start[0] + 1
    while end < len(lines) and lines[end].startswith("    "):
        end += 1
    return "".join(lines[:start[0]] + lines[end:]), end - start[0]


class Box:
    """A temp HOME with its config dir, a temp project, and a plugin root without `product`."""

    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="respeak-s5r-"))
        self.home = os.path.join(self.root, "home")
        self.cfgdir = os.path.join(self.home, ".claude")
        self.proj = os.path.join(self.root, "proj")
        os.makedirs(os.path.join(self.cfgdir, "respeak"))
        os.makedirs(self.proj)
        self.before = os.path.join(self.root, "before-plugin")
        os.makedirs(os.path.join(self.before, "config"))
        with open(SHIPPED, encoding="utf-8") as f:
            text, self.removed = without_product(f.read())
        with open(os.path.join(self.before, "config", "respeak.config.yaml"), "w", encoding="utf-8") as f:
            f.write(text)

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def env(self, home=None, cfgdir=None):
        e = {k: v for k, v in os.environ.items()
             if not k.startswith(("CLAUDE_", "RESPEAK_"))}
        e.update(HOME=home or self.home, CLAUDE_CONFIG_DIR=cfgdir or self.cfgdir,
                 RESPEAK_PYTHON=sys.executable)
        return e

    def run(self, *args, plugin=PLUGIN, project=None, target=None, walk=None, home=None, cfgdir=None):
        project = project or self.proj
        argv = ["bash", CLI] + list(args)
        if args[0] != "validate":
            argv += ["--project", project, "--for", target or project, "--walk-from", walk or self.root,
                     "--plugin-root", plugin]
        return subprocess.run(argv, cwd=project, env=self.env(home, cfgdir), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=scaled(60))

    def narrative(self, *args, **kw):
        p = self.run("resolve", *args, "--format", "json", **kw)
        if p.returncode != 0:
            raise AssertionError("resolve exit %d: %s" % (p.returncode, p.stderr[-400:]))
        n = json.loads(p.stdout)["narrative"]
        return {k: n.get(k) for k in FIELDS}, p.stderr


class Base(unittest.TestCase):
    def setUp(self):
        self.box = Box()
        self.addCleanup(self.box.cleanup)

    def project_file(self, text):
        path = os.path.join(self.box.proj, ".claude", "respeak", "config.yaml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)


class ProductProfile(Base):
    def test_a1_profile_product_resolves_to_its_fields(self):
        n, err = self.box.narrative("--profile", "product")
        self.assertEqual(n, {"profile": "product", "default_mode": "bluf", "tech_level": 2,
                             "reading_level_grade": 9, "address": "you"})
        self.assertNotIn("not a known profile", err)

    def test_a2_an_explicit_key_of_the_same_layer_stands_over_the_profile(self):
        self.project_file("narrative: {profile: product, tech_level: 3}\n")
        n, _ = self.box.narrative()
        self.assertEqual((n["profile"], n["default_mode"], n["tech_level"]), ("product", "bluf", 3))

    def test_a3_the_mode_given_stands(self):
        n, _ = self.box.narrative("--profile", "product", "--mode", "technical")
        self.assertEqual((n["profile"], n["default_mode"], n["tech_level"]), ("product", "technical", 2))


class Shape(Base):
    def test_a4_the_shipped_config_validates(self):
        p = self.box.run("validate", SHIPPED)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_a4_a_profile_in_no_layer_warns_and_moves_nothing(self):
        """As at the pin: exit 0, one warning on stderr, the narrative of no profile named."""
        n, err = self.box.narrative("--profile", "nosuch")
        plain, _ = self.box.narrative()
        self.assertEqual(n, plain)
        self.assertIn("narrative.profile 'nosuch' is not a known profile; ignored", err)


class Listed(unittest.TestCase):
    """R2: the include template names a reader for each shipped profile, `product` among them."""

    def test_r2_each_shipped_profile_has_a_reader_line(self):
        import importlib.util
        import yaml
        spec = importlib.util.spec_from_file_location(
            "respeak_include_s5r", os.path.join(PLUGIN, "scripts", "respeak-include.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with open(mod.TEMPLATE, encoding="utf-8") as f:
            _, _, readers = mod.parse_template(f.read())
        with open(SHIPPED, encoding="utf-8") as f:
            shipped = list(yaml.safe_load(f)["profiles"])
        self.assertEqual(sorted(readers), sorted(shipped))
        # A noun phrase, as the other readers are, so `Write it for {{reader}} in {{mode}} mode`
        # reads as one sentence (review 1, N1).
        self.assertEqual(readers["product"], "the reader on the product side")

    def test_r2_the_skill_sends_a_product_manager_not_any_manager(self):
        with open(os.path.join(PLUGIN, "skills", "respeak", "SKILL.md"), encoding="utf-8") as f:
            page = f.read()
        self.assertIn("a product owner or a product manager", page)
        self.assertNotIn("product owner or manager", page)


class NoDefaultMoves(Base):
    """A5: with no profile named, every output is the one of the config before this row, less
    the `product` entry of the resolved `profiles:` table."""

    def test_a5_the_strip_removes_the_entry_alone(self):
        self.assertEqual(self.box.removed, 5)  # the name line and its four fields

    def same(self, **kw):
        for fmt in ("line", "yaml", "json"):
            now = self.box.run("resolve", "--format", fmt, **kw)
            before = self.box.run("resolve", "--format", fmt, plugin=self.box.before, **kw)
            self.assertEqual((now.returncode, now.stderr), (before.returncode, before.stderr), fmt)
            if fmt == "line":
                self.assertEqual(now.stdout, before.stdout)
            elif fmt == "json":
                got = json.loads(now.stdout)
                self.assertIn("product", got["profiles"])
                del got["profiles"]["product"]
                self.assertEqual(got, json.loads(before.stdout))
            else:
                kept = [line for line in now.stdout.splitlines(keepends=True)]
                start = kept.index("  product:\n")
                end = start + 1
                while end < len(kept) and kept[end].startswith("    "):
                    end += 1
                self.assertEqual("".join(kept[:start] + kept[end:]), before.stdout)
        for extra in ((), ("--brief",)):
            now = self.box.run("explain", *extra, **kw)
            before = self.box.run("explain", *extra, plugin=self.box.before, **kw)
            self.assertEqual((now.returncode, now.stdout, now.stderr),
                             (before.returncode, before.stdout, before.stderr), extra)

    def test_a5_a_bare_project(self):
        self.same()

    def test_a5_the_layered_example(self):
        tree = os.path.join(self.box.root, "layered")
        shutil.copytree(EXAMPLE, tree)
        project = os.path.join(tree, "project")
        home = os.path.join(tree, "home")
        for rel in ("README.md", "docs/overview.md", "docs/exec/q3-summary.md", "docs/api/endpoints.md",
                    "reports/week-36.md", "notes/scratch.md"):
            with self.subTest(rel=rel):
                self.same(project=project, target=os.path.join(project, rel), walk=tree, home=home,
                          cfgdir=os.path.join(home, ".claude"))


if __name__ == "__main__":
    unittest.main()
