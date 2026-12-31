"""The review is advisory: no result of it refuses, changes or removes a saved draft.

The measurement CLI runs in this process with every write, removal, rename, mode change and
child process made to raise. A judgment that rates every axis an edit and both checks a
failure must still exit 0, leave the draft's bytes and metadata and the folder as they were,
and leave the plain measurement, the gate's input, as it was. No model and no child runs.
"""
import builtins
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
SCRIPTS = PLUGIN / "scripts"
DRAFT = "Run `demo erase` to preview the files.\nDelete the originals.\n"
JUDGE = {"name": "fixture", "version": "1", "method": "manual comparison"}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


class Refused(AssertionError):
    pass


def _refuse(name):
    def call(*args, **kwargs):
        raise Refused("advisory review called %s%r" % (name, args[:2]))
    return call


@contextlib.contextmanager
def read_only_process():
    """Reads pass; every way this process could write, remove or start a child raises."""
    real_open = builtins.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if any(c in mode for c in "wax+"):
            raise Refused("advisory review opened %s with mode %s" % (file, mode))
        return real_open(file, mode, *args, **kwargs)

    real_os_open = os.open

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & WRITE_FLAGS:
            raise Refused("advisory review opened %s for writing" % (path,))
        return real_os_open(path, flags, *args, **kwargs)

    patches = [mock.patch.object(builtins, "open", guarded_open),
               mock.patch.object(io, "open", guarded_open),
               mock.patch.object(os, "open", guarded_os_open),
               mock.patch.object(subprocess, "Popen", _refuse("subprocess.Popen")),
               mock.patch.object(shutil, "rmtree", _refuse("shutil.rmtree")),
               mock.patch.object(shutil, "move", _refuse("shutil.move"))]
    for name in ("remove", "unlink", "rename", "replace", "rmdir", "mkdir", "makedirs", "chmod",
                 "utime", "truncate", "symlink", "link", "system", "execv", "execve", "fork",
                 "posix_spawn"):
        if hasattr(os, name):
            patches.append(mock.patch.object(os, name, _refuse("os." + name)))
    for name in ("write_text", "write_bytes", "unlink", "rename", "replace", "touch", "chmod",
                 "mkdir", "rmdir"):
        patches.append(mock.patch.object(Path, name, _refuse("Path." + name)))
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        yield


def load_measure():
    spec = importlib.util.spec_from_file_location("respeak_measure_advisory", SCRIPTS / "respeak-measure.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def snapshot(root):
    return sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_mode,
                   p.read_bytes() if p.is_file() else None) for p in root.rglob("*"))


class AdvisoryOnly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / "project"
        self.doc = self.project / "docs" / "start.md"
        self.doc.parent.mkdir(parents=True)
        self.doc.write_text(DRAFT, encoding="utf-8")
        (self.project / ".git").mkdir()
        self.judgment = self.home / "judgment.json"
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("RESPEAK_", "CLAUDE_"))}
        env.update(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home / ".claude"))
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.dict(os.environ, env, clear=True))
        stack.enter_context(mock.patch.object(sys, "dont_write_bytecode", True))
        cwd = os.getcwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, cwd)
        self.measure = load_measure()
        self.addCleanup(sys.modules.pop, "respeak_measure_advisory", None)

    def run_main(self, *args):
        """(exit code, stdout) of the CLI's main, under the read-only guard."""
        out = io.StringIO()
        code = 0
        with read_only_process(), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                rc = self.measure.main(["docs/start.md", "--json", *args])
                code = rc or 0
            except SystemExit as exc:
                code = exc.code or 0
        return code, out.getvalue()

    def negative(self, mode):
        code, out = self.run_main("--review", mode, "--genre", "first-use guide")
        self.assertEqual(code, 0, out)
        review = json.loads(out)["review"]
        review["evaluator"] = JUDGE
        lines = DRAFT.rstrip("\n").split("\n")
        quote = dict(first_line=1, last_line=2, quote="\n".join(lines), confidence=1,
                     reason="The procedure contradicts the fixture.")
        review["assessments"] = {axis: dict(quote, decision="edit", edit="Use `demo check`.")
                                 for axis in ("reader_fit", "order", "wording", "voice")}
        review["assessments"].update({axis: dict(quote, decision="failed", evidence="Fixture procedure.")
                                      for axis in ("facts", "reader_success")})
        with open(self.judgment, "w", encoding="utf-8") as f:
            json.dump(review, f)
        return review

    def test_a_rejecting_judgment_neither_refuses_nor_touches_the_draft(self):
        plain_args = ("--config", str(PLUGIN / "config/respeak.config.yaml"), "--fail-on", "warn")
        plain_before = self.run_main(*plain_args)
        for mode in ("shared", "effective"):
            with self.subTest(mode=mode):
                review = self.negative(mode)
                before = snapshot(self.home)
                code, out = self.run_main("--review", mode, "--genre", "first-use guide",
                                          "--judgment", str(self.judgment))
                self.assertEqual(code, 0, out)
                packet = json.loads(out)
                self.assertTrue(packet["advisory"])
                self.assertEqual(packet["review"]["assessments"], review["assessments"])
                self.assertEqual(packet["review"]["assessments"]["facts"]["decision"], "failed")
                self.assertEqual(snapshot(self.home), before)
                self.assertEqual(self.doc.read_bytes(), DRAFT.encode())
                self.assertEqual(self.run_main(*plain_args), plain_before)
                self.assertEqual(json.loads(plain_before[1])[0], packet["measurement"])

    def test_the_guard_sees_a_write(self):
        # The control: the guard must refuse a write, or the test above proves nothing.
        with read_only_process():
            with self.assertRaises(Refused):
                self.doc.write_text("changed\n")
            with self.assertRaises(Refused):
                with open(self.doc, "a"):
                    pass
            with self.assertRaises(Refused):
                os.unlink(self.doc)
            with self.assertRaises(Refused):
                subprocess.run(["true"])
        self.assertEqual(self.doc.read_bytes(), DRAFT.encode())


if __name__ == "__main__":
    unittest.main()
