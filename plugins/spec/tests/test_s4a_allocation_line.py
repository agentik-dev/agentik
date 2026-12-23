"""Packet s4a-allocation, the line and the reader: `requirements/<key>/allocation.jsonl`, one
JSON object a line, read back or refused with the number of the line that cannot be read.

Each log is a file in a temp git checkout with a temp home and the user's git configuration
switched off; the reader runs in this process.
"""

import json
import os
import time

from tests.test_s2_intake import Checkout, module

DATE = "2026-12-01"
# reasons that are no one line of visible text: a tab, VT, FF, NEL, U+2028, U+2029, ESC, a
# C1 control (CSI), CR and DEL
BROKEN_REASONS = ("a\tb", "a\x0bb", "a\x0cb", "a\x85b", "a b", "a b", "a\x1b[31mred",
                  "a\x9bb", "a\rb", "a\x7fb")


def alloc():
    module()
    from spec import allocation
    return allocation


def line(**fields):
    """A line's bytes by the writer's builder; `fields` replace or drop (None) the defaults."""
    obj = {"format": "agentik.spec-allocation/1", "key": "desk", "id": "R1.1",
           "revision": 1, "date": DATE, "statements": ["counter/3.1"]}
    for name, value in fields.items():
        if value is None:
            obj.pop(name, None)
        else:
            obj[name] = value
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n").encode("utf-8")


