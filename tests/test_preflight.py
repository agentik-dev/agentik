"""Tests of check-affected's preflight: before --run starts the first component, each selected
component's interpreters and tools resolve, and a missing one stops the run at once with the
component, the path and the fix (hq session 2026-12-13-9, job 7764)."""

import os
import re
import resource
import stat
import subprocess
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # its siblings, run by name
from test_affected import SCRIPT  # noqa: E402
from test_import import AFFECTED, ENV, IMPORT, PY, Base, commit, git, make_repo  # noqa: E402


def _processor_seconds():
    """This process's and its ended children's: the wall's clock also counts the other
    processes of the run (scripts/root-tests) and the machine's load."""
    return sum(sum(resource.getrusage(who)[:2])
               for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))


def _exe(path, body="exit 0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n%s\n" % body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


# a fake python3 that runs: `-c ''` exits 0, and a non-empty `-c` prints its own path, as
# respeak's `python3 -c 'import sys; print(sys.executable)'` does
PY3 = '[ "$1" = -c ] && [ -n "$2" ] && echo "$0"\nexit 0'
# a pyenv shim whose version is gone
GONE = "echo \"pyenv: version '3.11.9' is not installed\" >&2\nexit 127"
ROWS = dict(l.split("\t")[:2] for l in (AFFECTED.parent.parent / "components.tsv").read_text()
            .splitlines() if l[:1].isalpha())


class TableTest(unittest.TestCase):
    def test_every_row_of_the_real_components_tsv_has_an_entry(self):
        rows = [l.split("\t")[0] for l in (AFFECTED.parent.parent / "components.tsv")
                .read_text().splitlines() if l[:1].isalpha()]
        self.assertEqual(sorted(rows), sorted(SCRIPT.NEEDS))

    def test_session_names_both_virtualenvs(self):
        needs = [n for n, _when, _fix in SCRIPT.NEEDS["session"]]
        self.assertIn(".venv/bin/python", needs)
        self.assertIn(".venv-floor/bin/python", needs)

    def test_session_names_no_python3_on_path_since_its_makefile_puts_its_venv_first(self):
        """R12 (it corrects R5): session's `lint` runs a bare `python3 -m compileall`, but its
        Makefile exports PATH with .venv/bin first, so that python3 is the venv's, which the row
        checks; the python3 on the gate's PATH is not named."""
        text = (AFFECTED.parent.parent / "plugins/session/Makefile").read_text()
        self.assertIn("python3 -m compileall", text)
        self.assertEqual(text.splitlines()[2], "export PATH := $(CURDIR)/.venv/bin:$(PATH)")
        self.assertNotIn("python3", [n for n, _when, _fix in SCRIPT.NEEDS["session"]])

    def test_the_table_holds_every_component_that_resolves_an_interpreter_by_an_expression(self):
        """R5: each Makefile whose PY or PYTHON is set from a $(shell ...) is in RESOLVES, nine
        today, and each expression is the one its Makefile runs (respeak's in its parts)."""
        top = AFFECTED.parent.parent
        texts = {name: (top / prefix / "Makefile").read_text() for name, prefix in ROWS.items()}
        by_shell = {name for name, text in texts.items()
                    if re.search(r"^(PY|PYTHON) *:?=.*\$\(shell ", text, re.M)}
        self.assertEqual(len(by_shell), 9, sorted(by_shell))
        self.assertEqual(set(SCRIPT.RESOLVES), by_shell)
        for name, expr in SCRIPT.RESOLVES.items():
            text = texts[name]
            if name != "respeak":
                self.assertIn("$(shell %s)" % expr.replace("$", "$$"), text, name)
                continue
            venv = re.search(r"^VENV = (\S+)$", text, re.M).group(1)
            old = re.search(r"^VENV_OLD = (\S+)$", text, re.M).group(1)
            fallback = "python3 -c 'import sys; print(sys.executable)'"
            for words in ("PYENV_ROOT ?= $(HOME)/.pyenv",
                          "$(foreach v,$(VENV) $(VENV_OLD),$(PYENV_ROOT)/versions/$(v)/bin/python3)",
                          "PYTHON := $(or $(VENV_PYTHON),$(shell %s))" % fallback):
                self.assertIn(words, text)
            pins = (top / ROWS[name] / ".python-version").read_text().splitlines()[:2]
            self.assertEqual(pins, [venv, old])
            self.assertIn("while [ $n -lt 2 ] && read -r v _;", expr)
            self.assertIn("done < .python-version;", expr)
            self.assertIn('"${PYENV_ROOT:-$HOME/.pyenv}/versions/$v/bin/python3"', expr)
            self.assertTrue(expr.endswith(fallback), expr)

    def test_the_caller_table_holds_every_makefile_that_takes_a_callers_interpreter(self):
        """R13: a Makefile that takes PY or PYTHON from the caller's environment (`ifndef PY`,
        `PYTHON ?=`, `ifeq ($(origin PYTHON),undefined)`) is in CALLER with that name. Session
        too (R15): its test runs ./.venv/bin/python by path, which its row checks, and its
        plugin-version-check and descriptions run $(PYTHON); commons' lint runs its scripts by
        `#!/usr/bin/env python3`, so keeps python3 on PATH."""
        top = AFFECTED.parent.parent
        guards = {"PY": (r"ifndef PY$", r"PY \?= "),
                  "PYTHON": (r"ifndef PYTHON$", r"PYTHON \?= ",
                             r"ifeq \(\$\(origin PYTHON\),undefined\)$")}
        found = {}
        for name, prefix in ROWS.items():
            text = (top / prefix / "Makefile").read_text()
            for var, words in guards.items():
                if any(re.search("^" + w, text, re.M) for w in words):
                    found[name] = var
        self.assertEqual(found["session"], "PYTHON")
        session = (top / "plugins/session/Makefile").read_text()
        self.assertIn("./.venv/bin/python -m pytest", session)
        self.assertIn("\t$(PYTHON) scripts/plugin-version-check", session)
        self.assertEqual(len(found), 9, found)
        self.assertEqual(SCRIPT.CALLER, found)
        self.assertIn("#!/usr/bin/env python3",
                      (top / "packages/commons/scripts/readme-top").read_text().splitlines()[0])
        self.assertIn("python3", [n for n, _when, _fix in SCRIPT.NEEDS["commons"]])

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
        for name in by_pyenv:   # each expression held to its Makefile: the test above, all nine
            self.assertIn("$(shell %s)" % SCRIPT.RESOLVES[name],
                          (top / prefixes[name] / "Makefile").read_text(), name)


class FunctionTest(Base):
    """preflight(root, [(name, prefix)], path=..., pyenv=...) on a plain folder."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "wt"
        self.bin = self.tmp / "bin"
        for tool in ("claude", "go", "gofmt", "bash", "node"):
            _exe(self.bin / tool)
        _exe(self.bin / "python3", PY3)
        self.pyenv = self.tmp / "pyenv"

    def faults(self, *names, **kw):
        kw.setdefault("path", str(self.bin))
        kw.setdefault("pyenv", str(self.pyenv))
        kw.setdefault("environ", {})
        return SCRIPT.preflight(self.root, [(n, ROWS[n]) for n in names], **kw)

    def folders(self, *names):
        for name in names:
            (self.root / ROWS[name]).mkdir(parents=True, exist_ok=True)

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

    def test_a_pyenv_pin_absent_from_the_versions_is_a_fault_where_nothing_resolved_runs(self):
        """R6: the pin is named as the fix where the Makefile's expression resolves nothing."""
        d = self.root / "plugins/decisions"
        d.mkdir(parents=True)
        (d / ".python-version").write_text("agentik-decisions\nold-decisions\n")
        (self.pyenv / "versions/3.12.7/bin").mkdir(parents=True)
        (self.bin / "python3").unlink()
        faults = self.faults("decisions")
        self.assertEqual(len(faults), 2, faults)
        self.assertIn("preflight: decisions resolves no python3", faults[0])
        self.assertIn("agentik-decisions", faults[1])
        self.assertIn("pyenv", faults[1])

    def test_the_pin_second_line_is_taken_as_pyenv_takes_it(self):
        d = self.root / "plugins/decisions"
        d.mkdir(parents=True)
        (d / ".python-version").write_text("agentik-decisions\nold-decisions\n")
        _exe(self.pyenv / "versions/old-decisions/bin/python3")
        self.assertEqual(self.faults("decisions"), [])
        (self.bin / "python3").unlink()   # R6: nothing resolved runs, and the pin is no fault
        faults = self.faults("decisions")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: decisions resolves no python3", faults[0])

    # R6: the review's probes 06 and 07; the preflight refuses no check main runs

    def test_respeak_needs_no_claude_since_its_makefile_skips_that_step(self):
        """Probe 07: respeak's validate prints `skipped` without claude on PATH."""
        self.assertNotIn("claude", [n for n, _when, _fix in SCRIPT.NEEDS["respeak"]])
        self.folders("respeak")
        (self.bin / "claude").unlink()
        self.assertEqual(self.faults("respeak"), [])

    def test_a_pin_absent_from_pyenv_is_no_fault_where_the_makefile_falls_back_to_a_running_one(
            self):
        """Probe 06: pyenv has versions but not the pin, and `pyenv which` or `pyenv prefix`
        fails; each Makefile falls back to python3 on PATH, which runs."""
        names = ("site", "spec", "respeak")
        self.folders(*names)
        _exe(self.bin / "pyenv", "exit 1")
        (self.pyenv / "versions/3.11.9/bin").mkdir(parents=True)
        (self.root / "docs/.python-version").write_text("agentik-site\n")
        (self.root / "plugins/spec/.python-version").write_text("3.12.7\n")
        (self.root / "plugins/respeak/.python-version").write_text("agentik-respeak\nold-respeak\n")
        for name in names:
            self.assertEqual(self.faults(name), [], name)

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

    # R5: the review's probes 01, 03, 04 and 05

    def test_site_and_respeak_resolving_nothing_is_a_fault(self):
        """Probe 01: no pyenv and no python3 on PATH; each Makefile's expression prints nothing."""
        self.folders("site", "respeak")
        (self.bin / "python3").unlink()
        for name in ("site", "respeak"):
            faults = self.faults(name)
            self.assertEqual(len(faults), 1, (name, faults))
            self.assertIn("preflight: %s resolves no python3" % name, faults[0])
            self.assertIn("fix:", faults[0])

    def test_a_python3_on_path_that_does_not_run_is_a_fault_for_each_component_taking_it(self):
        """Probe 03: python3 on PATH is a pyenv shim whose version is gone."""
        names = ("commons", "site", "respeak", "observer", "spec")
        self.folders(*names)
        _exe(self.bin / "python3", GONE)
        for name in names:
            faults = self.faults(name)
            self.assertTrue(faults, name)
            self.assertTrue(all(("preflight: %s " % name) in f for f in faults), faults)
        for name in ("commons", "site", "observer", "spec"):
            self.assertIn("not installed", " ".join(self.faults(name)), name)

    def test_session_with_its_venvs_sound_needs_no_python3_on_path(self):
        """R12, the review's probes 10 and 10b: the venvs hold a running python and python3
        (probe 10: .venv-floor its python alone); python3 on the gate's PATH is absent, or a pyenv
        shim whose version is gone; session has no fault, as at 834ce9387."""
        ses = self.root / "plugins/session"
        for floor in (("python",), ("python", "python3")):
            for n in ("python", "python3"):
                _exe(ses / ".venv/bin" / n, PY3)
            for n in floor:
                _exe(ses / ".venv-floor/bin" / n, PY3)
            if (self.bin / "python3").exists():
                (self.bin / "python3").unlink()
            self.assertEqual(self.faults("session"), [], floor)
            _exe(self.bin / "python3", GONE)
            self.assertEqual(self.faults("session"), [], floor)

    def test_commons_runs_the_python3_on_path_once_and_session_does_not(self):
        """R5 for commons, R12 for session: commons' `PYTHON ?= python3` runs the python3 on
        PATH; session's lint runs its venv's."""
        _exe(self.root / "plugins/session/.venv/bin/python")
        _exe(self.root / "plugins/session/.venv-floor/bin/python")
        self.folders("commons")
        log = self.tmp / "ran.log"
        _exe(self.bin / "python3", 'echo "$PWD" >> %s\nexit 0' % log)
        self.assertEqual(self.faults("session", "commons"), [])
        ran = log.read_text().splitlines()
        self.assertEqual(ran, [str(self.root / "packages/commons")], ran)
        _exe(self.bin / "python3", GONE)
        faults = self.faults("commons")
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: commons runs python3 ", faults[0])
        self.assertIn("exits 127", faults[0])
        self.assertEqual(self.faults("session"), [])

    # R13: the review's probes 11 and 11b; a caller's PY or PYTHON wins in the Makefile

    def test_a_callers_interpreter_that_runs_is_checked_in_place_of_the_expressions(self):
        """Probe 11: python3 on PATH is a shim whose version is gone, and the caller's PY or
        PYTHON names one that runs; site and respeak are new in this slice, spec and decisions
        older (decisions with a pin absent from pyenv). Relay's `PY :=` takes no caller's."""
        good = _exe(self.tmp / "good/python3", PY3)
        _exe(self.bin / "python3", GONE)
        (self.pyenv / "versions/3.12.7/bin").mkdir(parents=True)
        self.folders("decisions")
        (self.root / "plugins/decisions/.python-version").write_text("agentik-decisions\n")
        for name, var in (("site", "PY"), ("respeak", "PYTHON"), ("spec", "PY"),
                          ("decisions", "PY")):
            self.folders(name)
            self.assertTrue(self.faults(name), name)   # the expression's, as before
            self.assertEqual(self.faults(name, environ={var: str(good)}), [], name)
        self.folders("relay")
        self.assertTrue(self.faults("relay", environ={"PY": str(good)}))

    def test_a_callers_interpreter_is_run_once_and_one_that_does_not_run_is_a_fault(self):
        """Commons (new in this slice) and spec: the caller's PYTHON or PY is run once, and its
        failure is named with the variable; commons still runs its python3 on PATH."""
        log = self.tmp / "ran.log"
        mine = _exe(self.tmp / "mine/python3", 'echo "$0" >> %s\nexit 0' % log)
        names = (("commons", "PYTHON"), ("spec", "PY"))
        self.folders(*(n for n, _v in names))
        for name, var in names:
            self.assertEqual(self.faults(name, environ={var: str(mine)}), [], name)
        self.assertEqual(log.read_text().splitlines(), [str(mine)] * 2)
        _exe(mine, GONE)
        for name, var in names:
            faults = self.faults(name, environ={var: str(mine)})
            self.assertEqual(len(faults), 1, faults)
            self.assertIn("preflight: %s runs %s=%s, which exits 127" % (name, var, mine),
                          faults[0])
            self.assertIn("fix: unset %s" % var, faults[0])

    def test_a_callers_name_is_looked_up_on_path_and_an_empty_one_is_the_default(self):
        self.folders("site")
        _exe(self.bin / "python3.12", PY3)
        _exe(self.bin / "python3", GONE)
        self.assertEqual(self.faults("site", environ={"PY": "python3.12"}), [])
        faults = self.faults("site", environ={"PY": "python9"})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("PY=python9", faults[0])
        self.assertIn("not found", faults[0])
        self.assertIn("not installed", " ".join(self.faults("site", environ={"PY": ""})))

    # R15 (review 3's B1): session's `PYTHON ?=` runs its plugin-version-check and descriptions

    def test_session_runs_a_callers_python_and_one_that_does_not_run_is_a_fault(self):
        """The review's probes 14 and 19: session's venvs sound; a caller's PYTHON that exits 127
        or names no file is one fault that names it; a running one, and none, are no fault, and
        with none a python3 on PATH that exits 127 is still none (R12)."""
        ses = self.root / "plugins/session"
        for n in ("python", "python3"):
            _exe(ses / ".venv/bin" / n, PY3)
            _exe(ses / ".venv-floor/bin" / n, PY3)
        gone = _exe(self.tmp / "x/gone-python3", GONE)
        good = _exe(self.tmp / "good/python3", PY3)
        for value in (str(gone), str(self.tmp / "x/missing-python3")):
            faults = self.faults("session", environ={"PYTHON": value})
            self.assertEqual(len(faults), 1, faults)
            self.assertIn("preflight: session ", faults[0])
            self.assertIn("PYTHON=%s" % value, faults[0])
            self.assertIn("fix: unset PYTHON", faults[0])
        self.assertIn("session runs PYTHON=%s, which exits 127" % gone,
                      self.faults("session", environ={"PYTHON": str(gone)})[0])
        self.assertEqual(self.faults("session", environ={"PYTHON": str(good)}), [])
        self.assertEqual(self.faults("session"), [])
        self.assertEqual(self.faults("session", environ={"PY": str(gone)}), [])
        _exe(self.bin / "python3", GONE)
        self.assertEqual(self.faults("session"), [])
        self.assertEqual(self.faults("session", environ={"PYTHON": str(good)}), [])

    def test_session_looks_a_callers_bare_name_up_in_its_venv_first_as_its_makefile_does(self):
        """R19, review 4's probe 20: session's Makefile exports PATH with .venv/bin first, so a
        caller's PYTHON=python3 or python is the venv's; with the venvs sound, the gate's copy
        absent, exiting 127 or running is no fault. A name in neither place and a value that exits
        127 stay one fault each; commons, whose Makefile sets no PATH, still takes the gate's."""
        ses = self.root / "plugins/session"
        for n in ("python", "python3"):
            _exe(ses / ".venv/bin" / n, PY3)
            _exe(ses / ".venv-floor/bin" / n, PY3)
        for value, gate in (("python3", GONE), ("python3", None), ("python", None),
                            ("python", GONE), ("python3", PY3)):
            for n in ("python", "python3"):
                if (self.bin / n).exists():
                    (self.bin / n).unlink()
            if gate:
                _exe(self.bin / value, gate)
            self.assertEqual(self.faults("session", environ={"PYTHON": value}), [],
                             (value, gate is GONE))
        faults = self.faults("session", environ={"PYTHON": "python9"})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: session runs PYTHON=python9, which exits 127", faults[0])
        gone = _exe(self.tmp / "x/gone-python3", GONE)
        faults = self.faults("session", environ={"PYTHON": str(gone)})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: session runs PYTHON=%s, which exits 127" % gone, faults[0])
        _exe(self.bin / "python3", GONE)
        self.folders("commons")
        self.assertIn("preflight: commons runs PYTHON=python3, which exits 127",
                      " ".join(self.faults("commons", environ={"PYTHON": "python3"})))

    # R16 (review 3's B2): the caller's value runs as the recipe's `$(PY) ...` runs it, through
    # /bin/sh in the component's folder, never split on white space

    def test_a_callers_value_in_quotes_or_after_an_assignment_runs_as_the_recipe_runs_it(self):
        """Probe 18, python3 on PATH a shim whose version is gone: a quoted path with a space
        (site's PY) and a leading assignment (spec's PY) naming one that runs are no fault; the
        same forms naming one that exits 127 are one fault each, that names the value."""
        _exe(self.bin / "python3", GONE)
        spaced = _exe(self.tmp / "my tools/python3", PY3)
        plain = _exe(self.tmp / "plain/python3", 'echo "$PYTHONUTF8" >> %s/utf8.log\n%s'
                     % (self.tmp, PY3))
        self.folders("site", "spec")
        forms = (("site", '"%s"' % spaced), ("spec", "PYTHONUTF8=1 %s" % plain))
        for name, value in forms:
            self.assertEqual(self.faults(name, environ={"PY": value}), [], name)
        self.assertEqual((self.tmp / "utf8.log").read_text(), "1\n")
        _exe(spaced, GONE)
        _exe(plain, GONE)
        for name, value in forms:
            faults = self.faults(name, environ={"PY": value})
            self.assertEqual(len(faults), 1, faults)
            self.assertIn("preflight: %s runs PY=%s, which exits 127" % (name, value), faults[0])

    def test_a_callers_value_with_a_make_reference_is_not_judged(self):
        """Probe 18: only make expands `$(CURDIR)`, so respeak's PYTHON holding one is passed
        over as at a830ce3a6, and its expression decides (the builder's choice, R16)."""
        self.folders("respeak")
        (self.root / "plugins/respeak/.python-version").write_text(
            "agentik-respeak\nold-respeak\n")
        for value in ("$(CURDIR)/.venv/bin/python", "${HOME}/python3", "$$x"):
            self.assertEqual(self.faults("respeak", environ={"PYTHON": value}), [], value)
        _exe(self.bin / "python3", GONE)
        faults = self.faults("respeak", environ={"PYTHON": "$(CURDIR)/.venv/bin/python"})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: respeak resolves ", faults[0])

    def test_the_plain_forms_of_a_callers_value_keep_their_verdicts(self):
        """Review 3's command P `forms`, each for one component: a bare name on PATH (consult), a
        path relative to the component (decisions), an interpreter with a flag it takes (harness)
        run; a folder (observer), a file that is not executable (commons) and a flag the
        interpreter refuses (spec) are one fault each, that names the variable and the value."""
        _exe(self.bin / "python3.12", PY3)
        _exe(self.root / "plugins/decisions/tools/python3", PY3)
        strict = _exe(self.tmp / "strict/python3",
                      'case "$1" in -I|-c) exit 0;; esac\necho "unknown option $1" >&2\nexit 2')
        (self.tmp / "loose").mkdir()
        (self.tmp / "loose/python3").write_text("#!/bin/sh\nexit 0\n")
        self.folders("consult", "harness", "observer", "commons", "spec")
        for name, var, value in (("consult", "PY", "python3.12"),
                                 ("decisions", "PY", "tools/python3"),
                                 ("harness", "PY", "%s -I" % strict)):
            self.assertEqual(self.faults(name, environ={var: value}), [], name)
        for name, var, value in (("observer", "PY", str(self.tmp / "strict")),
                                 ("commons", "PYTHON", str(self.tmp / "loose/python3")),
                                 ("spec", "PY", "%s -X" % strict)):
            faults = self.faults(name, environ={var: value})
            self.assertEqual(len(faults), 1, (name, faults))
            self.assertIn("preflight: %s " % name, faults[0])
            self.assertIn("%s=%s" % (var, value), faults[0])
            self.assertIn("fix: unset %s" % var, faults[0])
        self.assertIn("unknown option -X", self.faults("spec", environ={"PY": "%s -X" % strict})[0])

    # R17 (review 3's note 5): the guards no test held

    def test_a_pin_is_not_named_beside_a_callers_value_that_does_not_run(self):
        """M6, the review's probe 16: decisions' pin is absent from pyenv's versions; a caller's
        PY that exits 127 is one fault, the caller's, and one that runs is none."""
        (self.pyenv / "versions/3.12.7/bin").mkdir(parents=True)
        self.folders("decisions")
        (self.root / "plugins/decisions/.python-version").write_text("agentik-decisions\n")
        gone = _exe(self.tmp / "x/gone-python3", GONE)
        good = _exe(self.tmp / "good/python3", PY3)
        faults = self.faults("decisions", environ={"PY": str(gone)})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: decisions runs PY=%s, which exits 127" % gone, faults[0])
        self.assertEqual(self.faults("decisions", environ={"PY": str(good)}), [])

    def test_commons_runs_its_python3_on_path_where_a_callers_python_is_given(self):
        """M7, the review's note 1: commons' lint runs its scripts by `#!/usr/bin/env python3`,
        so a caller's PYTHON that runs leaves a python3 on PATH that exits 127 a fault."""
        self.folders("commons")
        good = _exe(self.tmp / "good/python3", PY3)
        _exe(self.bin / "python3", GONE)
        faults = self.faults("commons", environ={"PYTHON": str(good)})
        self.assertEqual(len(faults), 1, faults)
        self.assertIn("preflight: commons runs python3 %s, which exits 127" % (self.bin / "python3"),
                      faults[0])

    def test_a_callers_value_of_white_space_alone_is_the_default(self):
        """M12, review 3's note 6: an all-white-space PY is taken as unset, as built in review
        2's fix round; the expression's python3 on PATH runs, so no fault."""
        self.folders("spec")
        for value in (" ", "\t\n", "  "):
            self.assertEqual(self.faults("spec", environ={"PY": value}), [], repr(value))

    # R20 (review 4's note 5): the two guards no test held

    def test_a_callers_value_with_a_make_reference_after_its_first_character_is_not_judged(self):
        """N2: a `$` anywhere in the value, not only first, leaves it to make; respeak's
        expression decides, so with python3 on PATH exiting 127 its fault is the expression's."""
        self.folders("respeak")
        (self.root / "plugins/respeak/.python-version").write_text(
            "agentik-respeak\nold-respeak\n")
        values = ("/opt/$(V)/bin/python3", "python3 $(FLAGS)")
        for value in values:
            self.assertEqual(self.faults("respeak", environ={"PYTHON": value}), [], value)
        _exe(self.bin / "python3", GONE)
        for value in values:
            faults = self.faults("respeak", environ={"PYTHON": value})
            self.assertEqual(len(faults), 1, (value, faults))
            self.assertIn("preflight: respeak resolves ", faults[0])
            self.assertNotIn("PYTHON=", faults[0])

    def test_a_callers_value_is_run_with_an_empty_dash_c_after_it(self):
        """N5: the value runs as `<value> -c ''`, two arguments; an interpreter that exits 0 on
        those alone is no fault, and its arguments are logged as given."""
        log = self.tmp / "args.log"
        strict = _exe(self.tmp / "strict/python3",
                      'echo "$#|$1|$2" >> %s\n[ $# -eq 2 ] && [ "$1" = -c ] && [ -z "$2" ] '
                      '&& exit 0\necho "wrong arguments" >&2\nexit 2' % log)
        self.folders("spec")
        self.assertEqual(self.faults("spec", environ={"PY": str(strict)}), [])
        self.assertEqual(log.read_text().splitlines(), ["2|-c|"])

    def test_site_and_respeak_pinned_interpreters_that_do_not_run_are_faults(self):
        """Probe 05: the pinned pyenv python3 is there, executable, and exits 127."""
        self.folders("site", "respeak")
        (self.root / "docs/.python-version").write_text("agentik-site\n")
        (self.root / "plugins/respeak/.python-version").write_text(
            "agentik-respeak\nold-respeak\n")
        site = _exe(self.pyenv / "versions/agentik-site/bin/python3", GONE)
        respeak = _exe(self.pyenv / "versions/agentik-respeak/bin/python3", GONE)
        # pyenv as the Makefile calls it: `pyenv prefix agentik-site` prints the version's folder
        _exe(self.bin / "pyenv", '[ "$1" = prefix ] && echo "%s/versions/$2"\nexit 0' % self.pyenv)
        for name, py in (("site", site), ("respeak", respeak)):
            faults = self.faults(name)
            self.assertEqual(len(faults), 1, (name, faults))
            self.assertIn("preflight: %s resolves python3 to %s" % (name, py), faults[0])
            self.assertIn("exits 127", faults[0])

    def test_respeak_takes_its_old_venv_by_path_and_site_its_pyenv_prefix(self):
        self.folders("site", "respeak")
        (self.root / "plugins/respeak/.python-version").write_text(
            "agentik-respeak\nold-respeak\n")
        (self.bin / "python3").unlink()
        _exe(self.pyenv / "versions/old-respeak/bin/python3")
        _exe(self.pyenv / "versions/agentik-site/bin/python3")
        self.assertEqual(len(self.faults("site")), 1)
        _exe(self.bin / "pyenv", '[ "$1" = prefix ] && echo "%s/versions/$2"\nexit 0' % self.pyenv)
        self.assertEqual(self.faults("site"), [])
        self.assertEqual(self.faults("respeak"), [])

    def test_twelve_components_resolve_in_under_a_second(self):
        rows = [l.split("\t")[:2] for l in (AFFECTED.parent.parent / "components.tsv")
                .read_text().splitlines() if l[:1].isalpha()]
        spent, walls = [], []
        for _ in range(3):
            began, wall = _processor_seconds(), time.monotonic()
            SCRIPT.preflight(self.root, rows, path=str(self.bin), pyenv=str(self.pyenv), environ={})
            walls.append(time.monotonic() - wall)
            spent.append(_processor_seconds() - began)
        self.assertLess(max(spent), 1.0)
        # a wait burns no processor and is in every call; the machine's load is not, so the best
        self.assertLess(min(walls), 1.0, walls)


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
