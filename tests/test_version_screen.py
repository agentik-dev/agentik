"""Row 236 item 3 (n914): check-affected --run runs each selected component's
`plugin-version-check` before the first component's tests, and names every red at once; a
component whose Makefile has no such target is passed over. Under /usr/bin/python3."""

from test_affected import NAMES, PREFIX, SCRIPT, Graph
from test_import import AFFECTED, commit

GREEN = "plugin-version-check:\n\t@echo %s-version\n"
RED = "plugin-version-check:\n\t@echo %s-version; exit %d\n"


class VersionScreenTest(Graph):
    """a green, b red 1, c red 3, d with no target; a root path selects all four."""

    def makefiles(self, codes):
        files = {}
        for n in NAMES:
            body = "check:\n\t@echo %s-check\n" % n
            if n in codes:
                body += GREEN % n if codes[n] == 0 else RED % (n, codes[n])
            files[PREFIX[n] + "/Makefile"] = body
        commit(self.mono, files, "version targets")
        commit(self.mono, {"scripts/x": "x\n"}, "root")

    def test_every_red_is_named_and_no_component_tests_run(self):
        self.makefiles({"a": 0, "b": 1, "c": 3})
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)   # make's own exit
        self.assertNotIn("-check", out.stdout)
        for n in ("a", "b", "c"):
            self.assertIn(n + "-version", out.stdout)
        self.assertNotIn("d-version", out.stdout)
        said = [ln for ln in out.stderr.splitlines() if ln.startswith("check-affected: ")]
        self.assertIn("check-affected: b's plugin-version-check exited 2", said)
        self.assertIn("check-affected: c's plugin-version-check exited 2", said)
        self.assertIn("check-affected: 2 of 3 plugin-version-checks red: b, c; "
                      "no component's check ran", said)
        self.assertFalse([ln for ln in said if ln.startswith("check-affected: run ")])

    def test_all_green_and_the_checks_run_after_them(self):
        self.makefiles({"a": 0, "b": 0, "c": 0})
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        lines = self.lines(out)
        last_version = max(i for i, ln in enumerate(lines) if ln.endswith("-version"))
        first_check = min(i for i, ln in enumerate(lines) if ln.endswith("-check"))
        self.assertLess(last_version, first_check, lines)
        self.assertEqual(len([ln for ln in lines if ln.endswith("-check")]), 4)

    def test_no_target_runs_no_version_check(self):
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("-version", out.stdout)
        self.assertNotIn("plugin-version-check", out.stderr)

    def test_only_a_rule_is_a_target(self):
        for text, want in (("plugin-version-check:\n\t@true\n", True),
                           ("plugin-version-check: ## doc\n\t@true\n", True),
                           ("x: plugin-version-check\n", False),
                           ("# plugin-version-check: a comment\n", False),
                           ("plugin-version-check := 1\n", False),
                           ("plugin-version-check-all:\n\t@true\n", False)):
            (self.tmp / "Makefile").write_text(text)
            self.assertEqual(SCRIPT.has_target(self.tmp, "plugin-version-check"), want, text)
        self.assertFalse(SCRIPT.has_target(self.tmp / "nowhere", "plugin-version-check"))


class SecondsTest(Graph):
    """Row 236 item 4: after each component's check, one line with its seconds and its exit,
    the red one that ends the run included; none for a component not reached."""

    def test_each_component_ran_has_its_seconds_and_exit(self):
        commit(self.mono, {PREFIX["b"] + "/Makefile": "check:\n\t@echo b-check; exit 4\n",
                           "scripts/x": "x\n"}, "b red")
        out = self.run_script(AFFECTED, "--run")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        ran = [ln for ln in out.stderr.splitlines() if ln.startswith("check-affected: ran ")]
        self.assertEqual(len(ran), 2, out.stderr)
        for line, (i, name, code) in zip(ran, ((1, "a", 0), (2, "b", 2))):
            head, _, tail = line.partition(" in ")
            self.assertEqual(head, "check-affected: ran %d/4 %s" % (i, name))
            secs, _, rest = tail.partition(" s, exit ")
            self.assertGreaterEqual(float(secs), 0.0)
            self.assertEqual(rest, str(code))
