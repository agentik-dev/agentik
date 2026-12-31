"""The import boundary at run time, beside the static scan of test_boundary.

In a fresh interpreter with tests/guard.py installed (a sys.meta_path finder and an audit
hook that refuse the session plugin's package by name and by path), every module of
agentik_runner is imported and the core's whole suite runs; any import of the session
package, however its name is built, ends that run. The probes below prove the guard stops
the forms the static scan cannot read, each one first run without the guard to show it
really loads a package of that name.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PACKAGE_DIR = os.path.join(ROOT, "agentik_runner")
INSTALL = "import sys; sys.path.insert(0, %r); import guard; guard.install()\n" % HERE


def interpreter(code, guarded=True):
    full = dict(os.environ)
    full.pop("PYTHONPATH", None)
    return subprocess.run([sys.executable, "-c", (INSTALL if guarded else "") + code], env=full, cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


EVERY_MODULE = """
import importlib, os, sys
assert any(isinstance(f, guard.Guard) for f in sys.meta_path)
root = %r
sys.path.insert(0, os.path.dirname(root))
names = []
for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
    package = os.path.relpath(dirpath, os.path.dirname(root)).replace(os.sep, ".")
    names += [package if f == "__init__.py" else package + "." + f[:-3] for f in sorted(filenames) if f.endswith(".py")]
for name in names:
    importlib.import_module(name)
    assert sys.modules[name].__file__.startswith(root), name
print("imported %%d modules" %% len(names))
"""


class RuntimeBoundaryTest(unittest.TestCase):
    def test_lazy_checkout_import_is_guarded(self):
        r = interpreter("""
from agentik_runner import land
assert land.place(land.PlainChecks(), ".", "tip", "base", None, None, None) is None
assert "agentik_runner.checkout" in sys.modules
""")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_every_module_under_the_guard(self):
        r = interpreter(EVERY_MODULE % PACKAGE_DIR)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-3000:])
        self.assertRegex(r.stdout, r"imported [1-9][0-9]* modules")


class GuardProbeTest(unittest.TestCase):
    """Review 2's forms that the static scan missed, with the name built at run time."""

    PROBES = {
        "runpy.run_module": "import runpy; runpy.run_module(NAME + '.mod')",
        "runpy.run_path": "import runpy; runpy.run_path(os.path.join(TMP, NAME, 'mod.py'))",
        "an assigned alias of import_module": "import importlib; im = importlib.import_module; im(NAME)",
        "an assigned alias of __import__": "imp = __import__; imp(NAME)",
        "pkgutil.resolve_name": "import pkgutil; pkgutil.resolve_name(NAME + '.mod:VALUE')",
        "find_spec and exec_module": "import importlib.util; s = importlib.util.find_spec(NAME); "
                                     "s.loader.exec_module(importlib.util.module_from_spec(s))",
        "a loader by path": "import importlib.util; s = importlib.util.spec_from_file_location("
                            "'x', os.path.join(TMP, NAME, 'mod.py')); "
                            "s.loader.exec_module(importlib.util.module_from_spec(s))",
        "compile and an alias of exec": "run = exec; run(compile('import ' + NAME, 'p', 'exec'))",
        "a builtins subscript": "import builtins; builtins.__dict__['__import__'](NAME)",
        "map over import_module": "import importlib; list(map(importlib.import_module, [NAME + '.mod']))",
        "functools.partial": "import functools, importlib; functools.partial(importlib.import_module, NAME)()",
    }

    # Review 2 of M2's eight forms that reached a name cut from a masked word: each imports
    # the package itself, which the plain run asserts.
    IMPORTING = {
        "pydoc.locate": "import pydoc; pydoc.locate(NAME + '.mod')",
        "pkgutil.get_data": "import pkgutil; pkgutil.get_data(NAME, 'mod.py')",
        "importlib.resources.files": "import importlib.resources as r; r.files(NAME)",
        "a builtins __dict__ subscript": "import builtins; builtins.__dict__['__import__'](NAME)",
        "vars of importlib": "import importlib; vars(importlib)['import_module'](NAME)",
        "a pickle global": "import pickle; pickle.loads(('c' + NAME + '.mod\\nVALUE\\n.').encode())",
        "mock.patch": "from unittest import mock; mock.patch(NAME + '.mod.VALUE', 3).start()",
        "pkgutil.find_loader": "import pkgutil, warnings; warnings.simplefilter('ignore'); "
                               "pkgutil.find_loader(NAME + '.mod')",
    }

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="guard-test-")
        self.addCleanup(shutil.rmtree, self.tmp)
        # the name is built from parts, as test_boundary builds it
        self.name = "claude" + "_session"
        # rmtree opens each directory. Give the probe folder an ordinary name
        # before the guarded parent walks it.
        self.addCleanup(self.retire_probe)
        # The suite itself runs under the guard. Only the fixture writer needs
        # permission to open these paths, in a separate unguarded interpreter.
        made = interpreter("""
from pathlib import Path
folder = Path(%r) / %r
folder.mkdir()
(folder / "__init__.py").write_text("VALUE = 1")
(folder / "mod.py").write_text("VALUE = 2")
""" % (self.tmp, self.name), guarded=False)
        self.assertEqual(made.returncode, 0, made.stderr)

    def retire_probe(self):
        folder = os.path.join(self.tmp, self.name)
        if os.path.isdir(folder):
            os.rename(folder, os.path.join(self.tmp, "retired"))

    def test_the_guard_stops_each_probe(self):
        prelude = "import os, sys\nNAME = 'claude' + '_session'\nTMP = %r\nsys.path.insert(0, TMP)\n" % self.tmp
        for label, code in sorted(self.PROBES.items()):
            with self.subTest(probe=label):
                plain = interpreter(prelude + code, guarded=False)
                self.assertEqual(plain.returncode, 0, plain.stderr)
                stopped = interpreter(prelude + code)
                self.assertNotEqual(stopped.returncode, 0, stopped.stdout)
                self.assertIn("boundary:", stopped.stderr)

    def test_the_guard_stops_each_form_of_review_2(self):
        prelude = "import os, sys\nNAME = 'claude' + '_session'\nTMP = %r\nsys.path.insert(0, TMP)\n" % self.tmp
        for label, code in sorted(self.IMPORTING.items()):
            with self.subTest(probe=label):
                plain = interpreter(prelude + code + "\nassert NAME in sys.modules, 'not imported'\n", guarded=False)
                self.assertEqual(plain.returncode, 0, plain.stderr)
                stopped = interpreter(prelude + code)
                self.assertNotEqual(stopped.returncode, 0, stopped.stdout)
                self.assertIn("boundary:", stopped.stderr)

    def test_the_guard_lets_the_standard_library_and_the_core_through(self):
        r = interpreter("import json, importlib, runpy, pkgutil, agentik_runner; "
                        "importlib.import_module('agentik_runner'); print('ok')")
        self.assertEqual((r.returncode, r.stdout), (0, "ok\n"), r.stderr)


if __name__ == "__main__":
    unittest.main()
