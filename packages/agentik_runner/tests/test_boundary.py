"""The import boundary: agentik_runner imports the standard library and itself, nothing else.

Every module under agentik_runner/ is parsed and its AST walked whole, so an import
inside a function, a class or a conditional counts as much as one at the top, and so
does a literal ``__import__("x")``, ``importlib.import_module("x")``, ``runpy.run_module``,
``runpy.run_path``, ``pkgutil.resolve_name`` or ``importlib.util.find_spec``; a name that is
no literal in any of them counts as ``<computed>``. A name built from parts or derived
through a variable is outside what a static scan can read; the run-time guard
(tests/guard.py, test_boundary_runtime) is the boundary's proof, and this scan a second
layer. No file under
agentik_runner/ names the session plugin's package. The checks run on a folder, so the
tests below prove each form is caught on probe modules made in a temp copy.
"""

import ast
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE_DIR = os.path.join(os.path.dirname(HERE), "agentik_runner")
OWN = "agentik_runner"
# Built from parts, so a plain search of this repo for the name finds no file.
SESSION_PACKAGE = "claude" + "_session"

# Python 3.9's top-level standard-library modules (sys.stdlib_module_names is 3.10+).
STDLIB_39 = frozenset("""
__future__ _abc _aix_support _ast _asyncio _bisect _blake2 _bootlocale _bootsubprocess
_bz2 _codecs _collections _collections_abc _compat_pickle _compression _contextvars
_crypt _csv _ctypes _curses _curses_panel _datetime _dbm _decimal _elementtree
_functools _gdbm _hashlib _heapq _imp _io _json _locale _lsprof _lzma _markupbase
_md5 _msi _multibytecodec _multiprocessing _opcode _operator _osx_support _overlapped
_pickle _posixshmem _posixsubprocess _py_abc _pydecimal _pyio _queue _random _sha1
_sha256 _sha3 _sha512 _signal _sitebuiltins _socket _sqlite3 _sre _ssl _stat
_statistics _string _strptime _struct _symtable _thread _threading_local _tkinter
_tracemalloc _uuid _warnings _weakref _weakrefset _winapi _xxsubinterpreters
_zoneinfo abc aifc antigravity argparse array ast asynchat asyncio asyncore atexit
audioop base64 bdb binascii binhex bisect builtins bz2 cProfile calendar cgi cgitb
chunk cmath cmd code codecs codeop collections colorsys compileall concurrent
configparser contextlib contextvars copy copyreg crypt csv ctypes curses dataclasses
datetime dbm decimal difflib dis distutils doctest email encodings ensurepip enum
errno faulthandler fcntl filecmp fileinput fnmatch formatter fractions ftplib
functools gc genericpath getopt getpass gettext glob graphlib grp gzip hashlib heapq
hmac html http idlelib imaplib imghdr imp importlib inspect io ipaddress itertools
json keyword lib2to3 linecache locale logging lzma mailbox mailcap marshal math
mimetypes mmap modulefinder msilib msvcrt multiprocessing netrc nis nntplib nt
ntpath nturl2path numbers opcode operator optparse os ossaudiodev parser pathlib pdb
_peg_parser pickle pickletools pipes pkgutil platform plistlib poplib posix posixpath
pprint profile pstats pty pwd py_compile pyclbr pydoc pydoc_data pyexpat queue quopri
random re readline reprlib resource rlcompleter runpy sched secrets select selectors
shelve shlex shutil signal site smtpd smtplib sndhdr socket socketserver spwd sqlite3
sre_compile sre_constants sre_parse ssl stat statistics string stringprep struct
subprocess sunau symbol symtable sys sysconfig syslog tabnanny tarfile telnetlib
tempfile termios textwrap this threading time timeit tkinter token tokenize trace
traceback tracemalloc tty turtle turtledemo types typing unicodedata unittest urllib
uu uuid venv warnings wave weakref webbrowser winreg winsound wsgiref xdrlib xml
xmlrpc xxsubtype zipapp zipfile zipimport zlib zoneinfo
""".split())


# Names of the 3.9 list that a 3.9 on macOS lacks: Windows' and Linux's modules, and the
# IDLE package, which the command-line tools' Python does not ship.
NOT_HERE_39 = frozenset("""
_gdbm _msi _overlapped _winapi idlelib msilib msvcrt nt ossaudiodev spwd winreg winsound
""".split())
# Names of the 3.9 list that later Pythons removed.
REMOVED_SINCE_39 = frozenset("""
_bootlocale _bootsubprocess _peg_parser _sha256 _sha512 _xxsubinterpreters asynchat asyncore
binhex distutils formatter imp parser smtpd symbol xxsubtype
""".split())


