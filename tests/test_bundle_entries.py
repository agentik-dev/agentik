"""Every runtime entry point and hook of the session and relay plugins finds the runner package in
its own plugin/lib/_vendor/ (row mr3-build, R16): each is run from a copy of the plugin's plugin/
folder alone, outside the repository, with PYTHONPATH unset, so no checkout's packages/ and no
test's import path can serve it. ENTRIES is the list; a new entry point is a red test until it is
named here, and run. MODULES is the same for the module forms (`python3 -m <module>`, run in
plugin/lib, the form a package's own help and the session Makefile's doctor print): each module of
a package of lib/ that holds a `__main__` guard, and each package with a `__main__.py`; the package
puts its own _vendor/ on the path (review 2's B1, R22).

How each is run: a launcher or runner with the verb that imports the CLI (and with it
agentik_runner); each command of hooks.json with `{}` on stdin; relay's hooks/run is a shell shim
that execs the relay binary, never Python, and is held to that shape and not run (no relay binary
is run outside make's harness)."""

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# plugin: {path below plugin/: the arguments it is run with, or None where it is not run}
ENTRIES = {
    "session": {
        "bin/agentik": ["--version"],
        "bin/agentik-session": ["--version"],
        "hooks/run": None,                       # each hooks.json command, below
        "hooks/unstarted": ["SessionStart", "no launcher"],     # what hooks/run hands a fault to
        "lib/agentik-session": ["--version"],
        "lib/claude_session/prune.py": ["--help"],
        "scripts/record": ["--help"],
    },
    "relay": {
        "bin/agentik": ["--version"],
        "bin/agentik-relay-serve": ["--version"],
        "hooks/run": None,                       # the relay binary's shim, not Python
        "lib/agentik-relay-serve": ["--version"],
    },
}
# plugin: {module run with -m in plugin/lib: the arguments it is run with}
MODULES = {
    "session": {
        "claude_session": ["--version"],
        "claude_session.cli": ["--version"],
        "claude_session.prune": ["--help"],
        "claude_session.reconcile.idle": ["--help"],
    },
    "relay": {},
}
RUNNERS = {"session": "lib/agentik-session", "relay": "lib/agentik-relay-serve"}
BOOT = 'sys.path.insert(1, os.path.join(sys.path[0], "_vendor"))'


def entries_of(plugin_dir):
    """The entry points a plugin's tree holds: each executable file outside _vendor/ and bytecode
    folders, each runner at lib/'s top (a file with no suffix but the conf), each hooks.json
    command's script."""
    found = set()
    for here, dirs, names in os.walk(plugin_dir):
        dirs[:] = [d for d in dirs if d not in ("_vendor", "__pycache__", "node_modules")]
        for n in names:
            p = Path(here) / n
            rel = str(p.relative_to(plugin_dir))
            if os.access(str(p), os.X_OK) and not p.is_symlink():
                found.add(rel)
            elif Path(here) == plugin_dir / "lib" and "." not in n:
                found.add(rel)
    hooks = json.loads((plugin_dir / "hooks" / "hooks.json").read_text())["hooks"]
    for groups in hooks.values():
        for group in groups:
            for h in group["hooks"]:
                found.add(h["command"].split()[0].strip('"').replace("${CLAUDE_PLUGIN_ROOT}/", ""))
    return found


def modules_of(plugin_dir):
    """The module entry points lib/ holds outside _vendor/ and bytecode folders: each package with a
    __main__.py (by the package's name), each module with a `__main__` guard (by its dotted name)."""
    lib = plugin_dir / "lib"
    found = set()
    for here, dirs, names in os.walk(lib):
        dirs[:] = [d for d in dirs if d not in ("_vendor", "__pycache__", "node_modules")]
        for n in names:
            if not n.endswith(".py"):
                continue
            p = Path(here) / n
            parts = list(p.relative_to(lib).with_suffix("").parts)
            if n == "__main__.py":
                found.add(".".join(parts[:-1]))
            elif main_guard(p.read_text()):
                found.add(".".join(parts[:-1] if n == "__init__.py" else parts))
    return found


def main_guard(text):
    """True where the module's top level holds `if __name__ == "__main__":` in any spelling: the
    sides either way round, any spacing, quotes or parentheses (review 3's N1), and anywhere in the
    `if`'s test, with `and`, `or` or chained (review 4's B1). A module that does not parse is read
    by a loose pattern of the same comparison."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return bool(re.search(r"""__name__\s*==\s*['"]__main__['"]|['"]__main__['"]\s*==\s*__name__""",
                              text))
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        for test in ast.walk(node.test):
            if not isinstance(test, ast.Compare):
                continue
            operands = [test.left] + list(test.comparators)
            for op, pair in zip(test.ops, zip(operands, operands[1:])):
                if (isinstance(op, ast.Eq)
                        and any(isinstance(s, ast.Name) and s.id == "__name__" for s in pair)
                        and any(isinstance(s, ast.Constant) and s.value == "__main__" for s in pair)):
                    return True
    return False


def hook_commands(plugin_dir):
    hooks = json.loads((plugin_dir / "hooks" / "hooks.json").read_text())["hooks"]
    return sorted({h["command"] for groups in hooks.values() for g in groups for h in g["hooks"]})


class EntryPointsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="bundle-entries-")
        self.tmp = Path(os.path.realpath(self._tmp.name))
        home = self.tmp / "home"
        home.mkdir()
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(self.tmp),
                    "XDG_STATE_HOME": str(home / "s"), "XDG_CONFIG_HOME": str(home / "c"),
                    "XDG_DATA_HOME": str(home / "d"), "XDG_CACHE_HOME": str(home / "k"),
                    "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C"}

    def tearDown(self):
        self._tmp.cleanup()

    def copy(self, name):
        dest = self.tmp / name / "plugin"
        shutil.copytree(str(ROOT / "plugins" / name / "plugin"), str(dest), symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        return dest

    def run_entry(self, plugin_dir, rel, args, stdin=None):
        path = plugin_dir / rel
        argv = (["/usr/bin/python3", "-I", str(path)] if rel.startswith("lib/") else [str(path)]) + args
        return subprocess.run(argv, cwd=str(self.tmp), env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(plugin_dir)),
                              input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              timeout=60)

    def assert_ran(self, r, what):
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, "%s: %s" % (what, out[-600:]))
        for word in ("Traceback", "ModuleNotFoundError", "agentik_runner"):
            self.assertNotIn(word, out, what)

    def test_the_list_is_every_entry_point_each_plugin_holds(self):
        for name, listed in ENTRIES.items():
            with self.subTest(plugin=name):
                self.assertEqual(sorted(entries_of(ROOT / "plugins" / name / "plugin")), sorted(listed))

    def test_the_module_list_is_every_module_entry_point_each_plugin_holds(self):
        for name, listed in MODULES.items():
            with self.subTest(plugin=name):
                self.assertEqual(sorted(modules_of(ROOT / "plugins" / name / "plugin")), sorted(listed))

    def test_a_main_guard_is_found_in_each_spelling(self):
        # Review 3's N1 (R31): a guard with no spaces, its sides swapped, or in parentheses is a
        # module entry point as the plain spelling is; a guard below another block is not.
        # Review 4's B1 (R36): the comparison anywhere in the `if`'s test, with `and`, `or` or
        # chained, is one too.
        lib = self.tmp / "p" / "lib"
        (lib / "pkg").mkdir(parents=True)
        (lib / "pkg" / "__init__.py").write_text("")
        guards = {"plain": 'if __name__ == "__main__":',
                  "single": "if __name__ == '__main__' :",
                  "tight": 'if __name__=="__main__":',
                  "swapped": 'if "__main__" == __name__:',
                  "parens": 'if (__name__ == "__main__"):',
                  "with_and": 'if __name__ == "__main__" and len(sys.argv) >= 1:',
                  "with_or": 'if __name__ == "__main__" or False:',
                  "chained": 'if __name__ == "__main__" == __name__:'}
        for key, guard in guards.items():
            (lib / "pkg" / (key + ".py")).write_text("import sys\n\n\n%s\n    sys.exit(0)\n" % guard)
        (lib / "pkg" / "nested.py").write_text('def f():\n    if __name__ == "__main__":\n        pass\n')
        (lib / "pkg" / "other.py").write_text('if __name__ != "__main__":\n    pass\n')
        self.assertEqual(sorted(modules_of(self.tmp / "p")), sorted("pkg." + k for k in guards))

    def test_each_module_entry_runs_in_lib_of_a_copy_of_plugin_alone_with_no_pythonpath(self):
        for name, listed in MODULES.items():
            plugin_dir = self.copy(name)
            for module, args in sorted(listed.items()):
                with self.subTest(plugin=name, module=module):
                    r = subprocess.run(["/usr/bin/python3", "-B", "-m", module] + args,
                                       cwd=str(plugin_dir / "lib"),
                                       env=dict(self.env, CLAUDE_PLUGIN_ROOT=str(plugin_dir)),
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       timeout=60)
                    self.assert_ran(r, "%s -m %s" % (name, module))

    def test_each_runner_puts_its_own_vendor_folder_on_the_import_path(self):
        for name, rel in RUNNERS.items():
            with self.subTest(plugin=name):
                lines = (ROOT / "plugins" / name / "plugin" / rel).read_text().splitlines()
                self.assertIn(BOOT, [ln.split("  #")[0] for ln in lines])

    def test_each_entry_runs_from_a_copy_of_plugin_alone_with_no_pythonpath(self):
        for name, listed in ENTRIES.items():
            plugin_dir = self.copy(name)
            for rel, args in sorted(listed.items()):
                if args is None:
                    continue
                with self.subTest(plugin=name, entry=rel):
                    self.assert_ran(self.run_entry(plugin_dir, rel, args), "%s %s" % (name, rel))

    def test_each_session_hook_command_runs_from_the_copy(self):
        plugin_dir = self.copy("session")
        env = dict(self.env, CLAUDE_PLUGIN_ROOT=str(plugin_dir))
        for command in hook_commands(ROOT / "plugins" / "session" / "plugin"):
            with self.subTest(command=command):
                r = subprocess.run(["/bin/sh", "-c", command], cwd=str(self.tmp), env=env, input="{}",
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
                self.assert_ran(r, command)

    def test_relays_hook_shim_runs_no_python(self):
        shim = (ROOT / "plugins" / "relay" / "plugin" / "hooks" / "run").read_text()
        code = [ln for ln in shim.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        self.assertFalse([ln for ln in code if "python" in ln], code)
        self.assertTrue(any('hook "$1"' in ln for ln in code), code)
        for command in hook_commands(ROOT / "plugins" / "relay" / "plugin"):
            self.assertTrue(command.startswith('"${CLAUDE_PLUGIN_ROOT}/hooks/run" '), command)


if __name__ == "__main__":
    unittest.main()
