"""Tests of check-affected's preflight: before --run starts the first component, each selected
component's interpreters and tools resolve, and a missing one stops the run at once with the
component, the path and the fix (hq session 2026-12-13-9, job 7764)."""

import os
import stat
import subprocess
import time
import unittest

from test_affected import SCRIPT
from test_import import AFFECTED, ENV, IMPORT, PY, Base, commit, git, make_repo


def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TableTest(unittest.TestCase):
    def test_every_row_of_the_real_components_tsv_has_an_entry(self):
        rows = [l.split("\t")[0] for l in (AFFECTED.parent.parent / "components.tsv")
                .read_text().splitlines() if l[:1].isalpha()]
        self.assertEqual(sorted(rows), sorted(SCRIPT.NEEDS))

    def test_session_names_both_virtualenvs(self):
        needs = [n for n, _when, _fix in SCRIPT.NEEDS["session"]]
        self.assertIn(".venv/bin/python", needs)
        self.assertIn(".venv-floor/bin/python", needs)

    def test_each_makefile_that_resolves_python3_through_pyenv_is_in_the_table(self):
        """The resolved interpreter (row p1b-check-guards R2): every component whose Makefile
        takes `pyenv which python3` is listed, with the very expression its Makefile runs."""
        top = AFFECTED.parent.parent
        rows = [l.split("\t")[:2] for l in (top / "components.tsv").read_text().splitlines()
                if l[:1].isalpha()]
        by_pyenv = {name for name, prefix in rows
                    if "pyenv which python3" in (top / prefix / "Makefile").read_text()}
        self.assertGreaterEqual(len(by_pyenv), 5, by_pyenv)
        self.assertLessEqual(by_pyenv, set(SCRIPT.RESOLVES))
        prefixes = dict(rows)
        for name, expr in SCRIPT.RESOLVES.items():
            self.assertIn("$(shell %s)" % expr,
                          (top / prefixes[name] / "Makefile").read_text(), name)


