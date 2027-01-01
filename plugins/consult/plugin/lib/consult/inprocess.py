"""The five script checkers, run in check's own process (packet cn1-consult-inprocess-m2 R1 to
R3; ADR 1.2).

Each is this plugin's copy under `checkers/`, the file `make copies` holds equal to `scripts/`,
so the code that runs is the owning tool's own. It is loaded once, by its path (the names have
no `.py`), and compiled in memory, so no bytecode is written beside it. A call runs as a child
ran: with the child's environment (check.child_env) as `os.environ`, in the repo's top, with an
empty stdin, and with stdout and stderr captured, so nothing a checker prints reaches check's
own output; the caller reads what a checker's `main` printed as that run's output. The two
streams a checker sees are the same two objects for every load and call of the process, so one
kept from the load writes to the call that is running (R11).

The contract of a checker run here (R13). A child's process ended with its call; this one goes on,
so a checker keeps and alters no process-wide state between calls. Its load and its call leave no
stream kept, none put in the place of `sys.stdout` or `sys.stderr`, no attribute of a stream set,
no logging handler added, and every setting of the process as it was. Its own module keeps nothing
of a call but a memo whose key alone gives its value. This holds for the table's five, and
tests/test_cn1_contract.py walks each of them for it. A checker that breaks it is not run here as
its child would run (a handler added in each call writes once more in each later one): it is
mended, or it runs as a child.
"""

import contextlib
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKERS = os.path.join(HERE, "checkers")
LOADED: dict[str, types.ModuleType] = {}


class NotStarted(Exception):
    """The call could not be set up in the repo's top: the same as a child that did not start."""


def load(name):
    """The module of the script checker `name`, loaded from `checkers/` on its first use."""
    mod = LOADED.get(name)
    if mod is None:
        path = os.path.join(CHECKERS, name)
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        mod = types.ModuleType("consult_checker_" + name.replace("-", "_"))
        mod.__file__ = path
        exec(compile(source, path, "exec"), mod.__dict__)
        LOADED[name] = mod
    return mod


class Forward(io.TextIOBase):
    """A text stream that lives as long as the process and writes to its current `target`: a
    buffer nobody reads, but for the length of a call."""

    def __init__(self):
        super(Forward, self).__init__()
        self.discard()

    def discard(self):
        self.target = io.StringIO()

    def write(self, text):
        return self.target.write(text)

    def flush(self):
        self.target.flush()

    def writable(self):
        return True

    def close(self):
        """Nothing: a checker that closes its stream ends neither the next call's nor this
        call's buffer, which is still to be read."""

    def __getattr__(self, name):
        return getattr(self.target, name)


STDOUT, STDERR = Forward(), Forward()


@contextlib.contextmanager
def as_child(env, cwd):
    """The block runs with `env` as the environment, in `cwd`, stdin empty and what it prints
    thrown away, but inside `printing_to`; all five are put back after it, whatever it raised."""
    saved = dict(os.environ)
    try:
        here = os.getcwd()
    except OSError:
        here = None
    streams = sys.stdin, sys.stdout, sys.stderr
    try:
        os.chdir(cwd)
    except OSError as exc:
        raise NotStarted(exc.strerror or str(exc))
    os.environ.clear()
    os.environ.update(env)
    sys.stdin, sys.stdout, sys.stderr = io.StringIO(""), STDOUT, STDERR
    try:
        yield
    finally:
        sys.stdin, sys.stdout, sys.stderr = streams
        STDOUT.discard()
        STDERR.discard()
        os.environ.clear()
        os.environ.update(saved)
        if here is not None:
            try:
                os.chdir(here)
            except OSError:
                pass


@contextlib.contextmanager
def printing_to(out, err):
    """Inside `as_child`, the block's stdout and stderr are written to `out` and `err`, by a
    stream kept from an earlier block too; a stream the load put in their place is not used."""
    sys.stdout, sys.stderr = STDOUT, STDERR
    STDOUT.target, STDERR.target = out, err
    try:
        yield
    finally:
        STDOUT.discard()
        STDERR.discard()
