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
                         [(".", "ok"), ("lib/sub", "fail"), ("lib", "ok")])
        self.assertIn("lib/sub/bad.txt: lan", rows[1]["detail"])
        self.assertTrue({"root.txt", "lib/ok.txt", "lib/sub/bad.txt"} <= coverage)
        write(top, {"lib/sub/bad.txt": "clean"})
        self.assertEqual(self.scoped(top)[0], 0)
        self.assertEqual(self.check_json(top)[0].returncode, 1)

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
            self.assertEqual([r["status"] for r in rows], ["unknown", "fail"])
            self.assertIn("lib/example", rows[-1]["detail"])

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