class FunctionTest(Base):
    """preflight(root, [(name, prefix)], path=..., pyenv=...) on a plain folder."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "wt"
        self.bin = self.tmp / "bin"
        for tool in ("claude", "go", "gofmt", "python3", "bash", "node"):
            _exe(self.bin / tool)
        self.pyenv = self.tmp / "pyenv"

    def faults(self, *names, **kw):
        prefix = {"session": "plugins/session", "relay": "plugins/relay",
                  "decisions": "plugins/decisions", "site": "docs", "spec": "plugins/spec"}
        kw.setdefault("path", str(self.bin))
        kw.setdefault("pyenv", str(self.pyenv))
        kw.setdefault("environ", {})
        return SCRIPT.preflight(self.root, [(n, prefix[n]) for n in names], **kw)

    def test_a_missing_venv_is_a_fault_with_the_component_the_path_and_the_fix(self):
        (self.root / "plugins/session").mkdir(parents=True)
        faults = self.faults("session")
        self.assertEqual(len(faults), 2, faults)
        line = faults[0]
        self.assertIn("session", line)
        self.assertIn(str(self.root / "plugins/session/.venv/bin/python"), line)
        self.assertIn("fix:", line)
        self.assertIn("make -C", line)

    def test_a_dangling_link_is_a_fault(self):
        d = self.root / "plugins/session"
        d.mkdir(parents=True)
        os.symlink(str(self.tmp / "gone"), str(d / ".venv"))
        _exe(d / ".venv-floor/bin/python")
        faults = self.faults("session")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn(".venv/bin/python", faults[0])

    def test_both_venvs_present_is_no_fault(self):
        d = self.root / "plugins/session"
        _exe(d / ".venv/bin/python")
        _exe(d / ".venv-floor/bin/python")
        self.assertEqual(self.faults("session"), [])

    def test_a_tool_missing_from_path_is_a_fault(self):
        (self.root / "plugins/relay").mkdir(parents=True)
        (self.bin / "go").unlink()
        faults = self.faults("relay")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("relay", faults[0])
        self.assertIn("go", faults[0])
        self.assertIn("PATH", faults[0])

    def test_a_pyenv_pin_absent_from_the_versions_is_a_fault_where_pyenv_has_versions(self):
        d = self.root / "plugins/decisions"
        d.mkdir(parents=True)
        (d / ".python-version").write_text("agentik-decisions\nold-decisions\n")
        (self.pyenv / "versions/3.12.7/bin").mkdir(parents=True)
        faults = self.faults("decisions")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("agentik-decisions", faults[0])
        self.assertIn("pyenv", faults[0])

    def test_the_pin_second_line_is_taken_as_pyenv_takes_it(self):
        d = self.root / "plugins/decisions"
        d.mkdir(parents=True)
        (d / ".python-version").write_text("agentik-decisions\nold-decisions\n")
        _exe(self.pyenv / "versions/old-decisions/bin/python3")
        self.assertEqual(self.faults("decisions"), [])

    def test_no_pyenv_versions_folder_skips_the_pin_as_the_makefile_falls_back(self):
        d = self.root / "plugins/decisions"
        d.mkdir(parents=True)
        (d / ".python-version").write_text("agentik-decisions\n")
        self.assertEqual(self.faults("decisions"), [])

    def test_node_is_needed_by_site_only_with_node_modules_or_ci(self):
        d = self.root / "docs"
        d.mkdir(parents=True)
        (self.bin / "node").unlink()
        self.assertEqual(self.faults("site"), [])
        self.assertEqual(len(self.faults("site", environ={"CI": "1"})), 1)
        (d / "node_modules").mkdir()
        self.assertEqual(len(self.faults("site")), 1)

    def _pyenv_which(self, answer):
        """A fake pyenv on PATH whose `which python3` prints answer and exits 0."""
        p = _exe(self.bin / "pyenv")
        p.write_text('#!/bin/sh\n[ "$1" = which ] && echo %s\nexit 0\n' % answer)

    def test_a_resolved_interpreter_that_is_missing_is_a_fault(self):
        (self.root / "plugins/spec").mkdir(parents=True)
        gone = self.tmp / "pyenv/versions/3.12.7/bin/python3"
        self._pyenv_which(gone)
        faults = self.faults("spec")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("spec", faults[0])
        self.assertIn(str(gone), faults[0])
        self.assertIn("fix:", faults[0])

    def test_a_resolved_interpreter_that_does_not_run_is_a_fault(self):
        (self.root / "plugins/spec").mkdir(parents=True)
        broken = self.tmp / "shims/python3"
        _exe(broken).write_text("#!/bin/sh\necho 'pyenv: version is not installed' >&2\nexit 127\n")
        self._pyenv_which(broken)
        faults = self.faults("spec")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn(str(broken), faults[0])
        self.assertIn("not installed", faults[0])

    def test_no_pyenv_and_no_python3_resolves_nothing_and_is_a_fault(self):
        (self.root / "plugins/spec").mkdir(parents=True)
        (self.bin / "python3").unlink()
        faults = self.faults("spec")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("spec", faults[0])
        self.assertIn("python3", faults[0])

    def test_the_interpreter_pyenv_resolves_is_the_one_checked(self):
        (self.root / "plugins/spec").mkdir(parents=True)
        (self.bin / "python3").unlink()
        good = _exe(self.tmp / "pyenv/versions/3.12.7/bin/python3")
        self._pyenv_which(good)
        self.assertEqual(self.faults("spec"), [])

    def test_pyenv_failing_falls_back_to_python3_on_path_as_the_makefile_does(self):
        (self.root / "plugins/spec").mkdir(parents=True)
        p = _exe(self.bin / "pyenv")
        p.write_text("#!/bin/sh\nexit 1\n")
        self.assertEqual(self.faults("spec"), [])

    def test_twelve_components_resolve_in_under_a_second(self):
        rows = [l.split("\t")[:2] for l in (AFFECTED.parent.parent / "components.tsv")
                .read_text().splitlines() if l[:1].isalpha()]
        t = time.monotonic()
        SCRIPT.preflight(self.root, rows, path=str(self.bin), pyenv=str(self.pyenv), environ={})
        self.assertLess(time.monotonic() - t, 1.0)


class RunTest(Base):
    """--run with a component named session: the preflight stops the run before any check."""

    def setUp(self):
        super().setUp()
        src = make_repo(self.tmp / "src-session", {
            "x.txt": "s\n", ".gitignore": ".venv\n.venv-floor\n",
            "Makefile": "check:\n\t@echo session-check\n"})
        make_repo(self.tmp / "src-other", {"y.txt": "o\n", "Makefile": "check:\n\t@echo other-check\n"})
        del src
        commit(self.mono, {
            "components.tsv": "# name\tprefix\tsource\nother\tpackages/other\tsrc-other\n"
                              "session\tplugins/session\tsrc-session\n",
            "depends.tsv": "# name\tdepends on\nother\nsession\n",
        }, "two components")
        out = self.run_script(IMPORT, "--sources", str(self.tmp))
        self.assertEqual(out.returncode, 0, out.stderr)
        git(self.mono, "checkout", "-q", "-b", "work")
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        _exe(self.tmp / "bin/claude")

    def run_script(self, script, *args, cwd=None):
        env = dict(ENV, PATH=str(self.tmp / "bin") + os.pathsep + ENV["PATH"])
        return subprocess.run([PY, str(script), *args], cwd=str(cwd or self.mono), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_a_missing_venv_stops_the_run_before_the_first_component(self):
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertNotIn("-check", out.stdout)
        self.assertIn("preflight: session", out.stderr)
        self.assertIn("plugins/session/.venv/bin/python", out.stderr)

    def test_with_the_venvs_the_run_goes_on(self):
        _exe(self.mono / "plugins/session/.venv/bin/python")
        _exe(self.mono / "plugins/session/.venv-floor/bin/python")
        out = self.run_script(AFFECTED, "--run")
        self.assertIn("session-check", out.stdout, out.stderr)
        self.assertIn("other-check", out.stdout)

    def test_each_component_is_announced_on_stderr_before_it_runs(self):
        """p1b Change 3: the gate names the last of these lines when its wall cuts a job."""
        _exe(self.mono / "plugins/session/.venv/bin/python")
        _exe(self.mono / "plugins/session/.venv-floor/bin/python")
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = [l for l in out.stderr.splitlines() if l.startswith("check-affected: run ")]
        self.assertEqual(lines, ["check-affected: run 1/2 other", "check-affected: run 2/2 session"])
        self.assertNotIn("check-affected: run", out.stdout)

    def test_preflight_alone_reports_and_runs_nothing(self):
        out = self.run_script(AFFECTED, "--preflight")
        self.assertEqual(out.returncode, 2)
        self.assertNotIn("-check", out.stdout)
        _exe(self.mono / "plugins/session/.venv/bin/python")
        _exe(self.mono / "plugins/session/.venv-floor/bin/python")
        out = self.run_script(AFFECTED, "--preflight")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("preflight: ok", out.stdout)


if __name__ == "__main__":
    unittest.main()
