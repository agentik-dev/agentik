"""Proposed tree checks use inert path lists. No Git process or repository is needed."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import settle  # noqa: E402


class Directories(unittest.TestCase):
    def test_explicit_and_inferred_children_agree_at_root_and_below(self):
        for prefix in ("", "library/item/"):
            for names, leaves in (
                (["HEAD", "objects/", "refs/"], ["HEAD", "objects/a/b", "refs/c"]),
                (["head", "commonDIR"], ["head", "commonDIR"]),
            ):
                for paths in (names, leaves):
                    self.assertEqual(settle.git_directories(prefix + p for p in paths),
                                     [prefix.rstrip("/") or "."])

    def test_fold_every_component_and_report_a_stable_original_spelling(self):
        paths = ["B/Café/HEAD", "b/Cafe\u0301/objectſ/x", "B/CAFÉ/refS/y",
                 "b/café/head", "A/HEAD", "a/commondir"]
        for order in (paths, reversed(paths)):
            self.assertEqual(settle.git_directories(order), ["A", "B/Café"])

    def test_deep_names_do_not_require_refolding_each_prefix(self):
        parts = ["objects"] * 512
        with patch.object(settle, "fold", wraps=settle.fold) as folded:
            self.assertEqual(settle.git_directories(["/".join(parts)]), [])
        self.assertLessEqual(sum(len(call.args[0]) for call in folded.call_args_list),
                             2 * len("/".join(parts)))

    def test_shared_head_prefix_is_not_compared_at_every_depth(self):
        class Counted(str):
            def __lt__(self, other):
                nonlocal comparisons
                comparisons += 1
                return super().__lt__(other)

        for depth in (128, 256):
            leaves = [Counted("HEAD/" * depth + suffix) for suffix in "ab"]
            directories = [Counted("HEAD/" * i + "HEAD") for i in range(depth)]
            for paths in (leaves, leaves + directories):
                for reverse in (False, True):
                    with self.subTest(depth=depth, paths=len(paths), reverse=reverse):
                        comparisons = 0
                        order = reversed(paths) if reverse else iter(paths)
                        self.assertEqual(settle.git_directories(order), [])
                        self.assertLessEqual(comparisons, 4 * len(paths))

    def test_unrelated_paths_need_no_ordering(self):
        class Unordered(str):
            def __lt__(self, other):
                raise AssertionError("ordering a path without any layout names")

        paths = [Unordered("docs/intro"), Unordered("docs/guide"), "a/commondir", "A/HEAD"]
        self.assertEqual(settle.git_directories(paths), ["A"])

    def test_only_immediate_siblings_in_the_same_parent_count(self):
        paths = ["HEAD", "refs/a", "else/objects/b", "docs/HEAD", "docs/refs.md",
                 "docs/commondir.", "docs/sub/commondir", "x/HEAD.md", "x/commondir",
                 "refs/objects/a", "docs/objects /a", "unrelated"]
        self.assertEqual(settle.git_directories(paths), [])


class Snapshots(unittest.TestCase):
    result = "d" * 40

    def screen(self, tip, *, previous=(), main=(), merge=None, status=0):
        trees = {"main": main, "tip": tip, "previous": previous, self.result: merge}
        listed = []

        def git(_repo, args, _env, **kwargs):
            cmd = args[0]
            if cmd == "ls-tree":
                listed.append(args[-1])
                return 0, b"".join(
                    (("040000 tree " if p.endswith("/") else "100644 blob ")
                     + "f" * 40 + "\t" + p.rstrip("/") + "\0").encode()
                    for p in trees[args[-1]])
            if cmd == "merge-tree":
                return status, self.result.encode()
            if cmd == "rev-parse":
                return 0, {"refs/heads/main^{commit}": b"main",
                           "refs/heads/side^{commit}": b"tip",
                           "tip^{tree}": b"a" * 40}.get(args[-1], b"")
            if cmd == "rev-list":
                return 0, b"tip previous\nprevious main" if previous else b"tip main"
            if cmd == "merge-base":
                return 0, b"main" if merge is None else b"base"
            if cmd in ("config", "hash-object", "diff-tree", "check-attr"):
                return 0, b""
            raise AssertionError(args)

        with patch.object(settle, "run_git", git):
            v = settle.screen(".", "side", env={})
        self.assertIsNone(v.error)
        self.assertEqual(listed.count(self.result), int(merge is not None and status in (0, 1)))
        self.assertEqual(listed.count("tip"), 1)
        self.assertLessEqual(listed.count("previous"), 2 if previous else 0)
        return v

    def test_tip_and_intermediate_tree_each_report_their_own_directory(self):
        v = self.screen(["HEAD", "objects/k", "refs/k"], previous=["x/HEAD", "x/commondir"])
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertIsNone(v.tree)
        self.assertEqual([(r.reason, r.path) for r in v.refusals],
                         [("nested-git", "."), ("nested-git", "x")])
        self.assertIn("previous", v.refusals[1].detail)

    def test_explicit_empty_directories_in_the_listing(self):
        v = self.screen(["d/HEAD", "d/objects/", "d/refs/"])
        self.assertEqual([(r.reason, r.path) for r in v.refusals], [("nested-git", "d")])

    def test_merge_alone_completes_the_layout_even_on_conflict(self):
        main, tip = ["Lib/HEAD"], ["lib/objects/k", "lib/refs/k"]
        for status in (0, 1):
            v = self.screen(tip, main=main, merge=main + tip, status=status)
            self.assertEqual(v.code, settle.EXIT_REFUSED)
            self.assertIsNone(v.tree)
            self.assertEqual([(r.reason, r.path) for r in v.refusals], [("nested-git", "Lib")])
            self.assertIn("merge", v.refusals[0].detail)

    def test_never_combine_trees_or_assume_a_merge_is_a_union(self):
        v = self.screen(["x/HEAD"], previous=["x/commondir"], main=["x/commondir"],
                        merge=["x/commondir"])
        self.assertEqual((v.code, v.refusals, v.tree), (settle.EXIT_OK, (), self.result))

    def test_clean_conflict_tree_keeps_its_verdict(self):
        v = self.screen(["x/HEAD"], main=["x/refs/k"], merge=["x/HEAD", "x/refs/k"], status=1)
        self.assertEqual((v.code, v.refusals, v.tree), (settle.EXIT_OK, (), self.result))

    def test_missing_result_alone_still_refuses(self):
        v = self.screen(["notes"], merge=[], status=2)
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertEqual([r.reason for r in v.refusals], ["merge"])
        self.assertIsNone(v.tree)

    def test_missing_result_preserves_merge_refusal_and_checks_the_tip(self):
        v = self.screen(["x/HEAD", "x/commondir"], merge=[], status=2)
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertEqual([r.reason for r in v.refusals], ["merge", "nested-git"])
        self.assertIsNone(v.tree)


if __name__ == "__main__":
    unittest.main()
