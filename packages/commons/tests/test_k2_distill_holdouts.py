"""Tests for K2 (s4-prep-distill-holdouts): atomic milestone distillation and blind holdouts.

Covers R1 (agentik_core.distill) and R2/R4 (agentik_core.holdouts) on temp folders only.
Python 3.9 floor; standard library only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import distill, holdouts, state_db  # noqa: E402
from tests._timing import scaled  # noqa: E402

NOW = 1765620000.0
QUAL_REQ_FIND_RE = re.compile(r"(?<![a-z0-9-])([a-z][a-z0-9-]{0,63}):(R\d+\.\d+)\b")
BARE_REQ_FIND_RE = re.compile(r"(?<![A-Za-z0-9_:-])(R\d+\.\d+)\b")
NON_SPEC_MARKER_RE = re.compile(r"\[non-spec\]", re.IGNORECASE)
TOP_LIST_ITEM_RE = re.compile(r"^( {0,1})(?:[-*+]|\d+[.)])\s+(.+?)\s*$")
GHERKIN_RUN = str(ROOT / "scripts" / "gherkin-run")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _gone_within(alive, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while alive():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def _init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    email = "builder" + "@" + "example.invalid"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    (path / "README.txt").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.txt"], check=True, env=env)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=" + email,
            "commit",
            "-q",
            "-m",
            "init fixture",
        ],
        check=True,
        env=env,
    )


def _git_common_dir(path: Path) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    out = subprocess.check_output(
        ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        env=env,
    )
    return out.decode("utf-8").strip()


def _parse_outside_and_bullets(text: str):
    """Mirror the outside-bullet and M1..Mn bullet partitioning of Studio's parser."""
    outside = []
    bullets = []
    for idx, line in enumerate(text.splitlines(), 1):
        m = TOP_LIST_ITEM_RE.match(line)
        if m:
            bullets.append((idx, m.group(2).strip()))
        else:
            s = line.strip()
            if s:
                outside.append((idx, s))
    return outside, bullets


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.db_path = self.tmp / "state.db"
        self.product_repo = self.tmp / "product-repo"
        self.product_repo.mkdir()
        self.conn = state_db.open(str(self.db_path), create=True)
        # the product's repository holds the records the tests write
        self.records = state_db.repo_identity(str(self.product_repo))
        with state_db._immediate(self.conn):
            state_db._bind_name(self.conn, "demo-records", self.records, False, NOW)

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:
            pass
        self._tmp.cleanup()

    def _seed_store(self):
        with state_db._immediate(self.conn):
            self.conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, owed, imported_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("demo-records", "row-a", "Ship atomic writer", "S4", "open", "[]", state_db.iso(NOW)),
            )
            self.conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, owed, imported_at, closed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("demo-records", "row-b", "Closed item", "S2", "closed", "[]", state_db.iso(NOW), state_db.iso(NOW)),
            )
        state_db.park_finding(
            self.conn,
            records_repo="demo-records", identity=self.records,
            ext_id="F1",
            level="S3",
            finding="Keep snapshot deterministic",
            now=NOW,
            area="core",
        )
        state_db.park_finding(
            self.conn,
            records_repo="demo-records", identity=self.records,
            ext_id="F2",
            level="S4",
            finding="Short-lived note",
            now=NOW,
            area="core",
        )


