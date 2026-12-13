"""Packet d51: scripts/readme-render restores what the contract keeps byte-identical.

R1 restores the fenced code blocks from the source, R2 cuts what a render appends
after the document's end, both before the verifier reads the render. A stand-in
renderer applies one change by D51_MODE; a stand-in verifier refuses changed
fenced blocks, headings, numbers or block counts. No test calls a model.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_readme import load_script

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "readme-render"
FIXTURES = REPO / "tests" / "fixtures" / "d51"
STATUS = re.compile(r"^Status: version `[^`]+`, rendered `[^`]+`, `\d+` unittest cases\.$",
                    re.M)
R4_CUT = "readme-render: cut 4 lines the render added after the document's end"

SOURCE = """# fake

A fake repo of 3 parts.

## Status

Status: version `0.0.0`, rendered `2000-01-01`, `0` unittest cases.

## Layout

```
assets/icon.svg            the project icon
scripts/                   the scripts
```

## Tests

```
make check
```

## License

MIT.
"""
REPORT = "\n---\n\nEditorial report: nothing was changed.\n"

# the stand-in renderer copies --source to --out and applies D51_MODE's changes
FAKE_RENDER = """#!/bin/bash
while [ $# -gt 0 ]; do
  case "$1" in --source) S="$2"; shift 2 ;; --out) O="$2"; shift 2 ;; *) shift ;; esac
done
exec "$RESPEAK_PYTHON" "$(dirname "$0")/transform.py" "$S" "$O"
"""
TRANSFORM = """import os, sys
text = open(sys.argv[1], encoding="utf-8").read()
for mode in filter(None, os.environ.get("D51_MODE", "").split("+")):
    if mode == "space":
        text = text.replace("assets/icon.svg            the",
                            "assets/icon.svg             the")
    elif mode == "tail":
        text += %r
    elif mode == "drop":
        text = text.replace("```\\nmake check\\n```\\n\\n", "")
    elif mode == "number":
        text = text.replace("3 parts", "4 parts")
    elif mode == "heading":
        text = text.replace("## Tests\\n\\n", "")
open(sys.argv[2], "w", encoding="utf-8").write(text)
""" % REPORT
# the stand-in verifier: fenced blocks, headings, numbers and block count must hold
FAKE_VERIFY = r"""import re, sys
def parts(text):
    fences, heads, nums, blocks, cur, inside = [], [], [], 0, None, False
    for line in text.split("\n"):
        if line.startswith("```"):
            if inside:
                fences.append(cur + [line]); inside = False
            else:
                cur, inside = [line], True
            continue
        if inside:
            cur.append(line); continue
        if line.startswith("#"):
            heads.append(line)
        nums += re.findall(r"\d+", line)
        blocks += 1 if not line.strip() else 0
    return fences, heads, sorted(nums), blocks