def stdlib_names():
    return frozenset(getattr(sys, "stdlib_module_names", STDLIB_39))


def files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def resolve(package, level, module):
    """A relative import's absolute name, or None where it climbs above the package root."""
    if level - 1 >= len(package):
        return None
    base = package[:len(package) - (level - 1)]
    return ".".join(base + ([module] if module else []))


# Each loader by its own name, and by the alias a `from <module> import` gives it.
KNOWN_LOADERS = {"importlib": ("import_module", "__import__"), "builtins": ("__import__",),
                 "runpy": ("run_module", "run_path"), "pkgutil": ("resolve_name",),
                 "importlib.util": ("find_spec",)}


def loader_names(tree):
    loaders = {"__import__"} | {n for names in KNOWN_LOADERS.values() for n in names}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in KNOWN_LOADERS:
            loaders |= {a.asname or a.name for a in node.names if a.name in KNOWN_LOADERS[node.module]}
    return loaders


def path_loader_names(tree):
    """run_path and its aliases: their argument is a path, never a module's name."""
    return {"run_path"} | {a.asname or a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                           and node.module == "runpy" for a in node.names if a.name == "run_path"}


def call_name(node):
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def imported(tree, package):
    """(line, module) for every import the AST holds, at any depth, relative ones resolved
    against package (the module's package as a list of names); an import climbing above
    the package root gives '<above ...>', a dynamic one whose name is not a literal
    '<computed>', exec and eval '<exec>' and '<eval>'."""
    above = "<above %s>" % OWN
    loaders = loader_names(tree)
    paths = path_loader_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                yield node.lineno, resolve(package, node.level, node.module) or above
            else:
                yield node.lineno, node.module
        elif isinstance(node, ast.Call):
            f = node.func
            name = call_name(node)
            if name in ("exec", "eval"):
                yield node.lineno, "<%s>" % name
                continue
            if isinstance(f, ast.Call) and isinstance(f.func, ast.Name) and f.func.id == "getattr":
                yield node.lineno, "<computed>"
                continue
            if name not in loaders:
                continue
            arg = node.args[0] if node.args else None
            if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                yield node.lineno, "<computed>"
                continue
            if name in paths:
                yield node.lineno, "<path>"
                continue
            text = arg.value.split(":")[0]  # resolve_name's 'module:attribute'
            dots = len(text) - len(text.lstrip("."))
            if not dots:
                yield node.lineno, text
                continue
            anchor = node.args[1] if len(node.args) > 1 else None
            anchor = next((k.value for k in node.keywords if k.arg == "package"), anchor)
            if isinstance(anchor, ast.Constant) and isinstance(anchor.value, str):
                yield node.lineno, resolve(anchor.value.split("."), dots, text[dots:]) or above
            else:
                yield node.lineno, "<computed>"


# The four environment variables the launch reads and sets, the package's name in capitals
# then `_DEPTH`, `_MAX_TURNS`, `_MODEL` or `_CONFIG`, and the landing's fresh mark, `_LAND_FRESH`
# (M5), and the stream host's service mark and the names it drops or sets, `_SERVICE`, `_CHAIN`,
# `_PROFILE` and `_HELPER` (rr1-stream-host), and the gate job's mark that a checkout's
# environment keeps, `_GATE_JOB` (s2aa-gate-checkout), are an interface the session plugin
# shares, not its package. Each is masked only as a
# whole string constant used as it stands: never the object of an attribute, a subscript, an
# operation, an f-string's part or a loader's argument, where a name could be cut from it
# (review 2 of M2, B1).
ENV_NAMES = frozenset(SESSION_PACKAGE.upper() + "_" + n for n in ("DEPTH", "MAX_TURNS", "MODEL", "CONFIG",
                                                                     "LAND_FRESH", "SERVICE", "CHAIN",
                                                                     "PROFILE", "HELPER", "GATE_JOB"))


def spells_session(text):
    return SESSION_PACKAGE in re.sub(r"[-\s]", "_", text.lower())