class TestDistillMilestone(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.db_path = self.tmp / "state.db"
        self.product_repo = self.tmp / "product-repo"
        self.product_repo.mkdir()
        self.conn = state_db.open(str(self.db_path), create=True)
        # the product's repository holds the records the tests write
        self.records = state_db.repo_identity(str(self.product_repo))
        with state_db._immediate(self.conn):
            state_db._bind_name(self.conn, "demo-records", self.records, False, NOW)

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:
            pass
        self._tmp.cleanup()

    def _seed_store(self):
        with state_db._immediate(self.conn):
            self.conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, owed, imported_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("demo-records", "row-a", "Ship atomic writer with R9.9 note", "S4", "open", "[]", state_db.iso(NOW)),
            )
            self.conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, owed, imported_at, closed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ("demo-records", "row-b", "Closed item", "S2", "closed", "[]", state_db.iso(NOW), state_db.iso(NOW)),
            )
        state_db.park_finding(
            self.conn,
            records_repo="demo-records", identity=self.records,
            ext_id="F1",
            level="S3",
            finding="Keep snapshot deterministic",
            now=NOW,
            area="core",
        )
        state_db.park_finding(
            self.conn,
            records_repo="demo-records", identity=self.records,
            ext_id="F2",
            level="S4",
            finding="Short-lived note",
            now=NOW,
            area="core",
        )

    def test_r1_atomic_deterministic_three_files(self):
        self._seed_store()
        items = [
            {"text": "Added atomic milestone distillation", "reqs": ["core:R1.1", "auth:R2.3"]},
            {"text": "Cleaned internal test fixtures", "non_spec": True},
            "billing:R3.4 Enforced strict currency rounding",
            "Updated local dev helper script",
        ]
        res1 = distill.distill_milestone(self.conn, self.product_repo, 4, items=items)
        state_p = Path(res1["state_path"])
        delta_p = Path(res1["delta_path"])
        snap_p = Path(res1["snapshot_path"])

        self.assertEqual(state_p, self.product_repo / "STATE.md")
        self.assertEqual(delta_p, self.product_repo / "DELTA-m4.md")
        self.assertEqual(snap_p, self.product_repo / "state" / "snapshot-open.json")
        self.assertTrue(state_p.is_file())
        self.assertTrue(delta_p.is_file())
        self.assertTrue(snap_p.is_file())

        snap = json.loads(snap_p.read_text(encoding="utf-8"))
        self.assertEqual(snap["schema"], state_db.SNAPSHOT_SCHEMA)
        self.assertEqual([w["key"] for w in snap["work_items"]], ["row-a"])
        self.assertEqual([f["ext_id"] for f in snap["findings"]], ["F1"])

        first_bytes = (state_p.read_bytes(), delta_p.read_bytes(), snap_p.read_bytes())
        res2 = distill.distill_milestone(self.conn, self.product_repo, "m4", items=items)
        self.assertEqual(res2["milestone"], "4")
        second_bytes = (state_p.read_bytes(), delta_p.read_bytes(), snap_p.read_bytes())
        self.assertEqual(first_bytes, second_bytes)

    def test_r1_delta_and_state_grammar_clean(self):
        self._seed_store()
        items = [
            {"text": "Verified state transitions", "reqs": ["core:R1.1"]},
            {"text": "Reformatted docs/specs/ notes", "non_spec": True},
            {"text": "Cross-funnel handoff", "reqs": ["core:R1.2", "edge-api:R4.1"]},
        ]
        res = distill.distill_milestone(self.conn, self.product_repo, 7, items=items)

        delta_text = Path(res["delta_path"]).read_text(encoding="utf-8")
        outside_d, bullets_d = _parse_outside_and_bullets(delta_text)
        for line_no, text in outside_d:
            self.assertEqual(QUAL_REQ_FIND_RE.findall(text), [], f"DELTA outside line {line_no}: {text}")
            self.assertEqual(BARE_REQ_FIND_RE.findall(text), [], f"DELTA outside line {line_no}: {text}")

        self.assertEqual(len(bullets_d), 3)
        for line_no, btext in bullets_d:
            quals = QUAL_REQ_FIND_RE.findall(btext)
            stripped = QUAL_REQ_FIND_RE.sub(" ", btext)
            bares = BARE_REQ_FIND_RE.findall(stripped)
            has_ns = bool(NON_SPEC_MARKER_RE.search(btext))
            self.assertEqual(bares, [], f"bare req in bullet line {line_no}: {btext}")
            self.assertTrue(bool(quals) ^ has_ns, f"must have EITHER qualified req OR [non-spec]: {btext}")

        state_text = Path(res["state_path"]).read_text(encoding="utf-8")
        outside_s, bullets_s = _parse_outside_and_bullets(state_text)
        for line_no, text in outside_s:
            self.assertEqual(QUAL_REQ_FIND_RE.findall(text), [], f"STATE outside line {line_no}: {text}")
            self.assertEqual(BARE_REQ_FIND_RE.findall(text), [], f"STATE outside line {line_no}: {text}")
        for line_no, btext in bullets_s:
            quals = QUAL_REQ_FIND_RE.findall(btext)
            has_ns = bool(NON_SPEC_MARKER_RE.search(btext))
            self.assertFalse(bool(quals) and has_ns, f"STATE invalid-non-spec line {line_no}: {btext}")

    def test_r1_refuses_bare_req_and_invalid_non_spec(self):
        with self.assertRaises(distill.DistillError):
            distill.format_delta_bullet({"text": "Fixes R1.1 bug"})
        with self.assertRaises(distill.DistillError):
            distill.format_delta_bullet("Bad_Key:R1.1 Fixes bug")
        with self.assertRaises(distill.DistillError):
            distill.format_delta_bullet("UPPER:R1.1 Fixes bug")
        with self.assertRaises(distill.DistillError):
            distill.format_delta_bullet("0bad:R1.1 Fixes bug")
        _, verrs = distill.validate_distillation_markdown("- Fixes R1.1 bug [non-spec]\n", require_tagged_bullets=True)
        self.assertTrue(any("bare requirement" in e for e in verrs), verrs)

        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(
                self.conn, self.product_repo, 1, items=[{"text": "Fixes R1.1 bug"}]
            )
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(
                self.conn, self.product_repo, 1, items=[{"text": "Fixes bug", "reqs": ["R1.1"]}]
            )
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(
                self.conn,
                self.product_repo,
                1,
                items=[{"text": "Fixes bug", "reqs": ["core:R1.1"], "non_spec": True}],
            )
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(
                self.conn,
                self.product_repo,
                1,
                items=["core:R1.1 Fixes bug [non-spec]"],
            )
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(
                self.conn, self.product_repo, 1, items=[{"text": "Bad key", "reqs": ["Bad_Key:R1.1"]}]
            )
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(self.conn, self.product_repo, "../evil", items=[])
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(self.conn, self.product_repo, "1.R1.1", items=[])
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["bad \ud800 surrogate"])
        with self.assertRaises(distill.DistillError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["bad \x85 c1"])

    def test_r1_refuses_symlink_destinations_without_partial_writes(self):
        decoy = self.tmp / "decoy.txt"
        decoy.write_text("untouched\n", encoding="utf-8")

        # Symlink STATE.md
        os.symlink(str(decoy), str(self.product_repo / "STATE.md"))
        with self.assertRaises(distill.SymlinkError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["Task one [non-spec]"])
        self.assertEqual(decoy.read_text(encoding="utf-8"), "untouched\n")
        self.assertFalse((self.product_repo / "DELTA-m1.md").exists())
        (self.product_repo / "STATE.md").unlink()

        # Symlink DELTA-m1.md (dangling symlink too)
        os.symlink(str(self.tmp / "missing-target"), str(self.product_repo / "DELTA-m1.md"))
        with self.assertRaises(distill.SymlinkError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["Task one [non-spec]"])
        self.assertFalse((self.product_repo / "STATE.md").exists())
        (self.product_repo / "DELTA-m1.md").unlink()

        # Symlink state/ directory
        other_dir = self.tmp / "other-state"
        other_dir.mkdir()
        os.symlink(str(other_dir), str(self.product_repo / "state"))
        with self.assertRaises(distill.SymlinkError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["Task one [non-spec]"])
        self.assertFalse((self.product_repo / "STATE.md").exists())
        (self.product_repo / "state").unlink()

        # Symlink state/snapshot-open.json
        (self.product_repo / "state").mkdir()
        os.symlink(str(decoy), str(self.product_repo / "state" / "snapshot-open.json"))
        with self.assertRaises(distill.SymlinkError):
            distill.distill_milestone(self.conn, self.product_repo, 1, items=["Task one [non-spec]"])
        self.assertEqual(decoy.read_text(encoding="utf-8"), "untouched\n")
        self.assertFalse((self.product_repo / "STATE.md").exists())
        (self.product_repo / "state" / "snapshot-open.json").unlink()

        # Intermediate symlink ancestor in out_dir pointing outside product_repo
        outside_dir = self.tmp / "outside-target"
        (outside_dir / "sub").mkdir(parents=True)
        os.symlink(str(outside_dir), str(self.product_repo / "escape-link"))
        with self.assertRaises(distill.SymlinkError):
            distill.distill_milestone(
                self.conn,
                self.product_repo,
                1,
                items=["Task one [non-spec]"],
                out_dir=self.product_repo / "escape-link" / "sub",
            )
        self.assertFalse((outside_dir / "sub" / "STATE.md").exists())
        (self.product_repo / "escape-link").unlink()

        # Read-only state/ directory leaves zero partial writes on STATE.md or DELTA-m1.md
        os.chmod(str(self.product_repo / "state"), 0o555)
        try:
            with self.assertRaises(OSError):
                distill.distill_milestone(self.conn, self.product_repo, 1, items=["Task one [non-spec]"])
            self.assertFalse((self.product_repo / "STATE.md").exists())
            self.assertFalse((self.product_repo / "DELTA-m1.md").exists())
        finally:
            os.chmod(str(self.product_repo / "state"), 0o755)

    def test_r1_html_comments_em_dash_and_db_metadata_sanitization(self):
        state_db.park_finding(
            self.conn,
            records_repo="demo-records", identity=self.records,
            ext_id="R1.1",
            level="S3",
            finding="Keep parser safe \u2014 check Bad_Key:R2.2 notes",
            now=NOW,
            area="R3.3",
        )
        res = distill.distill_milestone(
            self.conn,
            self.product_repo,
            3,
            items=[
                "<!-- core:R1.1 --> Updated P1 helper in docs/specs/",
                "Tidied layout \u2014 fast path <!-- [non-spec] -->",
            ],
        )
        delta_text = Path(res["delta_path"]).read_text(encoding="utf-8")
        state_text = Path(res["state_path"]).read_text(encoding="utf-8")
        self.assertNotIn("\u2014", delta_text)
        self.assertNotIn("\u2014", state_text)
        # Masked lines must carry visible [non-spec] outside HTML comments
        masked_delta = re.sub(r"<!--.*?-->", " ", delta_text)
        for line in masked_delta.splitlines():
            if line.startswith("- "):
                self.assertIn("[non-spec]", line)
        _, s_errs = distill.validate_distillation_markdown(state_text, require_tagged_bullets=False)
        self.assertEqual(s_errs, [])

    def test_r1_default_items_from_db_and_out_dir(self):
        self._seed_store()
        out_dir = self.tmp / "custom-out"
        res = distill.distill_milestone(self.conn, self.product_repo, 2, out_dir=out_dir)
        self.assertEqual(Path(res["state_path"]), out_dir / "STATE.md")
        self.assertEqual(Path(res["delta_path"]), out_dir / "DELTA-m2.md")
        self.assertEqual(Path(res["snapshot_path"]), out_dir / "state" / "snapshot-open.json")
        delta_text = Path(res["delta_path"]).read_text(encoding="utf-8")
        outside, bullets = _parse_outside_and_bullets(delta_text)
        self.assertGreaterEqual(len(bullets), 1)
        for _, line in outside:
            self.assertEqual(QUAL_REQ_FIND_RE.findall(line), [])
            self.assertEqual(BARE_REQ_FIND_RE.findall(line), [])
        for _, btext in bullets:
            quals = QUAL_REQ_FIND_RE.findall(btext)
            stripped = QUAL_REQ_FIND_RE.sub(" ", btext)
            self.assertEqual(BARE_REQ_FIND_RE.findall(stripped), [])
            self.assertTrue(bool(quals) ^ bool(NON_SPEC_MARKER_RE.search(btext)))


    def _destinations(self):
        return (self.product_repo / "STATE.md", self.product_repo / "DELTA-m4.md",
                self.product_repo / "state" / "snapshot-open.json")

    def _leftovers(self):
        found = []
        for folder in (self.product_repo, self.product_repo / "state"):
            if folder.is_dir():
                found += [n for n in os.listdir(folder) if n.endswith((".tmp", ".keep"))]
        return found

    def _distill_with_failing_replace(self, nth):
        real_replace = os.replace
        calls = []
        dests = {str(d) for d in self._destinations()}

        def replace(src, dst, *args, **kwargs):  # the commit's replaces: a .tmp onto a destination
            if os.fspath(src).endswith(".tmp") and os.fspath(dst) in dests:
                calls.append(dst)
                if len(calls) == nth:
                    raise OSError(5, "planted failure of replace %d" % nth)
            return real_replace(src, dst, *args, **kwargs)

        with mock.patch.object(distill.os, "replace", replace):
            with self.assertRaises(distill.DistillError):
                distill.distill_milestone(
                    self.conn, self.product_repo, 4,
                    items=[{"text": "Added a writer", "reqs": ["core:R1.1"]}])
        self.assertEqual(len(calls), nth)

    def test_r5_a_failed_replace_restores_the_three_present_files(self):
        self._seed_store()
        (self.product_repo / "state").mkdir()
        before = []
        for i, dest in enumerate(self._destinations()):
            dest.write_bytes(b"old bytes %d\n" % i)
            before.append(dest.read_bytes())
        for nth in (1, 2, 3):
            with self.subTest(replace=nth):
                self._distill_with_failing_replace(nth)
                self.assertEqual([d.read_bytes() for d in self._destinations()], before)
                self.assertEqual(self._leftovers(), [])

    def test_r5_a_failed_replace_leaves_no_file_where_none_was(self):
        self._seed_store()
        for nth in (1, 2, 3):
            with self.subTest(replace=nth):
                self._distill_with_failing_replace(nth)
                self.assertEqual([d.exists() for d in self._destinations()], [False] * 3)
                self.assertEqual(self._leftovers(), [])


