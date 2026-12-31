"""ux7 (the UX review of 2026-12-03): a pushed row's `next:` names the verb that closes it,
and an owed box by its text. Every home, repo and row is made here under the temp folder,
with made-up names."""

from tests.test_rw2b_close import Depot

# R3: main's keys at the pin, 002fda3, written out rather than read from the module.
MAIN_KEYS = ("row", "repo", "level", "from", "depends_on", "waits", "state", "stale", "branch",
             "worktree", "tip", "dirty", "past", "record", "head", "gate", "ruling", "owed",
             "next", "cut", "asks", "statements")


class Next(Depot):

    def line(self, name):
        code, out, _ = self.rows()
        self.assertEqual(code, 0, out)
        return next(line for line in out.splitlines() if line.startswith(name + "  "))

    def test_r1_every_box_ticked_names_the_close(self):
        self.pushed("p1-crate", owed=("- [x] the install", "- [x] the line"))
        got = self.view()["p1-crate"]
        self.assertEqual(got["state"], "pushed")
        self.assertEqual(got["next"], {"text": "agentik decisions rows close p1-crate",
                                       "command": None})
        self.assertTrue(self.line("p1-crate").endswith(
            "  next: agentik decisions rows close p1-crate"), self.line("p1-crate"))

    def test_r1_no_owed_section_names_the_close(self):
        self.pushed("p2-crate", owed=())
        self.assertEqual(self.view()["p2-crate"]["next"]["text"],
                         "agentik decisions rows close p2-crate")

    def test_r2_one_open_box(self):
        self.pushed("p3-crate", owed=("- [x] the push", "- [ ] the install once it lands"))
        got = self.view()["p3-crate"]
        self.assertEqual((got["owed"], got["next"]["text"]),
                         (1, "owed: the install once it lands"))
        self.assertTrue(self.line("p3-crate").endswith(
            "  next: owed: the install once it lands"), self.line("p3-crate"))

    def test_r2_three_open_boxes(self):
        self.pushed("p4-crate", owed=("- [x] the push", "- [ ] the install",
                                      "- [ ] the line in the done file", "- [ ] the note"))
        got = self.view()["p4-crate"]
        self.assertEqual((got["owed"], got["next"]["text"]), (3, "owed: the install (+2)"))
        self.assertTrue(self.line("p4-crate").endswith("  next: owed: the install (+2)"),
                        self.line("p4-crate"))

    def test_r2_a_long_box_is_cut(self):
        box = "the install of " + "a very long thing " * 10
        self.pushed("p5-crate", owed=("- [ ] " + box, "- [ ] the line"))
        text = self.view()["p5-crate"]["next"]["text"]
        self.assertTrue(text.startswith("owed: the install of a very long thing"), text)
        self.assertTrue(text.endswith("... (+1)"), text)
        self.assertEqual(len(text), len("owed: ") + 60 + len(" (+1)"))

    def test_r3_a_row_keeps_mains_keys(self):
        self.pushed("p6-crate", owed=("- [ ] the install",))
        self.crate("p7-crate")
        for got in self.view().values():
            self.assertEqual(tuple(got), MAIN_KEYS)
            self.assertEqual(tuple(got["next"]), ("text", "command"))
            self.assertIsInstance(got["owed"], int)