a, b = (open(p, encoding="utf-8").read() for p in sys.argv[1:3])
sys.exit(0 if parts(a) == parts(b) else 1)
"""


class Repairs(unittest.TestCase):
    """Row 7 (R6): the two repairs as pure functions of (source, render)."""

    @classmethod
    def setUpClass(cls):
        cls.m = load_script()

    def test_equal_counts_restore_each_block(self):
        render = SOURCE.replace("icon.svg   ", "icon.svg    ").replace(
            "make check", "make  check").replace("```\nmake", "```text\nmake")
        text, k = self.m.restore_fences(SOURCE, render)
        self.assertEqual((text, k), (SOURCE, 2))

    def test_an_untouched_render_restores_nothing(self):
        self.assertEqual(self.m.restore_fences(SOURCE, SOURCE), (SOURCE, 0))

    def test_unequal_counts_restore_nothing(self):
        render = SOURCE.replace("icon.svg   ", "icon.svg    ").replace(
            "```\nmake check\n```\n\n", "")
        self.assertEqual(self.m.restore_fences(SOURCE, render), (render, 0))
        more = SOURCE.replace("icon.svg   ", "icon.svg    ") + "\n```\nextra\n```\n"
        self.assertEqual(self.m.restore_fences(SOURCE, more), (more, 0))

    def test_prose_outside_the_blocks_is_left(self):
        render = SOURCE.replace("3 parts", "4 parts").replace("make check", "make  check")
        text, k = self.m.restore_fences(SOURCE, render)
        self.assertEqual(k, 1)
        self.assertEqual(text, SOURCE.replace("3 parts", "4 parts"))

    def test_the_appended_tail_is_cut(self):
        self.assertEqual(self.m.cut_after_end(SOURCE, SOURCE + REPORT), (SOURCE, 4))

    def test_a_last_line_that_never_occurs_cuts_nothing(self):
        render = SOURCE.replace("MIT.", "MIT licence.") + REPORT
        self.assertEqual(self.m.cut_after_end(SOURCE, render), (render, 0))

    def test_a_last_line_that_occurs_twice_cuts_after_the_last(self):
        render = SOURCE + "\n---\n\nMIT.\n\nmore\n"
        self.assertEqual(self.m.cut_after_end(SOURCE, render),
                         (SOURCE + "\n---\n\nMIT.\n", 2))

    def test_the_file_ends_as_the_source_ends(self):
        self.assertEqual(self.m.cut_after_end(SOURCE, SOURCE.rstrip("\n") + REPORT.rstrip()),
                         (SOURCE, 3))
        self.assertEqual(self.m.cut_after_end(SOURCE, SOURCE), (SOURCE, 0))

    def test_the_sample_pair_repairs_to_its_source(self):
        # a refused render of this repo's own README (2026-12-07), trimmed to its end
        source = (FIXTURES / "source.md").read_text(encoding="utf-8")
        render = (FIXTURES / "render.md").read_text(encoding="utf-8")
        fixed, k = self.m.restore_fences(source, render)
        fixed, n = self.m.cut_after_end(source, fixed)
        self.assertEqual((k, n), (1, 5))
        self.assertEqual(fixed, source)


class Render(unittest.TestCase):
    """Rows 1 to 6: readme-render under the stand-in renderer and verifier."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "design" / "readme").mkdir(parents=True)
        (self.repo / "plugin" / ".claude-plugin").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "__init__.py").write_text("")
        (self.repo / "tests" / "test_one.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n")
        (self.repo / "plugin" / ".claude-plugin" / "plugin.json").write_text(
            '{"name": "fake", "version": "9.8.7"}')
        (self.repo / "design" / "readme" / "source.md").write_text(SOURCE)
        (self.repo / "design" / "readme" / "contract.txt").write_text("notes\n")
        scripts = self.tmp / "plugin-root" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "respeak-render.sh").write_text(FAKE_RENDER)
        (scripts / "transform.py").write_text(TRANSFORM)
        (scripts / "respeak-verify-edit.py").write_text(FAKE_VERIFY)

    def run_script(self, mode):
        env = {k: v for k, v in os.environ.items() if k != "RESPEAK_DEPTH"}
        env["D51_MODE"] = mode
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--repo", str(self.repo), "--python",
             sys.executable, "--plugin-root", str(self.tmp / "plugin-root")],
            env=env, capture_output=True, text=True)

    def readme(self):
        return STATUS.sub("", (self.repo / "README.md").read_text())

    def refused(self, run):
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("the verifier refused the render", run.stderr)
        self.assertFalse((self.repo / "README.md").exists())
        return STATUS.sub("", (self.repo / ".readme-refused.md").read_text())

    def test_row1_a_space_inside_a_fenced_block_is_restored(self):
        run = self.run_script("space")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.readme(), STATUS.sub("", SOURCE))
        self.assertIn("readme-render: restored 1 fenced code blocks from the source",
                      run.stderr)
        self.assertNotIn("readme-render: cut", run.stderr)

    def test_row2_an_appended_report_is_cut(self):
        run = self.run_script("tail")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.readme(), STATUS.sub("", SOURCE))
        self.assertTrue((self.repo / "README.md").read_text().endswith("\nMIT.\n"))
        self.assertIn(R4_CUT, run.stderr)
        self.assertNotIn("readme-render: restored", run.stderr)

    def test_row3_both_at_once(self):
        run = self.run_script("space+tail")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.readme(), STATUS.sub("", SOURCE))
        self.assertIn("readme-render: restored 1 fenced code blocks from the source",
                      run.stderr)
        self.assertIn(R4_CUT, run.stderr)

    def test_row4_a_dropped_block_is_refused_and_kept_as_written(self):
        run = self.run_script("space+drop")
        kept = self.refused(run)
        self.assertNotIn("readme-render: restored", run.stderr)
        self.assertIn("assets/icon.svg             the", kept)
        self.assertNotIn("make check", kept)

    def test_row5_a_changed_number_is_refused(self):
        kept = self.refused(self.run_script("number"))
        self.assertIn("4 parts", kept)

    def test_row5_a_dropped_heading_is_refused(self):
        kept = self.refused(self.run_script("heading"))
        self.assertNotIn("## Tests", kept)

    def test_r5_the_kept_render_is_the_one_before_the_repairs(self):
        run = self.run_script("space+tail+number")
        kept = self.refused(run)
        self.assertIn("assets/icon.svg             the", kept)
        self.assertTrue(kept.endswith(REPORT))
        self.assertIn("readme-render: restored 1 fenced", run.stderr)

    def test_row6_a_faithful_render_says_nothing_of_repairs(self):
        run = self.run_script("")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.readme(), STATUS.sub("", SOURCE))
        self.assertNotIn("readme-render: restored", run.stderr)
        self.assertNotIn("readme-render: cut", run.stderr)


if __name__ == "__main__":
    unittest.main()
