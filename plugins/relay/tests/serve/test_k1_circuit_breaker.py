"""Unit tests for K1 (row s4-prep-circuit-breaker): mechanical S1-S4 circuit breaker,
spec-bound non-downgrade, pre-spawn SHA-256 idempotency, strict one-shot JSON schema with
Python 3.15 depth guard, Round-2 single spec-proposal rule, and Adv A3 R17 drain exit.

Standard library only; Python 3.9 and 3.15.
"""

import ast
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LIB = os.path.join(ROOT, "plugin", "lib")
sys.path.insert(0, LIB)

from agentik_relay import transitions as T  # noqa: E402
from agentik_relay import triage as TR  # noqa: E402

TRIAGE_MODULE = os.path.join(LIB, "agentik_relay", "triage.py")
A, B = "a", "b"
REPO, OTHER = "/x/repo-a", "/x/repo-b"


def run(state, *events):
    for e in events:
        state = T.apply(state, e)
    return state


class ModuleHygiene(unittest.TestCase):

    def test_triage_stdlib_only_no_main_no_exec_bit(self):
        with open(TRIAGE_MODULE, encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import")
                names.add(node.module.split(".")[0])
        for banned in ("relay_serve", "_vendor", "agentik_core", "sqlite3", "socket", "urllib",
                       "http", "time", "random"):
            self.assertNotIn(banned, names)
        self.assertNotIn("__main__", src)
        mode = os.stat(TRIAGE_MODULE).st_mode
        self.assertFalse(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))


class ReproducerEnforcement(unittest.TestCase):  # R1 S1/S2

    def test_s1_s2_refuses_empty_or_missing_reproducer(self):
        for level in ("S1", "S2"):
            for bad in (None, "", "   ", [], [""]):
                with self.subTest(level=level, bad=bad):
                    with self.assertRaises(TR.TriageError) as ctx:
                        TR.validate_finding(
                            {"level": level, "summary": "bug", "reproducer": bad},
                            reproducer_runner=lambda cmd: 1,
                        )
                    self.assertEqual(ctx.exception.exit_code, 2)

    def test_s1_s2_refuses_placeholder_reproducers(self):
        placeholders = (
            "n/a", "N/A", "na", "none", "null", "TBD", "TODO", "todo: add test",
            "placeholder", "manual", "manual inspection", "code review",
            "-", "--", "...", "?", "true", "/bin/true", "false", "/bin/false",
            "false todo", "/bin/false placeholder", "/usr/bin/false x", "./false",
            "true anything", ": noop", '""', "''", '"TODO"', '"true"',
            'pytest "unterminated',
        )
        for level in ("S1", "S2"):
            for cmd in placeholders:
                with self.subTest(level=level, cmd=cmd):
                    called = []
                    with self.assertRaises(TR.TriageError) as ctx:
                        TR.validate_finding(
                            {"level": level, "summary": "bug", "reproducer": cmd},
                            reproducer_runner=lambda c: called.append(c) or 1,
                        )
                    self.assertEqual(ctx.exception.exit_code, 2)
                    self.assertEqual(called, [])

    def test_s1_s2_refuses_exit_zero_and_non_executable_codes(self):
        for level in ("S1", "S2"):
            for rc in (0, 126, 127):
                with self.subTest(level=level, rc=rc):
                    with self.assertRaises(TR.TriageError) as ctx:
                        TR.validate_finding(
                            {"level": level, "summary": "bug",
                             "reproducer": "pytest tests/test_x.py::test_bug"},
                            reproducer_runner=lambda cmd, code=rc: code,
                        )
                    self.assertEqual(ctx.exception.exit_code, 2)

    def test_s1_s2_refuses_without_runner_or_worktree(self):
        with self.assertRaises(TR.TriageError) as ctx:
            TR.validate_finding({
                "level": "S1",
                "summary": "bug",
                "reproducer": "pytest tests/test_x.py::test_bug",
            })
        self.assertEqual(ctx.exception.exit_code, 2)

    def test_s1_s2_accepts_nonzero_reproducer_runner(self):
        seen = []
        for level in ("S1", "S2"):
            res = TR.validate_finding(
                {"level": level, "summary": "crash",
                 "reproducer": "tests/test_x.py::test_crash"},
                reproducer_runner=lambda cmd: (seen.append(cmd), 1)[1],
            )
            self.assertEqual(res["level"], level)
            self.assertEqual(res["reproducer_exit_code"], 1)
        self.assertEqual(len(seen), 2)

    def test_s1_s2_real_detached_worktree_execution(self):
        with tempfile.TemporaryDirectory() as wt:
            res = TR.validate_finding(
                {"level": "S1", "summary": "real fail",
                 "reproducer": [sys.executable, "-c", "import sys; sys.exit(1)"]},
                worktree=wt,
            )
            self.assertEqual(res["reproducer_exit_code"], 1)

            with self.assertRaises(TR.TriageError) as ctx:
                TR.validate_finding(
                    {"level": "S2", "summary": "passes",
                     "reproducer": [sys.executable, "-c", "import sys; sys.exit(0)"]},
                    worktree=wt,
                )
            self.assertEqual(ctx.exception.exit_code, 2)

            with self.assertRaises(TR.TriageError) as ctx:
                TR.validate_finding(
                    {"level": "S1", "summary": "missing bin",
                     "reproducer": ["definitely-no-such-binary-k1-xyz"]},
                    worktree=wt,
                )
            self.assertEqual(ctx.exception.exit_code, 2)

            with self.assertRaises(TR.TriageError) as ctx:
                TR.validate_finding(
                    {"level": "S1", "summary": "shell injection",
                     "reproducer": "python3 -c 1; rm -rf /"},
                    worktree=wt,
                )
            self.assertEqual(ctx.exception.exit_code, 2)


