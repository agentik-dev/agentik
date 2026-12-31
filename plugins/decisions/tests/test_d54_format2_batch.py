"""d54 (design/packets/d54-format2-batch.md): `ask` on a format-2 ledger, its acceptance
part, `accept --except`, and the three skills. The fixture is d48's and d53's: a temp git
repo made by `git init` and `init --format 2`, the design's ADRs as drafts, ADRs 3 and 5
accepted where 9 and 11 remove their statements, and one open question written by `new`.
The project is the made-up print daemon `spoold`. Rows r1 to r6 are the packet's."""

import hashlib
import io
import json
import os
import shutil
import subprocess
from unittest import mock

from decisions import adrlog, common, format2_ask, questions, selector
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import make
from tests.test_d48_format2_writes import ADR3, ADR5, ADR9, ADR10, PROSE_ADR3, PROSE_ADR5, Base
from tests.test_d53_format2_questions import new_argv

DESIGN = {3: ADR3, 5: ADR5, 9: ADR9, 10: ADR10}
RETIRES_7 = make(13, ["- 13.1 `spoold` MUST log each refusal to `refused.log`.",
                      "- retires 7.1"], status="proposed", title="Refusals logged")


def many(number, count, first=1):
    return make(number, ["- %d.%d `spoold` MUST serve `job%d`." % (number, k, k)
                         for k in range(first, first + count)],
                status="proposed", area="Queue", title="Jobs %d" % number)


class Ask(Base):

    def made(self, drafts=DESIGN, accept=(3, 5), question=True):
        repo = self.repo(drafts=drafts)
        for number in accept:
            self.ok("accept", str(number), "--source", "s")
        self.ledger = os.path.join(repo, "DECISIONS.md")
        self.asked = os.path.join(repo, "OPEN-QUESTIONS.md")
        if question:
            self.ok(*new_argv())
        return repo

    def ask(self, *argv):
        code, out, err = self.run_cli("ask", *argv)
        self.assertEqual(code, 0, out + err)
        calls = json.loads(out)
        return [q for call in calls for q in call["questions"]], err

    def block(self, number):
        return next(b for b in questions.parse(self.read(self.asked)).blocks
                    if b.number == number)


class R1(Ask):

    def test_r1_format1_ask_is_format1s(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(repo)
        self.ok("init")
        self.ok(*new_argv())
        self.asked = os.path.join(repo, "OPEN-QUESTIONS.md")
        with mock.patch.object(format2_ask, "ready", side_effect=AssertionError("format 2")):
            asked, err = self.ask()
        self.assertEqual(asked, [selector.question_of(self.block(1))])
        self.assertNotIn("draft", err)

    def test_r1_asks_the_open_question_and_writes_no_ledger(self):
        self.made(drafts={}, accept=())
        before = self.read(self.ledger)
        asked, _err = self.ask()
        self.assertEqual(asked, [selector.question_of(self.block(1))])
        self.assertEqual(self.read(self.ledger), before)

    def test_r1_typed_block_is_skipped_with_format1_warning(self):
        self.made(drafts={}, accept=())
        text = self.read(self.asked)
        label = "**%s**" % questions.LABELS[1]
        self.write(self.asked, text.replace(label, "An owner's line.\n\n" + label, 1))
        before = snapshot(os.path.dirname(self.ledger))
        asked, err = self.ask()
        self.assertEqual(asked, [])
        self.assertIn("ask: question 1 holds lines typed since it was written; run agentik "
                      "decisions answer 1 --other for it first; not asked", err)
        self.assertEqual(snapshot(os.path.dirname(self.ledger)), before)

    def test_r1_render_and_base_line_go_to_the_question_file_alone(self):
        self.made(drafts={}, accept=())
        ledger = self.read(self.ledger)
        old = self.block(1)
        reworded = old.text.replace("to any peer", "to every peer")
        self.assertNotEqual(reworded, old.text)
        with mock.patch.object(selector, "render", return_value=(reworded + "\n", None)):
            asked, _err = self.ask()
        now = self.block(1)
        self.assertIn("to every peer", now.text)
        tag = selector.render_tag(os.path.dirname(self.asked),  # s4e R1, r1 N4: its mark
                                  selector.renderer_version(selector.renderer()))
        self.assertTrue(questions.is_rendered(now, tag))
        self.assertEqual(asked, [selector.question_of(now)])
        self.assertEqual(self.read(self.ledger), ledger)

    def test_r1_rendered_write_fails_exits_2(self):
        repo = self.made(drafts={}, accept=())
        old = self.block(1)
        reworded = old.text.replace("to any peer", "to every peer")
        before = snapshot(repo)

        def failing(src, dst):
            raise OSError(28, "No space left on device")
        with mock.patch.object(selector, "render", return_value=(reworded + "\n", None)), \
                mock.patch.object(common.os, "replace", failing):
            code, out, err = self.run_cli("ask")
        self.assertEqual(code, 2, out + err)
        self.assertIn("OPEN-QUESTIONS.md: unwritable:", " ".join((out + err).split()))
        self.assertEqual(snapshot(repo), before)


class R2(Ask):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_no_draft_ready_no_question",)

    def test_ready_folds_once_and_leaves_a_rejected_draft_out(self):
        self.made({3: PROSE_ADR3, 4: "bad draft", 5: PROSE_ADR5}, accept=(), question=False)
        err = io.StringIO()
        with mock.patch.object(adrlog, "fold", wraps=adrlog.fold) as fold:
            batch = format2_ask.ready(self.ledger, [3, 4, 5], err)
        fold.assert_called_once()
        self.assertIn("draft ADR 4 is not asked", err.getvalue())
        self.assertEqual([item[0] for item in batch.items], [3, 5])
        self.assertEqual(batch.before.events, [])
        rebuilt = adrlog.State(batch.after.adrs, batch.after.events)
        self.assertEqual(batch.after.logged, rebuilt.logged)
        self.assertEqual(batch.after.superseded_by, rebuilt.superseded_by)

    def preview_head(self, *numbers):
        out = self.ok("accept", *map(str, numbers), "--preview")
        lines = out.splitlines(keepends=True)
        stop = next(i for i, line in enumerate(lines) if line.startswith("--- "))
        return "".join(lines[:stop])

    def test_r2_no_draft_ready_no_question(self):
        self.made(drafts={3: PROSE_ADR3}, accept=(3,))
        asked, err = self.ask()
        self.assertEqual([q["header"] for q in asked], ["Decision 4"])
        self.assertNotIn("draft", err)

S111 = "`spoold` MUST hold no more than `max_jobs` queued jobs."
ADR14 = make(14, ["- 14.1 `spoold` MUST refuse a job past `max_jobs`.",
                  "- 14.2 %s (rewords 5.1)" % S111], status="proposed", area="Queue",
             title="Queue bound kept")


class R3(Ask):

    def drafts(self):
        place = os.path.join(self.decisions, "proposed")
        return {n: self.read(os.path.join(place, n)) for n in sorted(os.listdir(place))}

    def again(self):
        os.chdir(self.tmp)
        shutil.rmtree(os.path.join(self.tmp, "spoold"))
        return self.made()


SKILLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugin",
                      "skills")