def masked_constants(tree):
    """The string constants that are one of the four names, whole and used as they stand."""
    loaders = loader_names(tree)
    taken = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            taken.add(id(node.value))
        elif isinstance(node, ast.BinOp):
            taken |= {id(node.left), id(node.right)}
        elif isinstance(node, ast.JoinedStr):
            taken |= {id(v) for v in node.values}
        elif isinstance(node, ast.Call) and call_name(node) in loaders:
            taken |= {id(a) for a in node.args} | {id(k.value) for k in node.keywords}
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value in ENV_NAMES
            and id(n) not in taken and n.lineno == getattr(n, "end_lineno", None)]


def blank(text, constants):
    """text with each constant's own characters blanked, so the line check skips them."""
    lines = text.splitlines(True)
    for n in constants:
        raw = lines[n.lineno - 1].encode("utf-8")
        raw = raw[:n.col_offset] + b" " * (n.end_col_offset - n.col_offset) + raw[n.end_col_offset:]
        lines[n.lineno - 1] = raw.decode("utf-8", "replace")
    return "".join(lines)


def violations(root):
    """Each line that breaks the boundary under root, as '<file>:<line>: <what>'."""
    allowed = stdlib_names() | {OWN}
    out = []
    for path in files(root):
        rel = os.path.relpath(path, os.path.dirname(root))
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if not path.endswith(".py"):
            lines = set(n for n, line in enumerate(text.splitlines(), 1) if spells_session(line))
            out += ["%s:%d: names %s" % (rel, n, SESSION_PACKAGE) for n in sorted(lines)]
            continue
        tree = ast.parse(text, path)
        masked = masked_constants(tree)
        lines = set(n for n, line in enumerate(blank(text, masked).splitlines(), 1) if spells_session(line))
        skip = {id(n) for n in masked}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
                    and spells_session(node.value)):
                lines.add(node.lineno)
        found = []
        parts = rel[:-3].split(os.sep)
        package = parts if parts[-1] != "__init__" else parts[:-1]
        package = package[:-1] if parts[-1] != "__init__" else package
        for line, module in imported(tree, package):
            if spells_session(module):
                lines.add(line)
            if module.split(".")[0] not in allowed:
                found.append("%s:%d: imports %s" % (rel, line, module))
        out += ["%s:%d: names %s" % (rel, n, SESSION_PACKAGE) for n in sorted(lines)] + found
    return out


class BoundaryTest(unittest.TestCase):
    def test_the_package_keeps_the_boundary(self):
        self.assertTrue(os.path.isfile(os.path.join(PACKAGE_DIR, "__init__.py")))
        self.assertEqual(violations(PACKAGE_DIR), [])

    def test_fixed_list_on_the_floor(self):
        if hasattr(sys, "stdlib_module_names"):
            self.assertTrue({"os", "subprocess", "json", "typing"} <= stdlib_names())
            # Every name the 3.9 list holds is a standard module here, or one removed since 3.9.
            self.assertEqual(sorted(STDLIB_39 - sys.stdlib_module_names - REMOVED_SINCE_39), [])
        else:
            self.assertIs(stdlib_names(), STDLIB_39)
            # Every name the list holds exists on this interpreter, or belongs to another platform.
            missing = sorted(n for n in STDLIB_39 - NOT_HERE_39 if n not in sys.builtin_module_names
                             and importlib.util.find_spec(n) is None)
            self.assertEqual(missing, [])