class S3MilestoneCap(unittest.TestCase):  # R1 S3

    def test_s3_milestone_cap_table(self):
        self.assertEqual(TR.s3_milestone_cap(0), 0)
        for planned in range(1, 10):
            self.assertEqual(TR.s3_milestone_cap(planned), 1, planned)
        self.assertEqual(TR.s3_milestone_cap(10), 2)
        self.assertEqual(TR.s3_milestone_cap(14), 2)
        self.assertEqual(TR.s3_milestone_cap(15), 3)
        self.assertEqual(TR.s3_milestone_cap(25), 5)

    def test_s3_milestone_cap_refuses_bad_counts(self):
        for bad in (-1, True, False, 1.5, "10", None):
            with self.subTest(bad=bad), self.assertRaises(TR.TriageError) as ctx:
                TR.s3_milestone_cap(bad)
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_s3_excludes_admitted_findings_from_denominator(self):
        tasks = [
            {"key": "t1", "origin": "planned"},
            {"key": "t2", "origin": "planned"},
            {"key": "t3", "origin": "planned"},
            {"key": "t4", "origin": "planned"},
            {"key": "f1", "origin": "finding"},
            {"key": "f2", "from_finding": True},
            {"key": "f3", "kind": "finding"},
            {"key": "f4", "origin": "finding"},
            {"key": "f5", "origin": "finding"},
            {"key": "f6", "origin": "finding"},
        ]
        # 10 total tasks, but only 4 baseline planned -> cap is 1, NOT 2.
        planned = TR.baseline_planned_count(tasks)
        self.assertEqual(planned, 4)
        self.assertEqual(TR.s3_milestone_cap(planned), 1)
        for bad_tasks in (None, "t1", b"t1", {"key": "t1"}, 42):
            with self.subTest(bad_tasks=bad_tasks), self.assertRaises(TR.TriageError) as ctx:
                TR.baseline_planned_count(bad_tasks)
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_validate_finding_enforces_s3_cap(self):
        ok = TR.validate_finding(
            {"level": "S3", "summary": "harden timeout"},
            baseline_planned=4,
            admitted_s3=0,
        )
        self.assertEqual(ok["level"], "S3")
        with self.assertRaises(TR.TriageError) as ctx:
            TR.validate_finding(
                {"level": "S3", "summary": "second hardening"},
                baseline_planned=4,
                admitted_s3=1,
            )
        self.assertEqual(ctx.exception.exit_code, 2)
        with self.assertRaises(TR.TriageError) as ctx:
            TR.validate_finding(
                {"level": "S3", "summary": "zero baseline"},
                baseline_planned=0,
                admitted_s3=0,
            )
        self.assertEqual(ctx.exception.exit_code, 2)