# The sha256 of each skill's front matter at the pin, its first 16 hex digits: R4 to R6
# leave it byte-identical.
FRONT = {"ask": "f398be4236f8bc22", "decisions": "93e5ef521c1f47b3",
         "instruct": "3f9736263d35cdc3"}


def skill(name):
    with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8", newline="") as handle:
        return handle.read()


class Skills(Base):

    def flat(self, name):
        return " ".join(skill(name).split())

    def test_r4_ask_skill(self):
        text = self.flat("ask")
        for needed in ("opens with `format: 2`",
                       "`agentik-decisions answer N (--pick LABEL | --other TEXT) --source S "
                       "[--area A | --no-entry]`",
                       "`agentik-decisions accept N... --source S`",
                       "less each ADR the owner named",
                       "so the commit holds that file alone",
                       "an answer to a question with no draft N, `--other` included, names "
                       "`--area A` or `--no-entry`",
                       "the `Recorded:` lines", "`Accept all but`", "`Discuss first` records "
                       "nothing", "is not asked again in this one"):
            self.assertIn(needed, text, needed)

    def test_r5_decisions_skill(self):
        text = self.flat("decisions")
        for needed in ("is a live view: `agentik-decisions render` generates `DECISIONS.md`",
                       "`agentik-decisions propose --title T --area A`", "`agentik-decisions "
                       "log N`", "`show N --full`", "cited as `ADR N`",
                       "`agentik-decisions accept N... --source S`"):
            self.assertIn(needed, text, needed)

    def test_r6_instruct_skill(self):
        text = self.flat("instruct")
        for needed in ("Classify the owner's word, on a format-2 ledger",
                       "A precise standing rule becomes a draft ADR",
                       "is a soft remark. Read the preferences once",
                       "`agentik decisions accept N --preview`",
                       "`agentik decisions accept N --source S`"):
            self.assertIn(needed, text, needed)
        self.assertLess(text.index("0. **Classify"), text.index("1. **One session"))

    def test_r6_front_matter_unchanged(self):
        for name, digest in FRONT.items():
            text = skill(name)
            front = text[:text.index("\n---\n", 4) + 5]
            with self.subTest(skill=name):
                self.assertEqual(hashlib.sha256(front.encode()).hexdigest()[:16], digest)