class ProbeTest(unittest.TestCase):
    """Each form is caught: probe modules in a temp copy of the package, never committed."""

    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="boundary-probe-")
        self.addCleanup(shutil.rmtree, tmp)
        self.root = os.path.join(tmp, OWN)
        shutil.copytree(PACKAGE_DIR, self.root, ignore=shutil.ignore_patterns("__pycache__"))
        self.assertEqual(violations(self.root), [])

    def probe(self, text, name="probe.py"):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return violations(self.root)

    def test_lazy_from_import_of_the_session_package(self):
        found = self.probe("def later():\n    from %s import x\n    return x\n" % SESSION_PACKAGE)
        self.assertIn("%s/probe.py:2: imports %s" % (OWN, SESSION_PACKAGE), found)
        self.assertIn("%s/probe.py:2: names %s" % (OWN, SESSION_PACKAGE), found)

    def test_each_import_form_of_a_third_party_module(self):
        cases = [
            ("import yaml\n", 1),
            ("import os, yaml.loader\n", 1),
            ("from yaml import safe_load\n", 1),
            ("class C:\n    def m(self):\n        import yaml\n", 3),
            ("try:\n    pass\nexcept ImportError:\n    import yaml\n", 4),
            ("if False:\n    from yaml.loader import Loader\n", 2),
            ("y = __import__('yaml')\n", 1),
            ("import importlib\ny = importlib.import_module('yaml')\n", 2),
            ("lam = lambda: __import__('yaml')\n", 1),
        ]
        for text, line in cases:
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("%s/probe.py:%d: imports yaml" % (OWN, line)), found)

    def test_a_computed_dynamic_import_is_caught(self):
        self.assertEqual(self.probe("import importlib\nname = 'os'\nm = importlib.import_module(name)\n"),
                         ["%s/probe.py:3: imports <computed>" % OWN])

    def test_a_subpackage_is_walked(self):
        found = self.probe("import yaml\n", name=os.path.join("sub", "deep.py"))
        self.assertEqual(found, ["%s/sub/deep.py:1: imports yaml" % OWN])

    def test_the_session_name_in_any_text(self):
        found = self.probe("NOTE = 'see %s.land'\n" % SESSION_PACKAGE)
        self.assertEqual(found, ["%s/probe.py:1: names %s" % (OWN, SESSION_PACKAGE)])

    def test_an_environment_name_is_no_package_name(self):
        up = SESSION_PACKAGE.upper()
        self.assertEqual(self.probe("A = %r\nB = (%r, %r)\nC = {%r: 1}\nD = %r\n" % (
            up + "_DEPTH", up + "_MAX_TURNS", up + "_MODEL", up + "_CONFIG", up + "_LAND_FRESH")), [])
        # only those five, by whole name: any other capitals word of the package's name counts
        for text in ("X = %r\n" % up, "X = '%s.depth'\n" % SESSION_PACKAGE,
                     "X = '%s_depth'\n" % SESSION_PACKAGE, "X = %r\n" % (up + "_DEPTH_2"),
                     "X = %r\n" % (up + "_CLI"), "X = %r\n" % (up + "_LAND"),
                     "X = %r\n" % (up + "_X"), "X = %r\n" % (up + "__")):
            with self.subTest(text=text):
                self.assertEqual(self.probe(text), ["%s/probe.py:1: names %s" % (OWN, SESSION_PACKAGE)])

    def test_a_name_derived_from_a_capitals_word(self):
        # review 1 of M2, F1: each loader the scan did not know, over a name cut from a
        # capitals word; the name check is what catches them
        derived = "%r.lower()[:14]" % (SESSION_PACKAGE.upper() + "_CLI")
        names = "names %s" % SESSION_PACKAGE
        for text in ("import runpy\nrunpy.run_module(%s + '.cli', run_name='x')\n" % derived,
                     "import importlib.util\nS = importlib.util.find_spec(%s)\n" % derived,
                     "import sys\nM = sys.modules[%s]\n" % derived,
                     "import sys\nM = sys.modules.get(%s)\n" % derived,
                     "import pkgutil\nL = pkgutil.resolve_name(%s + '.cli:main')\n" % derived):
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertIn("%s/probe.py:2: %s" % (OWN, names), found)

    def test_a_name_derived_from_a_masked_word(self):
        # review 2 of M2, B1: the five names are masked only as whole constants; one taken
        # apart (attribute, subscript, operand, f-string part, a loader's argument) counts
        names = "names %s" % SESSION_PACKAGE
        up = SESSION_PACKAGE.upper()
        for word in (up + "_DEPTH", up + "_MAX_TURNS", up + "_MODEL", up + "_CONFIG",
                     up + "_LAND_FRESH"):   # M6-R10 (M5-N2): the fresh mark too
            for text in ("X = %r.lower()[:14]\n" % word, "X = %r[:14].lower()\n" % word,
                         "X = (%r + '').lower()\n" % word, "X = f'%s{1}'.lower()\n" % word,
                         "import pydoc\nX = pydoc.locate(%r.lower()[:14] + '.cli')\n" % word,
                         "import importlib\nX = importlib.import_module(%r)\n" % word):
                with self.subTest(text=text):
                    found = self.probe(text)
                    self.assertIn("%s/probe.py:%d: %s" % (OWN, text.count("\n"), names), found)
        # whole, as a value, a key, an element or a subscript's index, it stays masked
        self.assertEqual(self.probe("import os\nA = %r\nB = os.environ[%r]\nC = {%r: 1}\nD = (%r,)\n" % (
            up + "_DEPTH", up + "_MODEL", up + "_CONFIG", up + "_MAX_TURNS")), [])

    def test_a_literal_run_path_is_a_path(self):
        # review 2 of M2, N6: run_path('json') ran a path, yet read as the stdlib's json
        for text in ("import runpy\nrunpy.run_path('json')\n", "import runpy\nrunpy.run_path('os.path:x')\n",
                     "from runpy import run_path as rp\nrp('tool.py')\n"):
            with self.subTest(text=text):
                self.assertEqual(self.probe(text), ["%s/probe.py:2: imports <path>" % OWN])

    def test_the_other_loaders_with_a_computed_name(self):
        for text in ("import runpy\nname = 'x'\nrunpy.run_module(name)\n",
                     "import runpy\nname = 'x'\nrunpy.run_path(name)\n",
                     "from runpy import run_module as rm\nname = 'x'\nrm(name)\n",
                     "import pkgutil\nname = 'x'\npkgutil.resolve_name(name)\n",
                     "from pkgutil import resolve_name\nname = 'x'\nresolve_name(name)\n",
                     "import importlib.util\nname = 'x'\nimportlib.util.find_spec(name)\n",
                     "from importlib.util import find_spec\nname = 'x'\nfind_spec(name)\n"):
            with self.subTest(text=text):
                self.assertEqual(self.probe(text), ["%s/probe.py:3: imports <computed>" % OWN])

    def test_the_other_loaders_with_a_literal_name(self):
        for text in ("import runpy\nrunpy.run_module('yaml')\n",
                     "import pkgutil\npkgutil.resolve_name('yaml.loader:Loader')\n",
                     "import importlib.util\nimportlib.util.find_spec('yaml')\n"):
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("%s/probe.py:2: imports yaml" % OWN), found)
        self.assertEqual(self.probe("import pkgutil\npkgutil.resolve_name('json:loads')\n"), [])

    def test_the_session_name_in_a_data_file(self):
        self.assertEqual(self.probe("%s\n" % SESSION_PACKAGE, name="notes.txt"),
                         ["%s/notes.txt:1: names %s" % (OWN, SESSION_PACKAGE)])

    def test_relative_imports_that_climb_out(self):
        above = "imports <above %s>" % OWN
        for text in ("from .. import sibling\n", "from ..otherpkg import thing\n",
                     "import importlib\nm = importlib.import_module('..otherpkg', 'agentik_runner')\n"):
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertEqual(len(found), 1, found)
                self.assertIn(above, found[0])
        os.remove(os.path.join(self.root, "probe.py"))
        self.assertEqual(self.probe("from .. import __version__\nfrom ..alpha import x\n",
                                    name=os.path.join("sub", "deep.py")), [])

    def test_other_dynamic_forms(self):
        cases = {
            "from importlib import import_module as im\nm = im('yaml')\n": "imports yaml",
            "import importlib\nm = importlib.__import__('yaml')\n": "imports yaml",
            "import builtins\nm = builtins.__import__('yaml')\n": "imports yaml",
            "m = getattr(__builtins__, '__import__')('yaml')\n": "imports <computed>",
            "exec('import yaml')\n": "imports <exec>",
            "eval('1')\n": "imports <eval>",
        }
        for text, line in cases.items():
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertTrue(found and all(line in f for f in found), found)

    def test_any_spelling_of_the_session_package(self):
        names = "names %s" % SESSION_PACKAGE
        for text in ("X = 'claude' '_session'\n", "X = '%s'\n" % SESSION_PACKAGE.replace("_", "-"), "X = 'Claude_Session'\n",
                     "m = __import__('%s.land')\n" % SESSION_PACKAGE):
            with self.subTest(text=text):
                found = self.probe(text)
                self.assertTrue(any(names in f for f in found), found)

    def test_stdlib_and_own_imports_pass(self):
        self.assertEqual(self.probe(
            "import os\nimport subprocess as sp\nfrom . import __version__\n"
            "from agentik_runner import x\nimport agentik_runner.y\n"
            "def f():\n    import json, typing\n    return __import__('re')\n"), [])


if __name__ == "__main__":
    unittest.main()