class S4PathAndExpiry(unittest.TestCase):  # R1 S4

    def test_s4_expiry_constant_is_30_days(self):
        self.assertEqual(TR.S4_EXPIRY_SECONDS, 2592000)

    def test_normalize_repo_path_and_rejects_escapes(self):
        self.assertEqual(TR.normalize_repo_path("./a//b/./c.py"), "a/b/c.py")
        self.assertEqual(TR.normalize_repo_path("a/sub/../b/c.py"), "a/b/c.py")
        self.assertEqual(TR.normalize_repo_path("a\\b\\c.py"), "a/b/c.py")
        for bad in ("", "   ", ".", "..", "../escape.py", "a/../../escape.py",
                    "/etc/passwd", "a\x00b.py", "a\nb.py", None):
            with self.subTest(bad=bad), self.assertRaises(TR.TriageError) as ctx:
                TR.normalize_repo_path(bad)
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_s4_30_day_expiry_and_identical_normalized_path(self):
        created = 1_700_000_000
        res = TR.validate_finding(
            {"level": "S4", "summary": "rename local var", "path": "./pkg//sub/../mod.py",
             "created_at": created},
        )
        self.assertEqual(res["path"], "pkg/mod.py")
        self.assertEqual(res["expires_at"], created + 2592000)

        # Identical normalized path, 1 second before expiry -> applies.
        self.assertTrue(TR.s4_applies_to_task(
            res, ["pkg/./mod.py"], now=created + 2592000 - 1))
        # At exact 30-day boundary -> expired.
        self.assertFalse(TR.s4_applies_to_task(
            res, ["pkg/mod.py"], now=created + 2592000))
        # Different file path before expiry -> does not apply.
        self.assertFalse(TR.s4_applies_to_task(
            res, ["pkg/other.py"], now=created + 100))

    def test_s4_refuses_missing_path_or_inflated_expiry(self):
        with self.assertRaises(TR.TriageError) as ctx:
            TR.validate_finding({"level": "S4", "summary": "nit without path"})
        self.assertEqual(ctx.exception.exit_code, 2)
        for bad_exp in (999, 1000, 1000 + 2592001):
            with self.subTest(bad_exp=bad_exp), self.assertRaises(TR.TriageError) as ctx:
                TR.validate_finding({
                    "level": "S4", "summary": "bad window", "path": "a.py",
                    "created_at": 1000, "expires_at": bad_exp,
                })
            self.assertEqual(ctx.exception.exit_code, 2)
        # state_db.findings uses source_path; bare str/None modified_paths refused.
        s4_db = TR.validate_finding({
            "level": "S4", "finding": "nit", "source_path": "./pkg//a.py", "created_at": 100,
        })
        self.assertEqual(s4_db["path"], "pkg/a.py")
        self.assertTrue(TR.s4_applies_to_task(
            {"level": "S4", "finding": "nit", "source_path": "pkg/a.py", "created_at": 100},
            ["./pkg/a.py"],
            now=200,
        ))
        for bad_mods in ("pkg/a.py", b"pkg/a.py", None, {"pkg/a.py": 1}, 123):
            with self.subTest(bad_mods=bad_mods), self.assertRaises(TR.TriageError) as ctx:
                TR.s4_applies_to_task(s4_db, bad_mods, now=200)
            self.assertEqual(ctx.exception.exit_code, 2)


