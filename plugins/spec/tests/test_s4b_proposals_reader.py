"""Packet s4b-raise, the line and the reader (R1, R2): `requirements/<key>/proposals.jsonl`.

A record of each kind and a close of each word are read back; each form the reader refuses is
one Refusal (`bad_log`) that names the path and the line. Every test runs in a temp git checkout
with a temp home.
"""

import json
import os

from tests.test_s2_intake import Checkout, module

DATE = "2026-12-01"
TEXT = "The desk shall record a loan of the item to the member."
NULL = object()  # a field written as null


def props():
    module()
    from spec import proposals
    return proposals


def rec(n, **fields):
    """Record P<n>'s bytes; `fields` replace or drop (None) the defaults."""
    obj = {"format": "agentik.spec-proposal/1", "key": "desk", "id": "P%d" % n,
           "revision": 1, "date": DATE, "kind": "question", "against": ["R1.1"],
           "from": "conversion", "reason": "Two readings hold.", "proposed": TEXT}
    return _line(obj, fields)


def close(n, word, **fields):
    obj = {"format": "agentik.spec-proposal/1", "key": "desk", "id": "P%d" % n,
           "revision": 2, "date": DATE, "closed": word}
    return _line(obj, fields)


def _line(obj, fields):
    for name, value in fields.items():
        if value is None:
            obj.pop(name, None)
        elif value is NULL:
            obj[name] = None
        else:
            obj[name] = value
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n").encode("utf-8")


class Base(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        self.p = props()
        self.path = os.path.join(self.req, "desk", "proposals.jsonl")

    def read_back(self, data):
        self.write(self.path, data)
        return self.p.read_log(self.path, "desk")

    def refused(self, data, words):
        self.write(self.path, data)
        with self.assertRaises(self.p.Refusal) as caught:
            self.p.read_log(self.path, "desk")
        self.assertEqual(caught.exception.code, "bad_log")
        self.assertTrue(caught.exception.message.startswith(self.path + ": "),
                        caught.exception.message)
        self.assertIn(words, caught.exception.message)
        self.assertEqual(caught.exception.message.count("\n"), 0)


class TheLine(Base):
    def test_a_record_of_each_kind_and_a_close_of_each_word_are_read_back(self):
        kinds = self.p.KINDS
        data = b"".join(rec(i + 1, kind=k, against=[] if k in ("uncovered", "remark") else
                            ["R1.%d" % (i + 1)], proposed=NULL if k == "remark" else TEXT)
                        for i, k in enumerate(kinds))
        data += close(1, "taken", **{"as": "R1.1"}) + close(2, "answered", text="Yes, a week.")
        data += close(3, "declined", text="The code comes back.") + close(4, "removed")
        lines = self.read_back(data)
        self.assertEqual([x.get("kind") for x in lines[:5]], list(kinds))
        self.assertEqual([x.get("closed") for x in lines[5:]],
                         ["taken", "answered", "declined", "removed"])
        found = self.p.proposals_of(lines)
        self.assertEqual(list(found), ["P1", "P2", "P3", "P4", "P5"])
        self.assertEqual(found["P1"].close["as"], "R1.1")
        self.assertEqual(found["P3"].close["text"], "The code comes back.")
        self.assertIsNone(found["P5"].close)
        self.assertEqual(found["P5"].record["kind"], "remark")
        self.assertEqual(self.p.record_bytes("desk", "P1", 1, DATE, "question", ["R1.1"],
                                             "conversion", "Two readings hold.", TEXT), rec(1))
        self.assertEqual(self.p.close_bytes("desk", "P1", 2, DATE, "taken", as_="R1.1"),
                         close(1, "taken", **{"as": "R1.1"}))

    def test_a_close_with_no_as_or_text_and_a_missing_log(self):
        self.assertEqual(len(self.read_back(rec(1) + close(1, "taken"))), 2)
        self.assertEqual(len(self.read_back(rec(1) + close(1, "answered"))), 2)
        os.remove(self.path)
        self.assertEqual(self.p.read_log(self.path, "desk"), [])
        self.write(self.path, b"")
        self.assertEqual(self.p.read_log(self.path, "desk"), [])


class TheRefusals(Base):
    def test_each_form_the_reader_refuses_names_its_line(self):
        cases = (
            (b"{not json\n", "line 2 is not JSON"),
            (rec(2, extra=1), "line 2 has the unknown field `extra`"),
            (rec(2, closed="taken"), "line 2 holds both `kind` and `closed`"),
            (rec(2, kind="wish"), "line 2's kind `wish` is none of"),
            (close(1, "accepted"), "line 2's close `accepted` is none of"),
            (close(1, "declined", **{"as": "R1.1"}), "line 2 has `as` with `declined`"),
            (close(1, "taken", text="yes"), "line 2 has `text` with `taken`"),
            (rec(2, against="R1.1"), "line 2's `against` is no list"),
            (rec(2, against=["R1"]), "line 2's `against` holds `R1`, no sentence or quality"),
            (rec(2, against=["R1.1", "R1.1"]), "line 2's `against` holds `R1.1` twice"),
            (rec(2, proposed=3), "line 2's `proposed` is neither"),
            (rec(2, **{"from": ""}), "line 2's `from` is not one line"),
            (rec(2, reason=" "), "line 2's `reason` is not one line"),
            (rec(2, reason="one\ntwo"), "line 2's `reason` is not one line"),
            (rec(2, id="P0"), "line 2's id `P0` is not of the form P<n>"),
            (rec(2, id="p2"), "line 2's id `p2` is not of the form P<n>"),
            (rec(2, id="P02"), "line 2's id `P02` is not of the form P<n>"),
            (rec(3), "line 2's record is P3, and the next record is P2"),
            (rec(1), "line 2's record is P1, and the next record is P2"),
            (close(4, "taken"), "line 2 closes P4, which no record of the log raised"),
            (rec(2, format="agentik.spec-proposal/2"), "line 2 is of format"),
            (rec(2, key="till"), "line 2 is of key `till`, not `desk`"),
            (rec(2, revision=0), "line 2 has no revision"),
            (rec(2, date="2026-02-30"), "line 2 has no date"),
            (rec(2, against=None), "line 2's record has no `against`"),
            (rec(2, kind=None, closed=None), "line 2 is neither a record"),
            (close(1, "taken", reason="x"), "line 2's close holds `reason`"),
            (rec(2, text="x"), "line 2's record holds `text`"),
            (b"\n", "line 2 is blank"),
            (rec(2)[:-1], "line 2 has no newline at its end"),
            (b"\xff\n", "line 2 is not UTF-8"),
            (b'{"format":"agentik.spec-proposal/1","format":"x"}\n', "line 2 is not JSON"),
        )
        for data, words in cases:
            with self.subTest(words=words):
                self.refused(rec(1) + data, words)

    def test_the_first_record_p2_a_close_of_p4_in_three_and_a_second_close(self):
        self.refused(rec(2), "line 1's record is P2, and the next record is P1")
        three = rec(1) + rec(2) + rec(3)
        self.refused(three + close(4, "taken"), "line 4 closes P4, which no record")
        self.refused(three + close(1, "taken") + close(1, "declined"),
                     "line 5 closes P1, closed at line 4")
        self.refused(rec(1, revision=2) + rec(2, revision=1),
                     "line 2's revision 1 is below line 1's, 2")