class TestHoldoutsRunner(_Base):
    def _register_target_config(self, target_name: str, target_checkout: Path, common_dir: str | None = None):
        cfg_dir = self.product_repo / ".claude" / "agentik"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        lines = [
            "schema: agentik.repo/1",
            "role: product",
            "targets:",
            f"  {target_name}:",
            f"    checkout: {target_checkout}",
        ]
        if common_dir is not None:
            lines.append(f"    git_common_dir: {common_dir}")
        (cfg_dir / "config.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _write_holdout(self, target_name: str, feature_text: str, steps_code: str):
        hdir = self.product_repo / "holdouts" / target_name
        sdir = hdir / "steps"
        sdir.mkdir(parents=True, exist_ok=True)
        (hdir / "suite.feature").write_text(feature_text, encoding="utf-8")
        (sdir / "steps.py").write_text(steps_code, encoding="utf-8")
        return hdir

    def test_r2_unknown_target_fails_closed(self):
        with self.assertRaises(holdouts.UnknownTargetError) as ctx:
            holdouts.resolve_target(self.product_repo, "unknown-target", conn=self.conn)
        self.assertEqual(ctx.exception.exit_code, 1)

        with self.assertRaises(holdouts.UnknownTargetError):
            holdouts.resolve_target(self.product_repo, "../escape", conn=self.conn)

        non_git = self.tmp / "plain-dir"
        non_git.mkdir()
        self._register_target_config("nogit", non_git)
        with self.assertRaises(holdouts.UnknownTargetError):
            holdouts.resolve_target(self.product_repo, "nogit", conn=self.conn)

        repo_a = self.tmp / "repo-a"
        repo_b = self.tmp / "repo-b"
        _init_git_repo(repo_a)
        _init_git_repo(repo_b)
        self._register_target_config("mismatch", repo_a, common_dir=_git_common_dir(repo_b))
        with self.assertRaises(holdouts.UnknownTargetError):
            holdouts.resolve_target(self.product_repo, "mismatch", conn=self.conn)

    def test_r2_resolve_target_from_state_db_and_manifest(self):
        target_repo = self.tmp / "widget-checkout"
        _init_git_repo(target_repo)
        common = _git_common_dir(target_repo)

        # Resolve via state.db checkout_leases registration
        state_db.take_lease(self.conn, str(target_repo), "sess-1", "target:widget", 3600, NOW)
        resolved = holdouts.resolve_target(self.product_repo, "widget", conn=self.conn)
        self.assertEqual(Path(resolved["checkout"]).resolve(), target_repo.resolve())
        self.assertEqual(Path(resolved["git_common_dir"]).resolve(), Path(common).resolve())

        # Resolve via product manifest + git_common_dir check
        self._register_target_config("widget-cfg", target_repo, common_dir=common)
        resolved2 = holdouts.resolve_target(self.product_repo, "widget-cfg", conn=self.conn)
        self.assertEqual(Path(resolved2["checkout"]).resolve(), target_repo.resolve())

        # Resolve via <product-repo>/targets/<name>/target.yaml stub (checkout_path + common_dir)
        stub_dir = self.product_repo / "targets" / "widget-stub"
        stub_dir.mkdir(parents=True, exist_ok=True)
        (stub_dir / "target.yaml").write_text(
            f"name: widget-stub\ncheckout_path: {target_repo}\ncommon_dir: {common}\n",
            encoding="utf-8",
        )
        resolved3 = holdouts.resolve_target(self.product_repo, "widget-stub", conn=self.conn)
        self.assertEqual(Path(resolved3["checkout"]).resolve(), target_repo.resolve())

        # Corrupt config.yaml fails closed even when state.db has a lease
        (self.product_repo / ".claude" / "agentik" / "config.yaml").write_text(
            "schema: wrong\nrole: invalid\n", encoding="utf-8"
        )
        with self.assertRaises(holdouts.UnknownTargetError):
            holdouts.resolve_target(self.product_repo, "widget", conn=self.conn)

    def test_r2_passing_holdout_runs_in_target_checkout_with_cpus_1(self):
        target_repo = self.tmp / "app-checkout"
        _init_git_repo(target_repo)
        (target_repo / "target.marker").write_text("ok\n", encoding="utf-8")
        self._register_target_config("app", target_repo, common_dir=_git_common_dir(target_repo))

        feature = (
            "@spec-1.1\n"
            "Feature: Blind smoke\n"
            "  @core:R1.2\n"
            "  Scenario: Runs in target checkout\n"
            "    Then cwd is the target checkout and AGENTIK_CPUS is 1\n"
        )
        steps = (
            "import os\n"
            "from gherkin_run import step\n\n"
            "@step(r'cwd is the target checkout and AGENTIK_CPUS is 1')\n"
            "def check_env(ctx):\n"
            "    assert os.path.isfile('target.marker'), 'wrong cwd: ' + os.getcwd()\n"
            "    assert os.environ.get('AGENTIK_CPUS') == '1', os.environ.get('AGENTIK_CPUS')\n"
        )
        self._write_holdout("app", feature, steps)

        caller_env = dict(os.environ)
        caller_env["AGENTIK_CPUS"] = "8"
        res = holdouts.run_holdouts(
            self.product_repo, "app", conn=self.conn, gherkin_run=GHERKIN_RUN, env=caller_env
        )
        self.assertEqual(res["passed"], 1)
        self.assertEqual(res["failed"], 0)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["failed_tags"], [])
        self.assertEqual(res["attempts"], 1)

        # Symlinked holdouts/<target>/steps directory is refused closed
        ext_steps = self.tmp / "ext-steps"
        ext_steps.mkdir()
        (ext_steps / "steps.py").write_text(steps, encoding="utf-8")
        sdir = self.product_repo / "holdouts" / "app" / "steps"
        shutil.rmtree(sdir)
        os.symlink(str(ext_steps), str(sdir))
        with self.assertRaises(holdouts.HoldoutError):
            holdouts.run_holdouts(
                self.product_repo, "app", conn=self.conn, gherkin_run=GHERKIN_RUN
            )

    def test_r2_blind_failure_returns_only_counts_and_allowed_tags(self):
        target_repo = self.tmp / "app-fail"
        _init_git_repo(target_repo)
        self._register_target_config("app", target_repo, common_dir=_git_common_dir(target_repo))

        feature = (
            "@spec-2.3\n"
            "Feature: Secret holdout\n"
            "  @core:R4.5 @internal-secret-hint\n"
            "  Scenario: SECRET_SCENARIO_TEXT_DO_NOT_LEAK\n"
            "    Then the secret invariant holds\n"
        )
        steps = (
            "from gherkin_run import step\n\n"
            "@step(r'the secret invariant holds')\n"
            "def fail_step(ctx):\n"
            "    assert False, 'SECRET_ASSERTION_DIFF_EXPECTED_42_GOT_99'\n"
        )
        self._write_holdout("app", feature, steps)

        res = holdouts.run_holdouts(
            self.product_repo, "app", conn=self.conn, gherkin_run=GHERKIN_RUN
        )
        self.assertEqual(res["passed"], 0)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["failed_tags"], ["@spec-2.3", "core:R4.5"])

        blob = json.dumps(res)
        self.assertNotIn("SECRET_SCENARIO_TEXT_DO_NOT_LEAK", blob)
        self.assertNotIn("SECRET_ASSERTION_DIFF", blob)
        self.assertNotIn("internal-secret-hint", blob)

    def test_r2_ciphertext_0700_temp_dir_wiped_in_finally(self):
        target_repo = self.tmp / "app-enc"
        _init_git_repo(target_repo)
        self._register_target_config("app", target_repo, common_dir=_git_common_dir(target_repo))

        hdir = self.product_repo / "holdouts" / "app"
        hdir.mkdir(parents=True, exist_ok=True)
        (hdir / "suite.feature.enc").write_bytes(b"opaque-ciphertext")

        seen = {}

        def decrypt_ok(src_dir, dst_dir):
            seen["parent"] = os.path.dirname(dst_dir)
            seen["parent_mode"] = stat.S_IMODE(os.lstat(seen["parent"]).st_mode)
            seen["dst_mode"] = stat.S_IMODE(os.lstat(dst_dir).st_mode)
            steps_dir = Path(dst_dir) / "steps"
            steps_dir.mkdir(parents=True, exist_ok=True)
            (Path(dst_dir) / "dec.feature").write_text(
                "@spec-3.1\nFeature: Decrypted\n  Scenario: Passes\n    Then it passes\n",
                encoding="utf-8",
            )
            (steps_dir / "steps.py").write_text(
                "from gherkin_run import step\n@step(r'it passes')\ndef ok(ctx):\n    assert True\n",
                encoding="utf-8",
            )

        res = holdouts.run_holdouts(
            self.product_repo,
            "app",
            conn=self.conn,
            gherkin_run=GHERKIN_RUN,
            decrypt_fn=decrypt_ok,
        )
        self.assertEqual(res["passed"], 1)
        self.assertEqual(seen["parent_mode"], 0o700)
        self.assertEqual(seen["dst_mode"], 0o700)
        self.assertFalse(os.path.exists(seen["parent"]))

        # Also wiped when decrypt_fn raises
        seen_err = {}

        def decrypt_fail(src_dir, dst_dir):
            seen_err["parent"] = os.path.dirname(dst_dir)
            (Path(dst_dir) / "leaked.txt").write_text("plaintext secret", encoding="utf-8")
            raise RuntimeError("decryption failed")

        with self.assertRaises(holdouts.HoldoutError):
            holdouts.run_holdouts(
                self.product_repo,
                "app",
                conn=self.conn,
                gherkin_run=GHERKIN_RUN,
                decrypt_fn=decrypt_fail,
            )
        self.assertFalse(os.path.exists(seen_err["parent"]))

    def test_r2_automatic_retries_capped_at_one(self):
        target_repo = self.tmp / "app-retry"
        _init_git_repo(target_repo)
        self._register_target_config("app", target_repo, common_dir=_git_common_dir(target_repo))
        counter = target_repo / "runs.count"

        # Case 1: retries > 1 or retries < 0 or bool is strictly refused
        feature = (
            "@spec-4.1\n"
            "Feature: Flaky\n"
            "  Scenario: Always fails\n"
            "    Then record attempt and fail\n"
        )
        steps = (
            "from pathlib import Path\n"
            "from gherkin_run import step\n\n"
            "@step(r'record attempt and fail')\n"
            "def do_fail(ctx):\n"
            "    p = Path('runs.count')\n"
            "    n = int(p.read_text()) if p.exists() else 0\n"
            "    p.write_text(str(n + 1))\n"
            "    assert False, 'still failing'\n"
        )
        self._write_holdout("app", feature, steps)
        for bad_retries in (2, 5, -1, True):
            with self.assertRaises((holdouts.HoldoutError, ValueError)):
                holdouts.run_holdouts(
                    self.product_repo,
                    "app",
                    conn=self.conn,
                    retries=bad_retries,
                    gherkin_run=GHERKIN_RUN,
                )
        self.assertFalse(counter.exists())

        res = holdouts.run_holdouts(
            self.product_repo, "app", conn=self.conn, retries=1, gherkin_run=GHERKIN_RUN
        )
        self.assertEqual(res["attempts"], 2)
        self.assertEqual(int(counter.read_text()), 2)
        self.assertEqual(res["failed"], 1)

        # Case 2: fails first, passes on retry -> passes with attempts == 2
        counter.unlink()
        steps_flaky = (
            "from pathlib import Path\n"
            "from gherkin_run import step\n\n"
            "@step(r'record attempt and fail')\n"
            "def do_flaky(ctx):\n"
            "    p = Path('runs.count')\n"
            "    n = int(p.read_text()) + 1 if p.exists() else 1\n"
            "    p.write_text(str(n))\n"
            "    assert n >= 2, 'first run failed'\n"
        )
        self._write_holdout("app", feature, steps_flaky)
        res2 = holdouts.run_holdouts(
            self.product_repo, "app", conn=self.conn, retries=1, gherkin_run=GHERKIN_RUN
        )
        self.assertEqual(res2["attempts"], 2)
        self.assertEqual(res2["passed"], 1)
        self.assertEqual(res2["failed"], 0)
        self.assertEqual(res2["failed_tags"], [])

    def _bg_run(self, steps_body, **kwargs):
        target_repo = self.tmp / "app-bg"
        _init_git_repo(target_repo)
        self._register_target_config("app", target_repo, common_dir=_git_common_dir(target_repo))
        feature = "Feature: Background\n  Scenario: leaves a process\n    Then the step acts\n"
        steps = (
            "import os, subprocess, time\n"
            "from gherkin_run import step\n\n"
            "@step(r'the step acts')\n"
            "def acts(ctx):\n" + steps_body
        )
        self._write_holdout("app", feature, steps)
        began = time.monotonic()
        try:
            return holdouts.run_holdouts(
                self.product_repo, "app", conn=self.conn, gherkin_run=GHERKIN_RUN, **kwargs)
        finally:
            self.elapsed = time.monotonic() - began

    def _read_pid(self, name):
        # No cleanup kills it: a pid read back may be another's by then; a sleep ends itself.
        return int((self.tmp / name).read_text(encoding="utf-8"))

    def test_r4_a_process_left_in_the_group_neither_holds_the_run_nor_outlives_it(self):
        res = self._bg_run(
            "    p = subprocess.Popen(['/bin/sleep', '30'])\n"
            "    open(%r, 'w').write(str(p.pid))\n" % str(self.tmp / "bg.pid"))
        self.assertLess(self.elapsed, scaled(5))
        self.assertEqual((res["ok"], res["passed"], res["total"]), (True, 1, 1))
        pid = self._read_pid("bg.pid")
        self.assertTrue(_gone_within(lambda: _pid_alive(pid), scaled(2)), pid)

    def test_r4_a_process_in_a_session_of_its_own_does_not_hold_the_run(self):
        res = self._bg_run(
            "    p = subprocess.Popen(['/bin/sleep', '20'], start_new_session=True)\n"
            "    open(%r, 'w').write(str(p.pid))\n" % str(self.tmp / "own.pid"))
        self._read_pid("own.pid")
        self.assertLess(self.elapsed, scaled(5))
        self.assertTrue(res["ok"])

    def test_r4_a_run_past_its_bound_raises_and_leaves_no_process_of_its_group(self):
        with self.assertRaises(holdouts.HoldoutError) as ctx:
            self._bg_run(
                "    open(%r, 'w').write(str(os.getpgrp()))\n"
                "    time.sleep(30)\n" % str(self.tmp / "group.pid"),
                timeout=int(scaled(1)))
        self.assertLess(self.elapsed, scaled(5))
        self.assertIn("bound of %d s" % scaled(1), str(ctx.exception))
        self.assertNotIsInstance(ctx.exception, holdouts.HoldoutUsageError)
        pgid = int((self.tmp / "group.pid").read_text(encoding="utf-8"))
        self.assertTrue(_gone_within(lambda: _group_alive(pgid), scaled(2)), pgid)

    def test_r4_parse_report_preserves_check_json_depth(self):
        # Embed deep nesting inside an ignored metadata field of a valid feature object so
        # Python 3.15's non-recursive json.loads would succeed if _check_json_depth were removed.
        nested_over = "[" * (state_db.MAX_JSON_DEPTH - 1) + "]" * (state_db.MAX_JSON_DEPTH - 1)
        deep_report = '[{"elements": [], "meta": ' + nested_over + "}]"
        with self.assertRaises(holdouts.HoldoutError) as ctx:
            holdouts.parse_blind_report(deep_report)
        self.assertIn("JSON depth", str(ctx.exception))

        # Exact MAX_JSON_DEPTH (outer list = 1, object = 2, nested = MAX_JSON_DEPTH - 2) passes
        nested_exact = "[" * (state_db.MAX_JSON_DEPTH - 2) + "]" * (state_db.MAX_JSON_DEPTH - 2)
        ok_report = '[{"elements": [], "meta": ' + nested_exact + "}]"
        parsed = holdouts.parse_blind_report(ok_report)
        self.assertEqual(parsed["total"], 0)


if __name__ == "__main__":
    unittest.main()