class S4ExpiryWindow(unittest.TestCase):  # row s4-prep-triage-gherkin-fixes R1 (H-B1)

    def assert_refused(self, call, *args, **kwargs):
        with self.assertRaises(TR.TriageError) as ctx:
            call(*args, **kwargs)
        self.assertEqual(ctx.exception.exit_code, 2)

    def test_the_reports_three_probes_are_refused(self):
        self.assert_refused(
            TR.validate_finding, {"level": "S4", "path": "a.py", "expires_at": 10**12})
        self.assert_refused(TR.validate_finding, {"level": "S4", "path": "a.py"})
        self.assert_refused(
            TR.s4_applies_to_task,
            {"level": "S4", "path": "a.py", "created_at": 0, "expires_at": 10**12},
            ["a.py"], now=10**11)

    def test_s4_applies_with_an_expiry_and_no_date_is_refused(self):
        self.assert_refused(
            TR.s4_applies_to_task,
            {"level": "S4", "path": "a.py", "expires_at": 2000}, ["a.py"], now=1000)

    def test_the_window_bounds(self):
        created = 1_700_000_000
        for bad in (created, created + TR.S4_EXPIRY_SECONDS + 1):
            finding = {"level": "S4", "path": "a.py", "created_at": created, "expires_at": bad}
            with self.subTest(expires_at=bad):
                self.assert_refused(TR.validate_finding, finding)
                self.assert_refused(TR.s4_applies_to_task, finding, ["a.py"], now=created + 1)
        edge = {"level": "S4", "path": "a.py", "created_at": created,
                "expires_at": created + TR.S4_EXPIRY_SECONDS}
        res = TR.validate_finding(edge)
        self.assertEqual((res["created_at"], res["expires_at"]),
                         (created, created + TR.S4_EXPIRY_SECONDS))
        self.assertTrue(TR.s4_applies_to_task(edge, ["a.py"], now=created + 1))
        self.assertFalse(TR.s4_applies_to_task(
            edge, ["a.py"], now=created + TR.S4_EXPIRY_SECONDS))

    def test_an_expiry_of_another_type_is_refused(self):
        created = 1_600_000_000
        for bad in (True, 1.5e9, "1700000000"):
            finding = {"level": "S4", "path": "a.py", "created_at": created, "expires_at": bad}
            with self.subTest(expires_at=bad):
                self.assert_refused(TR.validate_finding, finding)
                self.assert_refused(TR.s4_applies_to_task, finding, ["a.py"], now=created + 1)
                self.assert_refused(
                    TR.validate_finding, {"level": "S4", "path": "a.py", "expires_at": bad},
                    now=created)

    def test_now_stands_in_for_created_at(self):
        now = 1_700_000_000
        res = TR.validate_finding({"level": "S4", "path": "a.py"}, now=now)
        self.assertEqual((res["created_at"], res["expires_at"]),
                         (now, now + TR.S4_EXPIRY_SECONDS))
        res = TR.validate_finding(
            {"level": "S4", "path": "a.py", "expires_at": now + 60}, now=now)
        self.assertEqual((res["created_at"], res["expires_at"]), (now, now + 60))
        self.assertTrue(TR.s4_applies_to_task(res, ["a.py"], now=now + 59))
        self.assertFalse(TR.s4_applies_to_task(res, ["a.py"], now=now + 60))
        self.assert_refused(
            TR.validate_finding,
            {"level": "S4", "path": "a.py", "expires_at": now + TR.S4_EXPIRY_SECONDS + 1},
            now=now)


class SpecBoundNonDowngrade(unittest.TestCase):  # R2

    def test_is_spec_bound_triggers(self):
        positives = [
            {"failed_check": True, "summary": "gate red"},
            {"failed_holdout": True, "summary": "holdout red"},
            {"source": "holdout", "summary": "scenario failed"},
            {"failed_scenarios": ["login-timeout"], "summary": "red"},
            {"criterion": "R2.1", "summary": "unmet"},
            {"criterion_ref": "c-12", "summary": "unmet"},
            {"summary": "Breaks agentik-zero-token-serve:R2.2 boundary"},
            {"description": "Fails @spec-14.3 invariant"},
            {"notes": "Does not satisfy (R1.2) idempotency"},
            {"summary": "Violates R2.10"},
            {"finding": "Violates agentik-zero-token-serve:R2.2"},
            {"finding": "regression", "origin": "@spec-4.1"},
            {"summary": "red", "test_selector": "features/@spec-4.1"},
            {"summary": "red", "reproducer_cmd": "pytest -k R1.2"},
        ]
        for f in positives:
            with self.subTest(f=f):
                self.assertTrue(TR.is_spec_bound(f))

    def test_is_spec_bound_negative_non_matches(self):
        negatives = [
            {"summary": "Style nit on variable naming"},
            {"summary": "ERROR1.2 logged in debug mode"},
            {"summary": "PR2.1 comment cleanup"},
            {"summary": "Supports Python 3.9 and 3.15"},
            {"summary": "Contact foo@spec-1.2 for help"},
            {"summary": "See R2.1a draft note"},
            {"summary": "Fullwidth digits R\uff11.\uff12 are not ASCII spec ids"},
            {"summary": "Plain refactor", "criterion": "", "spec_bound": False},
        ]
        for f in negatives:
            with self.subTest(f=f):
                self.assertFalse(TR.is_spec_bound(f))

    def test_spec_bound_refuses_s3_and_s4_even_without_criterion_field(self):
        spec_findings = [
            {"summary": "Fails agentik-zero-token-serve:R2.2"},
            {"finding": "Fails agentik-zero-token-serve:R2.2"},
            {"finding": "Regression", "origin": "@spec-4.1"},
            {"summary": "Violates @spec-4.1"},
            {"summary": "Unmet R1.2 check"},
            {"summary": "Holdout failure", "failed_holdout": True},
            {"summary": "Check failure", "failed_check": True, "spec_bound": False},
        ]
        for base in spec_findings:
            for level in ("S3", "S4"):
                f = dict(base, level=level)
                if level == "S4":
                    f["path"] = "plugins/relay/triage.py"
                with self.subTest(base=base, level=level):
                    self.assertNotIn("criterion", f)
                    with self.assertRaises(TR.TriageError) as ctx:
                        TR.validate_finding(f)
                    self.assertEqual(ctx.exception.exit_code, 2)
                    with self.assertRaises(TR.TriageError) as ctx2:
                        TR.check_downgrade(base, level)
                    self.assertEqual(ctx2.exception.exit_code, 2)

    def test_spec_bound_allowed_as_s1_s2_with_failing_reproducer(self):
        res = TR.validate_finding(
            {"level": "S1", "summary": "Breaks @spec-2.1",
             "reproducer": "pytest tests/test_spec.py::test_2_1"},
            reproducer_runner=lambda cmd: 1,
        )
        self.assertTrue(res["spec_bound"])
        self.assertEqual(res["level"], "S1")