class Base(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        self.allocation = alloc()
        self.path = os.path.join(self.req, "desk", "allocation.jsonl")

    def read_back(self, data):
        self.write(self.path, data)
        return self.allocation.read_log(self.path, "desk")

    def refused(self, data, words):
        """The reader's refusal of `data`: a bad_log Refusal naming the path and `words`."""
        self.write(self.path, data)
        with self.assertRaises(self.allocation.Refusal) as caught:
            self.allocation.read_log(self.path, "desk")
        self.assertEqual(caught.exception.code, "bad_log")
        self.assertTrue(caught.exception.message.startswith(self.path + ": "),
                        caught.exception.message)
        self.assertIn(words, caught.exception.message)
        return caught.exception.message


class TheLine(Base):
    def test_the_builder_writes_the_intake_logs_byte_rules(self):
        a = self.allocation
        data = a.line_bytes("desk", "R1.1", 1, DATE, {"statements": ["counter/3.1", "shelf/2.4"],
                                                      "choices": ["counter/7"]})
        self.assertEqual(data, b'{"choices":["counter/7"],"date":"2026-12-01","format":'
                               b'"agentik.spec-allocation/1","id":"R1.1","key":"desk",'
                               b'"revision":1,"statements":["counter/3.1","shelf/2.4"]}\n')
        data = a.line_bytes("desk", "Q1", 2, DATE, {"deferred": "naïve until the kiosk"})
        self.assertIn("naïve".encode("utf-8"), data)
        self.assertTrue(data.endswith(b"}\n") and b" :" not in data and b", " not in data)

    def test_a_line_of_each_target_is_read_back(self):
        targets = ({"statements": ["counter/3.1", "shelf/12.0"]},
                   {"choices": ["counter/7"]},
                   {"statements": ["counter/3.1"], "choices": ["shelf/2"]},
                   {"deferred": "waits for the kiosk"},
                   {"proposal": "P12"})
        data = b"".join(self.allocation.line_bytes("desk", "Q1" if i % 2 else "R1.1", 1, DATE, t)
                        for i, t in enumerate(targets))
        found = self.read_back(data)
        self.assertEqual([self.allocation.target_of(f) for f in found], list(targets))
        self.assertEqual([f["id"] for f in found], ["R1.1", "Q1", "R1.1", "Q1", "R1.1"])

    def test_a_missing_log_and_an_empty_one_read_as_no_lines(self):
        self.assertEqual(self.allocation.read_log(self.path, "desk"), [])
        self.assertEqual(self.read_back(b""), [])

    def test_revisions_may_stay_or_rise(self):
        found = self.read_back(line() + line(id="R1.2") + line(revision=3) + line(revision=3))
        self.assertEqual([f["revision"] for f in found], [1, 1, 3, 3])


class TheRefusals(Base):
    def test_each_line_not_of_the_form_is_refused_by_its_number(self):
        cases = (
            (b"{not json\n", "line 2 is not JSON"),
            (b"[1, 2]\n", "line 2 is no agentik.spec-allocation/1 object"),
            (b'"R1.1"\n', "line 2 is no agentik.spec-allocation/1 object"),
            (line(format=None), "line 2 is no agentik.spec-allocation/1 object"),
            (line(colour="red"), "line 2 has the unknown field `colour`"),
            (line(statements=None), "line 2 has no target"),
            (line(deferred="later"), "line 2 has `deferred` beside `statements`"),
            (line(statements=None, choices=["counter/7"], proposal="P1"),
             "line 2 has `proposal` beside `choices`"),
            (line(statements=None, deferred="later", proposal="P1"),
             "line 2 has `deferred` beside `proposal`"),
            (line(statements=[]), "line 2's `statements` is no list of one or more values"),
            (line(statements="counter/3.1"), "line 2's `statements` is no list"),
            (line(statements=None, choices=[]), "line 2's `choices` is no list"),
            (line(statements=["counter/3.1", "counter/3.1"]),
             "line 2's `statements` holds `counter/3.1` twice"),
            (line(statements=None, choices=["shelf/2", "shelf/2"]),
             "line 2's `choices` holds `shelf/2` twice"),
            (line(statements=None, choices=["counter/3.1"]),
             "line 2's `choices` holds `counter/3.1`, not of the form <repo>/<N>"),
            (line(statements=None, deferred=""), "line 2's `deferred` is not one line"),
            (line(statements=None, deferred="  "), "line 2's `deferred` is not one line"),
            (line(statements=None, deferred="one\ntwo"), "line 2's `deferred` is not one line"),
            (line(statements=None, deferred=3), "line 2's `deferred` is not one line"),
            (line(format="agentik.spec-allocation/2"), "line 2 is of format "
                                                       "`agentik.spec-allocation/2`"),
            (line(key="till"), "line 2 is of key `till`, not `desk`"),
            (line(key=None), "line 2 has no key"),
            (line(date="2026-13-01"), "line 2 has no date"),
            (line(date=None), "line 2 has no date"),
        )
        for data, words in cases:
            with self.subTest(words=words, data=data):
                self.refused(line() + data, words)

    def test_a_reason_with_a_control_or_a_line_separator_is_refused(self):
        for reason in BROKEN_REASONS:
            with self.subTest(reason=reason):
                self.refused(line() + line(statements=None, deferred=reason),
                             "line 2's `deferred` is not one line")
        found = self.read_back(line(statements=None, deferred="naïve until the kiosk"))
        self.assertEqual(found[0]["deferred"], "naïve until the kiosk")

    def test_a_value_not_of_a_statements_form_is_refused(self):
        for value in ("counter/3", "counter/3.", "/3.1", "a b/3.1", "counter/03.1",
                      "counter/3.01", "counter/0.1", "counter", 3):
            with self.subTest(value=value):
                self.refused(line(statements=[value]),
                             "line 1's `statements` holds `%s`, not of the form <repo>/<N.K>"
                             % (value if isinstance(value, str) else json.dumps(value)))

    def test_a_proposal_not_of_the_form_p_n_is_refused(self):
        for value in ("P0", "p1", "P01", "P", 1):
            with self.subTest(value=value):
                self.refused(line(statements=None, proposal=value),
                             "line 1's `proposal` `%s` is not of the form P<n>"
                             % (value if isinstance(value, str) else json.dumps(value)))

    def test_an_id_of_another_kind_is_refused(self):
        for value in ("G1", "N2", "R1", "?1", "P1", "R1.01", "r1.1", 11):
            with self.subTest(value=value):
                self.refused(line(id=value), "line 1's id `%s` is no sentence or quality"
                             % (value if isinstance(value, str) else json.dumps(value)))

    def test_a_revision_not_a_whole_number_from_1_is_refused(self):
        for value in (0, "1", 1.0, True, -1, 1000000000, 10 ** 30):
            with self.subTest(value=value):
                self.refused(line() + line(revision=value),
                             "line 2 has no revision, a whole number from 1 to 999999999")
        self.refused(line() + line(revision=None), "line 2 has no revision")

    def test_a_revision_below_the_line_before_it_is_refused(self):
        self.refused(line(revision=3) + line(revision=2) + line(revision=1),
                     "line 2's revision 2 is below line 1's, 3")

    def test_a_field_twice_in_one_object_is_not_json_of_the_line(self):
        self.refused(line() + line()[:-2] + b',"id":"R1.2"}\n', "line 2 is not JSON")

    def test_a_blank_line_a_last_line_with_no_newline_and_bytes_not_utf8(self):
        self.refused(line() + b"\n" + line(), "line 2 is blank")
        self.refused(line() + b"  \n", "line 2 is blank")
        self.refused(line() + line()[:-1], "line 2 has no newline at its end")
        self.refused(line()[:-1], "line 1 has no newline at its end")
        self.refused(line() + line() + line(statements=None, deferred="caf\xe9")
                     .replace(b"\xc3\xa9", b"\xe9"), "line 3 is not UTF-8")
        self.refused(b"\n", "line 1 is blank")

    def test_a_log_that_is_a_folder_is_refused(self):
        os.makedirs(self.path)
        with self.assertRaises(self.allocation.Refusal) as caught:
            self.allocation.read_log(self.path, "desk")
        self.assertIn("cannot read the allocation log", caught.exception.message)


class TheSpeed(Base):
    def test_a_log_of_100000_lines_is_read_inside_2_s(self):
        a = self.allocation
        chunks = []
        for n in range(100000):
            target = ({"statements": ["counter/%d.1" % (n % 90 + 1), "shelf/4.%d" % (n % 7)]}
                      if n % 3 else {"deferred": "waits for the kiosk"})
            chunks.append(a.line_bytes("desk", "R%d.%d" % (n % 40 + 1, n % 9 + 1),
                                       n // 1000 + 1, DATE, target))
        self.write(self.path, b"".join(chunks))
        started = time.process_time()
        found = a.read_log(self.path, "desk")
        took = time.process_time() - started
        self.assertEqual(len(found), 100000)
        self.assertLess(took, 2.0)
