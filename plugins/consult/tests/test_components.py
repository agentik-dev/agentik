"""Component hygiene uses the installed scanner and never runs reviewed code."""
import json
import os
from unittest import mock

from tests.test_c1_check import ADDRESS, Base, table, write
from consult import discover


class Components(Base):
    def sample(self, manifest="outer\tlib\tone\ninner\tlib/sub\ttwo\n"):
        top = self.repo(files={
            "components.tsv": manifest, "root.txt": ADDRESS,
            ".hygiene-allow": "root.txt: lan\nlib/sub/bad.txt: lan\n",
            "lib/.hygiene-allow": "ok.txt: lan\nsub/bad.txt: lan\n",
            "lib/ok.txt": ADDRESS, "lib/sub/bad.txt": ADDRESS,
            "lib/sub/ok.txt": ADDRESS, "lib/sub/.hygiene-allow": "ok.txt: lan\n",
        })
        self.git(top, "add", "components.tsv", ".hygiene-allow")
        return top

    def scoped(self, top):
        result, payload = self.check_json("--components", top)
        self.assertNotIn(ADDRESS, result.stdout + result.stderr)
        rows = [r for r in payload["checks"] if r["checker"] == "hygiene"]
        coverage = {f["file"] for f in payload["files"] if "hygiene" in f["checkers"]}
        return result.returncode, rows, coverage

    def test_deepest_scope_wins(self):
        top = self.sample()
        write(top, {"components.tsv": "# changed\n", ".hygiene-allow": "other: lan\n"})
        code, rows, coverage = self.scoped(top)
        self.assertEqual(code, 1)
        self.assertEqual([(r["file"], r["status"]) for r in rows],
                         [(".", "ok"), ("lib/sub", "fail"), ("lib", "ok"), (".", "note")])
        self.assertIn("lib/sub/bad.txt: lan", rows[1]["detail"])
        self.assertTrue({"root.txt", "lib/ok.txt", "lib/sub/bad.txt"} <= coverage)
        write(top, {"lib/sub/bad.txt": "clean"})
        self.assertEqual(self.scoped(top)[0], 0)
        self.assertEqual(self.check_json(top)[0].returncode, 1)

    def test_generic_scans_report_their_limit_without_disclosing_the_list(self):
        top = self.sample()
        marker = "sample-term"
        write(top, {"lib/sub/bad.txt": marker})
        policy = self.env["AGENTIK_HYGIENE_PRIVATE"]
        for state in ("empty", "missing", "unreadable", "loaded"):
            with self.subTest(state=state):
                if state == "missing":
                    os.unlink(policy)
                elif state == "unreadable":
                    with open(policy, "wb") as handle:
                        handle.write(b"\xff")
                elif state == "loaded":
                    write(self.tmp, {"private-list": "sample\t" + marker + "\n"})
                result, payload = self.check_json("--components", top)
                plain = self.run_tool("check", "--components", top)
                for run in (result, plain):
                    self.assertNotIn(policy, run.stdout + run.stderr)
                    self.assertNotIn(marker, run.stdout + run.stderr)
                    self.assertEqual(run.returncode, int(state == "loaded"))
                rows = [r for r in payload["checks"] if r["checker"] == "hygiene"]
                notes = [r["detail"] for r in rows if r["status"] == "note"]
                if state == "loaded":
                    self.assertFalse(notes)
                    self.assertTrue(any("bad.txt: sample" in r["detail"] for r in rows))
                else:
                    self.assertEqual(len(notes), 1)
                    self.assertIn("generic groups only", notes[0])
                    self.assertIn("repository root, lib/sub, lib", notes[0])
                    self.assertIn("generic groups only", plain.stdout)

    def test_bad_component_policy_never_earns_coverage(self):
        top = self.sample()
        write(top, {"lib/.hygiene-allow": "bad row"})
        code, rows, coverage = self.scoped(top)
        self.assertEqual(code, 1)
        self.assertEqual([r["file"] for r in rows if r["status"] == "unknown"], ["lib"])
        self.assertIn("lib/sub/bad.txt", coverage)
        self.assertNotIn("lib/ok.txt", coverage)
        write(top, {"lib/sub/bad.txt": "clean"})
        self.assertEqual(self.scoped(top)[0], 3)

    def test_missing_and_untracked_manifest(self):
        top = self.repo(files={"lib/example": ADDRESS})
        for files in ({}, {"components.tsv": "widget\tlib\ttool\n", "lib/.hygiene-allow": "example: lan\n"}):
            write(top, files)
            code, rows, _ = self.scoped(top)
            self.assertEqual(code, 1)
            self.assertEqual([r["status"] for r in rows], ["unknown", "fail", "note"])
            self.assertIn("lib/example", rows[1]["detail"])

    def test_missing_folder_link_and_unsafe_prefix(self):
        top = self.sample("widget\tother\ttool\n")
        self.assertIn("unknown", [r["status"] for r in self.scoped(top)[1]])
        os.symlink(self.home, os.path.join(top, "other"))
        self.assertIn("unknown", [r["status"] for r in self.scoped(top)[1]])
        for prefix in ("../elsewhere", "/outside", ".git", "lib//sub"):
            write(top, {"components.tsv": "widget\t%s\ttool\n" % prefix})
            self.git(top, "add", "components.tsv")
            _, rows, _ = self.scoped(top)
            self.assertIn("unsafe", rows[0]["detail"])

    def test_root_scope_does_not_accept_an_unrelated_sibling(self):
        word = "decis" + "ions"
        other = "respea" + "k"
        top = self.sample(word + "\tlib\ttool\n")
        write(top, {"names.txt": word, "mixed.txt": word + " " + other})
        _, rows, _ = self.scoped(top)
        failures = [r["detail"] for r in rows if r["file"] == "." and r["status"] == "fail"]
        self.assertEqual(len(failures), 1, json.dumps(rows))
        self.assertIn("mixed.txt", failures[0])

    def test_unstaged_root_allowlist_cannot_hide_a_finding(self):
        top = self.sample()
        write(top, {"bad": ADDRESS, ".hygiene-allow": "bad: lan\n"})
        _, rows, _ = self.scoped(top)
        self.assertTrue(any(r["detail"].startswith("bad: lan") for r in rows))

    def test_manifest_and_root_exemptions_are_one_index_snapshot(self):
        from consult import check, components

        top = self.repo(files={"components.tsv": "one\tlib\ta\n", ".hygiene-allow": "# empty\n",
                               "lib/ok": "clean", "extra/item": ADDRESS})
        self.git(top, "add", ".")
        repo = discover.Repo(top, self.env)
        git = discover.git
        staged = False

        def stage_together(folder, env, *args):
            nonlocal staged
            result = git(folder, env, *args)
            if not staged and "--stage" in args:
                # Both policies reject the item. Only the old ownership
                # combined with the new root exemption could pass.
                write(top, {"components.tsv": "one\tlib\ta\ntwo\textra\tb\n",
                            ".hygiene-allow": "extra/item: lan\n"})
                self.git(top, "add", "components.tsv", ".hygiene-allow")
                staged = True
            return result

        with mock.patch.object(discover, "git", side_effect=stage_together):
            rows = components.checks(repo, self.env, check.in_process, check.row)
        self.assertTrue(staged)
        self.assertTrue(any(r["status"] == "fail" and "extra/item: lan" in r["detail"] for r in rows))
        self.assertTrue(any(r["status"] == "unknown" for r in rows))
        self.assertFalse(any(r["status"] == "ok" for r in rows))
        self.assertFalse(any("hygiene" in f.read for f in repo.files))
        rows = components.checks(repo, self.env, check.in_process, check.row)
        self.assertEqual([r["file"] for r in rows if r["status"] == "fail"], ["extra"])
        self.assertFalse(any(r["status"] == "unknown" for r in rows))

    def test_only_root_coverage_expires_when_its_indexed_policy_changes(self):
        from consult import check, components

        top = self.sample()
        repo = discover.Repo(top, self.env)

        def change_policy(repo, checker, run, env):
            result = check.in_process(repo, checker, run, env)
            if run.about == ".":
                write(top, {".hygiene-allow": "# empty\n"})
                self.git(top, "add", ".hygiene-allow")
            return result

        rows = components.checks(repo, self.env, change_policy, check.row)
        self.assertEqual([r["status"] for r in rows if r["file"] == "." and r["status"] != "note"],
                         ["unknown"])
        covered = {f.rel for f in repo.files if "hygiene" in f.read}
        self.assertIn("lib/sub/bad.txt", covered)
        self.assertNotIn("root.txt", covered)

    def test_unrelated_staging_does_not_expire_policy(self):
        from consult import check, components

        top = self.sample()
        repo = discover.Repo(top, self.env)

        def stage_content(repo, checker, run, env):
            result = check.in_process(repo, checker, run, env)
            if run.about == ".":
                self.git(top, "add", "root.txt")
            return result

        rows = components.checks(repo, self.env, stage_content, check.row)
        self.assertFalse(any(r["status"] == "unknown" for r in rows))
        self.assertIn("root.txt", {f.rel for f in repo.files if "hygiene" in f.read})

    def test_nonregular_indexed_allowlist_leaves_component_findings_visible(self):
        top = self.sample()
        path = os.path.join(top, ".hygiene-allow")
        os.unlink(path)
        os.symlink("root.txt", path)
        self.git(top, "add", ".hygiene-allow")
        os.unlink(path)
        write(top, {".hygiene-allow": "root.txt: lan\n"})
        _, rows, coverage = self.scoped(top)
        self.assertEqual([r["file"] for r in rows if r["status"] == "unknown"], ["."])
        self.assertEqual([r["file"] for r in rows if r["status"] == "fail"], ["lib/sub"])
        self.assertNotIn("root.txt", coverage)
        self.assertIn("lib/sub/bad.txt", coverage)

    def test_missing_index_objects_stay_offline_without_claiming_coverage(self):
        top = self.sample()
        self.env["GIT_NO_LAZY_FETCH"] = "0"
        self.stub("git", """#!/bin/sh
case " $* " in
    *" cat-file "*)
        if [ "$GIT_NO_LAZY_FETCH" != 1 ]; then
            touch "$HOME/fetch-attempt"
        fi
        exit 1 ;;
esac
exec /usr/bin/git "$@"
""")
        code, rows, coverage = self.scoped(top)
        self.assertFalse(os.path.exists(os.path.join(self.home, "fetch-attempt")))
        self.assertEqual(code, 3)
        self.assertTrue(all(r["status"] == "unknown" for r in rows))
        self.assertFalse(coverage)

    def test_records_lookup_restores_the_callers_fetch_setting_on_error(self):
        top = self.sample()

        def fail(folder):
            self.assertEqual(os.environ.get("GIT_NO_LAZY_FETCH"), "1")
            raise OSError("unavailable")

        with mock.patch.dict(os.environ, {"GIT_NO_LAZY_FETCH": "0"}):
            with mock.patch.object(discover.agentik_records, "resolve", fail), self.assertRaises(OSError):
                discover.Repo(top, self.env)
            self.assertEqual(os.environ["GIT_NO_LAZY_FETCH"], "0")

    def test_missing_checker_does_not_hide_rejection(self):
        top = self.sample()
        write(top, {"CLAUDE.md": "# Test", table.LEDGER: "# Ledger"})
        result, payload = self.check_json("--components", top, PATH="/usr/bin:/bin")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(any(r["status"] == "unknown" and r["checker"] == "render-lint"
                            for r in payload["checks"]))
        self.assertTrue(any(r["status"] == "fail" and r["checker"] == "hygiene"
                            for r in payload["checks"]))

    def test_component_coverage_tracks_the_scanners_file_list(self):
        from consult import check, components, inprocess

        top = self.sample()
        repo = discover.Repo(top, self.env)
        scanner = inprocess.load("hygiene")
        files = scanner.files

        def run():
            rows = components.checks(repo, self.env, check.in_process, check.row)
            self.assertIs(scanner.files, files)
            covered = {f.rel for f in repo.files if "hygiene" in f.read}
            self.assertIn("lib/sub/bad.txt", covered)
            self.assertTrue(any(r["status"] == "fail" and "bad.txt" in r["detail"] for r in rows))
            missing = {r["file"] for r in rows if r["status"] == "unknown"}
            return covered, missing

        covered, missing = run()
        self.assertIn("lib/ok.txt", covered)
        self.assertFalse(missing)
        # The file still exists, but Git stops listing it after discovery.
        write(top, {"lib/.gitignore": "/ok.txt\n"})
        covered, missing = run()
        self.assertNotIn("lib/ok.txt", covered)
        self.assertIn("lib/sub/ok.txt", covered)
        self.assertEqual(missing, {"lib"})
        write(top, {"lib/.gitignore": "ok.txt\n"})
        covered, missing = run()
        self.assertNotIn("lib/ok.txt", covered)
        self.assertNotIn("lib/sub/ok.txt", covered)
        self.assertEqual(missing, {"lib", "lib/sub"})
        os.unlink(os.path.join(top, "lib/.gitignore"))
        os.unlink(os.path.join(top, "lib/sub/ok.txt"))
        covered, missing = run()
        self.assertIn("lib/ok.txt", covered)
        self.assertNotIn("lib/sub/ok.txt", covered)
        self.assertEqual(missing, {"lib/sub"})

    def test_failed_scan_restores_the_cached_scanner_and_clears_coverage(self):
        from consult import check, components, inprocess

        repo = discover.Repo(self.sample(), self.env)
        scanner = inprocess.load("hygiene")
        files = scanner.files
        components.checks(repo, self.env, check.in_process, check.row)
        self.assertTrue(any("hygiene" in f.read for f in repo.files))
        with mock.patch.object(scanner, "files", side_effect=scanner.Failure("unavailable")) as failed:
            rows = components.checks(repo, self.env, check.in_process, check.row)
            self.assertIs(scanner.files, failed)
            self.assertEqual(failed.call_count, 3)
        self.assertIs(scanner.files, files)
        self.assertEqual([r["status"] for r in rows], ["unknown"] * 3)
        self.assertFalse(any("hygiene" in f.read for f in repo.files))