class DigestSchemaAndRound2(unittest.TestCase):  # R2

    def test_triage_digest_deterministic_and_collision_free(self):
        d1 = TR.triage_digest("agentik", "k1", "spec_raise", 2, "abc123")
        d2 = TR.triage_digest("agentik", "k1", "spec_raise", 2, "abc123")
        self.assertEqual(d1, d2)
        self.assertEqual(len(d1), 64)
        self.assertTrue(all(c in "0123456789abcdef" for c in d1))
        # Every field affects the digest.
        self.assertNotEqual(d1, TR.triage_digest("other", "k1", "spec_raise", 2, "abc123"))
        self.assertNotEqual(d1, TR.triage_digest("agentik", "k2", "spec_raise", 2, "abc123"))
        self.assertNotEqual(d1, TR.triage_digest("agentik", "k1", "review_triage", 2, "abc123"))
        self.assertNotEqual(d1, TR.triage_digest("agentik", "k1", "spec_raise", 1, "abc123"))
        self.assertNotEqual(d1, TR.triage_digest("agentik", "k1", "spec_raise", 2, "def456"))
        # Delimiter injection does not collide.
        self.assertNotEqual(
            TR.triage_digest("a:b", "c", "spec_raise", 2, "sha"),
            TR.triage_digest("a", "b:c", "spec_raise", 2, "sha"),
        )
        for bad_args in (
            ("", "k1", "spec_raise", 2, "sha"),
            ("repo", "k1", "spec_raise", -1, "sha"),
            ("repo", "k1", "spec_raise", True, "sha"),
            ("repo", "k1\x00x", "spec_raise", 2, "sha"),
        ):
            with self.subTest(bad_args=bad_args), self.assertRaises(TR.TriageError) as ctx:
                TR.triage_digest(*bad_args)
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_one_shot_timeout_constant_is_60s(self):
        self.assertEqual(TR.ONE_SHOT_TIMEOUT_SEC, 60)

    def test_parse_triage_response_strict_schema_and_omitted_criterion_downgrade(self):
        raw_ok = '{"level": "S3", "summary": "tighten helper logging"}'
        parsed = TR.parse_triage_response(raw_ok)
        self.assertEqual(parsed["level"], "S3")
        self.assertFalse(parsed["spec_bound"])

        # Omitted criterion in JSON, but summary matches R2.2 -> S3/S4 refused!
        raw_downgrade = '{"level": "S4", "summary": "defer R2.2 check", "path": "a.py"}'
        with self.assertRaises(TR.TriageError) as ctx:
            TR.parse_triage_response(raw_downgrade)
        self.assertEqual(ctx.exception.exit_code, 2)

        # Omitted criterion AND clean summary in JSON, but context_finding is spec-bound -> refused!
        raw_hidden = '{"level": "S3", "summary": "minor cleanup"}'
        with self.assertRaises(TR.TriageError) as ctx:
            TR.parse_triage_response(
                raw_hidden,
                context_finding={"summary": "holdout red", "failed_holdout": True},
            )
        self.assertEqual(ctx.exception.exit_code, 2)

        # Unknown key, duplicate key, NaN, non-object, wrong type, surrogates, NUL, bad path -> refused!
        bad_payloads = [
            '{"level": "S3", "summary": "ok", "extra": 1}',
            '{"level": "S1", "level": "S3", "summary": "smuggled"}',
            '{"level": "S3", "summary": ""}',
            '["S3"]',
            '{"level": "S3", "summary": "ok", "failed_check": "yes"}',
            '{"level": "S3", "summary": "ok", "path": NaN}',
            '{"level": "S3", "summary": "ok"} trailing',
            '{"level": "S3", "summary": "' + ("x" * 70000) + '"}',
            '{"level": "S1", "summary": "bug", "reproducer": ["python3", "-c", "\\ud800"]}',
            '{"level": "S3", "summary": "ok", "reason": "bad\\u0000nul"}',
            '{"level": "S3", "summary": "ok", "reason": "ansi\\u001b[31m"}',
            '{"level": "S3", "summary": "ok", "criterion": "R1.2\\ninjected"}',
            '{"level": "S4", "summary": "ok", "path": "../escape.py"}',
        ]
        for raw in bad_payloads:
            with self.subTest(raw=raw[:60]), self.assertRaises(TR.TriageError) as ctx:
                TR.parse_triage_response(raw)
            self.assertEqual(ctx.exception.exit_code, 2)

        # Exact 65536-byte UTF-8 boundary passes; 65537 bytes and multi-byte >65536 UTF-8 refused.
        prefix, suffix = '{"level":"S3","summary":"', '"}'
        rem = TR.MAX_TRIAGE_JSON_BYTES - len(prefix) - len(suffix)
        exact = prefix + ("a" * rem) + suffix
        self.assertEqual(len(exact.encode("utf-8")), TR.MAX_TRIAGE_JSON_BYTES)
        self.assertEqual(TR.parse_triage_response(exact)["level"], "S3")
        for over in (
            prefix + ("a" * (rem + 1)) + suffix,
            prefix + ("\u00e9" * ((rem // 2) + 1)) + suffix,
        ):
            with self.assertRaises(TR.TriageError) as ctx:
                TR.parse_triage_response(over)
            self.assertEqual(ctx.exception.exit_code, 2)

        # Direct Python dict with surrogate in reproducer argv raises TriageError, not UnicodeError.
        with tempfile.TemporaryDirectory() as wt:
            with self.assertRaises(TR.TriageError) as ctx:
                TR.validate_finding(
                    {"level": "S1", "summary": "bug",
                     "reproducer": [sys.executable, "-c", "\ud800"]},
                    worktree=wt,
                )
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_deep_json_depth_guard_for_python_315(self):
        deep_arr = "[" * 300 + "]" * 300
        deep_obj = '{"a":' * 100 + "1" + "}" * 100
        deep_valid_keys = (
            '{"level": "S1", "summary": "x", "reproducer": '
            + ("[" * 100) + '"a"' + ("]" * 100) + "}"
        )
        unbalanced = "]" * 100 + "[" * 100
        for raw in (deep_arr, deep_obj, deep_valid_keys, unbalanced):
            with self.assertRaises(TR.TriageError) as ctx:
                TR._check_json_depth(raw)
            self.assertEqual(ctx.exception.exit_code, 2)
            with self.assertRaises(TR.TriageError) as ctx2:
                TR.parse_triage_response(raw)
            self.assertEqual(ctx2.exception.exit_code, 2)
        with self.assertRaises(TR.TriageError) as ctx3:
            TR.parse_triage_response(deep_valid_keys)
        self.assertIn("nesting exceeds", str(ctx3.exception))

        # Exact MAX_JSON_DEPTH (64) passes _check_json_depth; 65 is refused.
        TR._check_json_depth("[" * TR.MAX_JSON_DEPTH + "]" * TR.MAX_JSON_DEPTH)
        with self.assertRaises(TR.TriageError) as ctx4:
            TR._check_json_depth("[" * (TR.MAX_JSON_DEPTH + 1) + "]" * (TR.MAX_JSON_DEPTH + 1))
        self.assertEqual(ctx4.exception.exit_code, 2)

        # Brackets inside JSON strings are NOT counted toward depth.
        quoted = '{"level": "S3", "summary": "' + ("[" * 200) + '\\"' + ("]" * 200) + '"}'
        parsed = TR.parse_triage_response(quoted)
        self.assertEqual(parsed["level"], "S3")

    def test_round2_single_spec_proposal_rule_and_crash_reconcile(self):
        finding = {"summary": "Unmet agentik-zero-token-serve:R2.2"}
        digest = TR.triage_digest("agentik", "k1", "spec_raise", 2, "sha1")

        # 1. Proposal written -> proposal-raised (spawns once).
        calls = []
        dec = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            proposal_runner=lambda d, f: (calls.append(d), {
                "proposal_written": True,
                "proposal_id": "prop-1",
                "summary": "Ambiguous boundary between R2.1 and R2.2",
            })[1],
        )
        self.assertEqual(dec.state, "proposal-raised")
        self.assertEqual(dec.digest, digest)
        self.assertTrue(dec.spawned)
        self.assertTrue(dec.proposal_written)
        self.assertEqual(dec.proposal_id, "prop-1")
        self.assertEqual(calls, [digest])

        # 2. No proposal written -> immediate specification-unmet halt.
        dec_unmet = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            proposal_runner=lambda d, f: {
                "proposal_written": False,
                "proposal_id": None,
                "summary": "Spec is clear; implementation simply fails",
            },
        )
        self.assertEqual(dec_unmet.state, "specification-unmet")
        self.assertTrue(dec_unmet.spawned)
        self.assertFalse(dec_unmet.proposal_written)

        # 3. Hallucinated proposal_written=True with empty proposal_id -> specification-unmet.
        dec_fake = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            proposal_runner=lambda d, f: {
                "proposal_written": True,
                "proposal_id": "",
                "summary": "claimed written without log entry",
            },
        )
        self.assertEqual(dec_fake.state, "specification-unmet")
        self.assertFalse(dec_fake.proposal_written)

        # 4. At most 1 call: second call blocked when proposal_calls_made >= 1 or digest seen.
        second_calls = []
        dec_cap = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            proposal_calls_made=1,
            proposal_runner=lambda d, f: second_calls.append(d),
        )
        self.assertEqual(dec_cap.state, "specification-unmet")
        self.assertFalse(dec_cap.spawned)
        self.assertEqual(second_calls, [])

        # 5. Crash recovery: digest already in proposals log reconciles with 0 new spawns.
        crash_calls = []
        dec_rec = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            existing_digests={digest},
            logged_proposals={digest: "prop-1"},
            proposal_runner=lambda d, f: crash_calls.append(d),
        )
        self.assertEqual(dec_rec.state, "proposal-raised")
        self.assertFalse(dec_rec.spawned)
        self.assertTrue(dec_rec.reconciled)
        self.assertEqual(dec_rec.proposal_id, "prop-1")
        self.assertEqual(crash_calls, [])

        # 6. Crash recovery when digest is in existing_digests but no proposal was logged:
        #    0 new spawns, reconciles immediately to specification-unmet.
        unwritten_calls = []
        dec_unwritten = TR.resolve_round2_spec_unmet(
            finding, repo="agentik", item_key="k1", branch_sha="sha1",
            proposal_calls_made=0,
            existing_digests={digest},
            logged_proposals={},
            proposal_runner=lambda d, f: unwritten_calls.append(d),
        )
        self.assertEqual(dec_unwritten.state, "specification-unmet")
        self.assertFalse(dec_unwritten.spawned)
        self.assertTrue(dec_unwritten.reconciled)
        self.assertEqual(unwritten_calls, [])

        # 7. Malformed proposal_id with NUL, newline, or lone surrogate is refused.
        for bad_pid in ("P1\\u0000x", "P1\\ninjected", "P1\\ud800"):
            raw_prop = (
                '{"proposal_written": true, "proposal_id": "' + bad_pid
                + '", "summary": "ok"}'
            )
            with self.subTest(bad_pid=bad_pid), self.assertRaises(TR.TriageError) as ctx:
                TR.resolve_round2_spec_unmet(
                    finding, repo="agentik", item_key="k1", branch_sha="sha1",
                    proposal_runner=lambda d, f, r=raw_prop: r,
                )
            self.assertEqual(ctx.exception.exit_code, 2)


