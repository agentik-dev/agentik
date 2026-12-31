"""agentik_runner.claude_args: the reader of claude's command-line arguments.

Pure functions over lists of strings; nothing here touches the filesystem or a process.
"""

import unittest

from agentik_runner import claude_args as ca


def scan(args):
    return list(ca._scan(args))


class Scan(unittest.TestCase):
    def test_end_of_options_closes_list_and_preserves_literal_words(self):
        args = ["--tools", "A", "--", "-p", "--model", "hello"]
        self.assertEqual(ca.options(args), args[:3])
        self.assertIsNone(ca.prompt_gap(args))
        self.assertFalse(ca.prints(args))
        self.assertEqual(scan(["--", "hello"])[-1], ("hello", "word", None))

    def test_required_option_value_can_be_two_dashes(self):
        self.assertTrue(ca.prints(["--append-system-prompt", "--", "-p"]))

    def test_a_bare_option_takes_nothing(self):
        self.assertEqual(scan(["--verbose", "hi"]),
                         [("--verbose", "option", "--verbose"), ("hi", "word", None)])

    def test_a_valued_option_takes_one_value(self):
        self.assertEqual(scan(["--model", "x", "hi"]),
                         [("--model", "option", "--model"), ("x", "value", "--model"),
                          ("hi", "word", None)])

    def test_an_option_with_its_value_joined_takes_nothing_more(self):
        self.assertEqual(scan(["--model=x", "hi"]),
                         [("--model=x", "option", "--model"), ("hi", "word", None)])

    def test_a_list_written_apart_reads_more(self):
        self.assertEqual(scan(["--tools", "A", "B", "--verbose"]),
                         [("--tools", "option", "--tools"), ("A", "value", "--tools"),
                          ("B", "more", "--tools"), ("--verbose", "option", "--verbose")])

    def test_a_word_has_no_option_and_non_strings_are_read_as_text(self):
        self.assertEqual(scan(["hi", 3]), [("hi", "word", None), ("3", "word", None)])

    def test_an_option_off_the_allowlist_takes_a_value(self):
        self.assertEqual(scan(["--other", "v"]),
                         [("--other", "option", "--other"), ("v", "value", "--other")])


class PromptGap(unittest.TestCase):
    def test_a_word_is_a_prompt(self):
        self.assertIsNone(ca.prompt_gap(["--model", "x", "go"]))

    def test_none_gives_empty(self):
        self.assertEqual(ca.prompt_gap([]), "")
        self.assertEqual(ca.prompt_gap(["--model", "x"]), "")

    def test_a_list_open_names_its_option(self):
        self.assertEqual(ca.prompt_gap(["--add-dir", "a", "b"]), "--add-dir")
        self.assertEqual(ca.prompt_gap(["--tools", "A"]), "")


class Options(unittest.TestCase):
    def test_words_go_and_options_with_their_values_stay(self):
        self.assertEqual(ca.options(["--model", "x", "go", "--tools", "A", "B", "--verbose"]),
                         ["--model", "x", "--tools", "A", "B", "--verbose"])
        self.assertEqual(ca.options(["go"]), [])


class Prints(unittest.TestCase):
    def test_prefix_is_not_a_print_switch(self):
        for word in ("-profile", "-pfoo", "-cpfoo"):
            with self.subTest(word=word):
                self.assertFalse(ca.prints([word]))

    def test_print_mode_is_read(self):
        for args in (["--print"], ["-p"], ["-cp"], ["-ccp"], ["--verbose", "-p"]):
            with self.subTest(args=args):
                self.assertTrue(ca.prints(args))

    def test_a_value_of_an_allowed_option_is_not_read(self):
        self.assertFalse(ca.prints(["--append-system-prompt", "-p"]))
        self.assertFalse(ca.prints(["--model", "--print"]))

    def test_nothing_after_the_double_dash_is_read(self):
        self.assertFalse(ca.prints(["--", "-p"]))

    def test_after_an_unlisted_option_the_next_is_read(self):
        self.assertTrue(ca.prints(["--unlisted", "-p"]))

    def test_words_and_none(self):
        self.assertFalse(ca.prints([]))
        self.assertFalse(ca.prints(["-c", "print me", "-x"]))


class LongLoop(unittest.TestCase):
    def test_last_word_must_be_positional(self):
        self.assertIsNone(ca.long_loop(["--tools", "A", "/loop 2h"]))
        self.assertEqual(ca.long_loop(["--tools", "A", "--", "/loop 2h"]), 120)

    def test_two_hours_reads_120(self):
        self.assertEqual(ca.long_loop(["--verbose", "/loop 2h check the queue"]), 120)

    def test_thirty_minutes_is_short(self):
        self.assertIsNone(ca.long_loop(["/loop 30m check"]))

    def test_every_90m_reads_90(self):
        self.assertEqual(ca.long_loop(["/loop check the queue every 90m"]), 90)
        self.assertEqual(ca.long_loop(["/loop 1d x"]), 1440)

    def test_an_option_last_or_no_loop_is_none(self):
        self.assertIsNone(ca.long_loop(["/loop 2h x", "--verbose"]))
        self.assertIsNone(ca.long_loop([]))
        self.assertIsNone(ca.long_loop(["do it every 2h"]))


class Lists(unittest.TestCase):
    def test_the_lists_agree(self):
        self.assertFalse(ca.ALLOWED & set(ca.FORBIDDEN))
        self.assertLessEqual(ca._BARE | ca._LISTS, ca.ALLOWED)
        self.assertTrue(ca._COMPACT.search("go /compact now"))
        self.assertFalse(ca._COMPACT.search("a/compact/path"))


if __name__ == "__main__":
    unittest.main()
