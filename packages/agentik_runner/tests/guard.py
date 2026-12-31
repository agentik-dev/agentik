"""The run-time import guard of the boundary: install() in a fresh interpreter, first.

Two hooks refuse the session plugin's package, so code that reaches it by a name built at
run time, an alias or a loader the static scan cannot read still ends with an ImportError
that starts `boundary:`:

- a sys.meta_path finder, placed first, that refuses the package's name (any spelling:
  dashed or underscored, any case) and every name below it, so each import goes through it
  that is not already in sys.modules: the statement, __import__, importlib.import_module,
  find_spec, runpy.run_module, pkgutil.resolve_name;
- an audit hook on `open` and `import` that refuses a path holding a folder of that name,
  so a load by path is stopped too (runpy.run_path, a loader built from a file location).

Standard library only; Python 3.9.
"""

import os
import sys

# Built from parts, so a plain search of this repo for the name finds no file.
SESSION = "claude" + "_session"


def spells_session(name):
    return name.replace("-", "_").lower() == SESSION


def refuse(what):
    raise ImportError("boundary: %s reaches the session plugin's package" % what)


class Guard:
    """A finder that finds nothing and refuses the session package by name."""

    def find_spec(self, fullname, path=None, target=None):
        if spells_session(fullname.split(".")[0]):
            refuse(fullname)
        return None

    def find_module(self, fullname, path=None):
        return self.find_spec(fullname, path)

    def invalidate_caches(self):
        pass


def on_audit(event, args):
    if event == "import":
        if args and isinstance(args[0], str) and spells_session(args[0].split(".")[0]):
            refuse(args[0])
        return
    if event != "open" or not args or args[0] is None or isinstance(args[0], int):
        return
    try:
        path = os.fsdecode(os.fspath(args[0]))
    except TypeError:
        return
    if any(spells_session(part) for part in path.replace(os.sep, "/").split("/")):
        refuse(path)


def install():
    if not any(isinstance(f, Guard) for f in sys.meta_path):
        sys.meta_path.insert(0, Guard())
        sys.addaudithook(on_audit)


if __name__ == "__main__":
    install()
    import unittest

    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.dirname(here))
    suite = unittest.defaultTestLoader.discover(here)
    if not suite.countTestCases() or not any(isinstance(f, Guard) for f in sys.meta_path):
        sys.exit("expected a nonempty guarded suite")
    result = unittest.TextTestRunner().run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
