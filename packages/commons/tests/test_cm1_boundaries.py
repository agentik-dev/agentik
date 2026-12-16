"""CM1 package boundary and cycle tests for packages/commons/lib/ (R1 to R4)."""

import ast
import importlib.util
import os
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path

COMMONS_LIB = Path(__file__).resolve().parents[1] / "lib"

# R1: one import order table for commons' three packages.
ALLOWED = {
    "agentik_term": frozenset(),
    "agentik_core": frozenset({"agentik_term"}),
    "agentik_gherkin": frozenset({"agentik_term"}),
}
OPTIONAL_PACKAGES = frozenset({"agentik_gherkin"})


def check_boundaries(lib_dir):
    """Return a list of boundary, dynamic-import, layout, or cycle findings under `lib_dir`."""
    return []


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _make_base_tree(root, include_gherkin=False):
    _write(root, "agentik_term/__init__.py", '"""term."""\n')
    _write(root, "agentik_term/catalogue.py", "import os\n")
    _write(root, "agentik_term/term.py", "import sys\nfrom . import catalogue\n")
    _write(root, "agentik_core/__init__.py", '"""core."""\n')
    _write(root, "agentik_core/settle.py", "import os\n")
    _write(root, "agentik_core/ancestry.py", "from agentik_core.settle import os as _os\n")
    if include_gherkin:
        _write(root, "agentik_gherkin/__init__.py", '"""gherkin."""\n')
        _write(root, "agentik_gherkin/runner.py", "import agentik_term\n")


class RealLibBoundariesTest(unittest.TestCase):
    """R1 to R3 on the repository's real packages/commons/lib/ tree."""

    def test_real_commons_lib_has_no_findings(self):
        self.assertEqual(check_boundaries(COMMONS_LIB), [])


class PlantedTreesTest(unittest.TestCase):
    """R4: prove the checker on planted trees under temp folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lib = Path(self.tmp.name) / "lib"
        self.lib.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_clean_planted_three_packages(self):
        _make_base_tree(self.lib, include_gherkin=True)
        _write(self.lib, "agentik_core/printer.py", "from agentik_term import term\n")
        _write(self.lib, "agentik_gherkin/out.py", "from agentik_term.catalogue import os as _o\n")
        self.assertEqual(check_boundaries(self.lib), [])

    def test_term_importing_core_top_level(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py", "import agentik_core\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for agentik_term -> agentik_core")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_term_importing_core_inside_function(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py",
               "def helper():\n    from agentik_core import settle\n    return settle\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for function-body import")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_term_importing_core_in_type_checking(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/bad.py",
               "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import agentik_core.settle\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for TYPE_CHECKING import")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_core_importing_gherkin(self):
        _make_base_tree(self.lib, include_gherkin=True)
        _write(self.lib, "agentik_core/bad.py", "import agentik_gherkin\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for agentik_core -> agentik_gherkin")
        self.assertTrue(any("agentik_gherkin" in f for f in findings), findings)

    def test_two_module_cycle_in_core_by_relative_import(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/alpha.py", "from . import beta\n")
        _write(self.lib, "agentik_core/beta.py", "from . import alpha\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected cycle finding")
        self.assertTrue(
            any("agentik_core.alpha" in f and "agentik_core.beta" in f for f in findings),
            findings,
        )

    def test_cycle_through_init(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/__init__.py", "from . import loop\nVALUE = 1\n")
        _write(self.lib, "agentik_core/loop.py", "from . import VALUE\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected cycle through __init__.py")
        self.assertTrue(
            any("agentik_core" in f and "agentik_core.loop" in f for f in findings),
            findings,
        )

    def test_importlib_import_module_forbidden(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_term/dyn.py",
               'import importlib\ndef f():\n    return importlib.import_module("agentik_core.x")\n')
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for importlib.import_module")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)

    def test_dunder_import_with_non_literal(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/dyn.py", "def f(name):\n    return __import__(name)\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for dynamic __import__(name)")
        self.assertTrue(any("__import__" in f for f in findings), findings)

    def test_third_party_import(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_core/third.py", "import yaml\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for third-party import yaml")
        self.assertTrue(any("yaml" in f for f in findings), findings)

    def test_undeclared_package_under_lib(self):
        _make_base_tree(self.lib)
        _write(self.lib, "agentik_extra/__init__.py", "")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for undeclared package")
        self.assertTrue(any("agentik_extra" in f for f in findings), findings)

    def test_lone_module_under_lib(self):
        _make_base_tree(self.lib)
        _write(self.lib, "stray.py", "import os\n")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding for lone module under lib/")
        self.assertTrue(any("stray.py" in f for f in findings), findings)

    def test_missing_required_package_is_finding(self):
        _write(self.lib, "agentik_term/__init__.py", "")
        findings = check_boundaries(self.lib)
        self.assertTrue(findings, "expected finding when agentik_core is missing")
        self.assertTrue(any("agentik_core" in f for f in findings), findings)


if __name__ == "__main__":
    unittest.main()