class AdvA3DrainExit(unittest.TestCase):  # R3

    def _checked_state(self):
        return run(
            T.State(),
            T.Admit(A, REPO, packet=True),
            T.Baseline(A, "green"),
            T.Spawn(A),
            T.Commit(A),
            T.BuildExit(A, "exit"),
            T.StartCheck(A),
            T.CheckDone(A, "pass", 10),
        )

    def test_r3_owner_stop_during_pause_halts_checked_and_stops_immediately(self):
        s = run(self._checked_state(), T.StartReview(A), T.RateLimit("window", reset=60),
                T.OwnerStop())
        self.assertEqual((s.mode, s.reason, s.clock, s.wake_at, s.item(A).status),
                         ("draining", "owner-stop", 0, 180, "checked"))
        # StartReview is still refused before wake_at.
        with self.assertRaises(T.Refused):
            T.apply(s, T.StartReview(A))
        # Adv A3: step immediately halts checked item and stops before wake_at!
        self.assertEqual(T.step(s), T.Halt())
        s = T.apply(s, T.Halt())
        self.assertEqual((s.item(A).status, s.item(A).reason), ("held", "owner-stop"))
        self.assertEqual(T.invariants(s), [])
        self.assertEqual(T.step(s), T.Stop())
        s = T.apply(s, T.Stop())
        self.assertEqual((s.mode, s.clock), ("stopped", 0))
        self.assertEqual(T.invariants(s), [])

    def test_r3_zero_llm_steps_continue_before_wake_and_stop_once_gate_finishes(self):
        # Item A is checking (active gate job), Item B is approved (ready to land),
        # then window rate-limit pauses and owner stops at clock=0 < wake_at=180.
        s = run(
            T.State(max_building=2),
            T.Admit(A, REPO, packet=True),
            T.Admit(B, OTHER, packet=True),
            T.Baseline(A, "green"),
            T.Baseline(B, "green"),
            T.Spawn(A),
            T.Spawn(B),
            T.Commit(A),
            T.Commit(B),
            T.BuildExit(A, "exit"),
            T.BuildExit(B, "exit"),
            T.StartCheck(B),
            T.CheckDone(B, "pass", 10),
            T.StartReview(B),
            T.ReviewDone(B),
            T.RateLimit("window", reset=60),
            T.OwnerStop(),
        )
        self.assertEqual((s.mode, s.reason, s.clock, s.wake_at), ("draining", "owner-stop", 0, 180))
        self.assertEqual((s.item(A).status, s.item(B).status), ("built", "approved"))

        # Stop refused while zero-LLM gate/merge work remains.
        with self.assertRaises(T.Refused):
            T.apply(s, T.Stop())

        # Leases work regardless of wake_at.
        s = T.apply(s, T.LeaseTaken(OTHER, "s-1", 50))
        s = T.apply(s, T.LeaseReleased(OTHER, "s-1"))

        # Merge + MergeDone run regardless of wake_at.
        self.assertEqual(T.step(s), T.Merge(B))
        s = run(s, T.Merge(B), T.MergeDone(B))
        self.assertEqual(s.item(B).status, "landed")
        self.assertEqual(T.invariants(s), [])

        # StartCheck + CheckDone run regardless of wake_at.
        self.assertEqual(T.step(s), T.StartCheck(A))
        s = run(s, T.StartCheck(A), T.CheckDone(A, "pass", 10))
        self.assertEqual(s.item(A).status, "checked")
        self.assertEqual(T.invariants(s), [])

        # Now zero LLM/gate work remains while clock < wake_at -> Halt then Stop immediately.
        self.assertEqual(T.step(s), T.Halt())
        s = T.apply(s, T.Halt())
        self.assertEqual((s.item(A).status, s.item(A).reason), ("held", "owner-stop"))
        self.assertEqual(T.step(s), T.Stop())
        s = T.apply(s, T.Stop())
        self.assertEqual((s.mode, s.clock), ("stopped", 0))
        self.assertEqual(T.invariants(s), [])

    def test_r3_hold_and_merge_failed_run_before_wake(self):
        # Hold runs regardless of wake_at.
        s = run(self._checked_state(), T.StartReview(A), T.ReviewDone(A),
                T.Commit(A), T.RateLimit("window", reset=60), T.OwnerStop())
        self.assertEqual(T.step(s), T.Hold(A, "moved"))
        s = run(s, T.Hold(A, "moved"), T.Stop())
        self.assertEqual((s.item(A).status, s.item(A).reason, s.mode), ("held", "moved", "stopped"))
        self.assertEqual(T.invariants(s), [])

        # MergeFailed runs regardless of wake_at.
        s2 = run(self._checked_state(), T.StartReview(A), T.ReviewDone(A),
                 T.Merge(A), T.RateLimit("window", reset=60), T.OwnerStop())
        s2 = run(s2, T.MergeFailed(A, "merge-failed"), T.Stop())
        self.assertEqual((s2.item(A).status, s2.item(A).reason, s2.mode),
                         ("held", "merge-failed", "stopped"))
        self.assertEqual(T.invariants(s2), [])


if __name__ == "__main__":
    unittest.main()
