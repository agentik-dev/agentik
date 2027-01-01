"""Packet c2-gaps, the acceptance rows 1 to 7: each test names its row by the word its `-k`
selects (agents_md, references, verbs, sizes, unread, riders, readonly).

The fixtures are temp repos and a temp home with made-up names, built on c1's `Base`: the two
tools' commands are stubs on a temp PATH, and a suite tool's `describe --json` is served by a
stub that prints the output `tests/fixtures/recorded.json` holds, recorded from a real run of
the installed tool. No test runs an installed tool or reads the real home folder.
"""

import json
import os
import sys
import unittest
from unittest import mock

from tests.test_c1_check import CLEAN, RECORDED, STUB, Base, Readonly, rows_of, write
from consult import discover, gaps, table  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

WORD = table.LEDGER_TOOL[len("agentik-"):]
# c1's stub, which also counts its describe runs in the file CONSULT_DESCRIBED names
COUNTING = STUB.replace("a = sys.argv[1:]\n", "a = sys.argv[1:]\nif a[:1] == ['describe']:\n"
                        "    open(os.environ['CONSULT_DESCRIBED'], 'a').write('1\\n')\n")
# a suite command's describe, made up: two verbs of its own, `update` among them
SUITE = json.dumps({"schema": "agentik.describe/1", "ok": True, "tool": "harness",
                    "verbs": [{"name": "update", "top": True}, {"name": "records", "top": True}]})


def with_top(text, allow=False):
    """CLEAN with its top instruction file's text replaced by `text`."""
    files = dict(CLEAN, **{"CLAUDE.md": text})
    if allow:
        files[".hygiene-allow"] += "CLAUDE.md: sibling  # names the ledger tool\n"
    return files


def consult(got, status=None):
    return [(r["status"], r["detail"]) for r in rows_of(got, "consult")
            if status is None or r["status"] == status]


def sized(n, head="# Big\n"):
    """A text of exactly `n` bytes."""
    return head + "a" * (n - len(head) - 1) + "\n"


def notes(got):
    return [(r["file"], r["detail"]) for r in got["checks"] if r["status"] == "note"]


class AgentsMd(Base):
    def test_agents_md_at_the_ceiling_adds_no_row(self):
        files = dict(CLEAN, **{"AGENTS.md": sized(3000), "sub/AGENTS.md": sized(3000)})
        top = self.repo(files=files)
        p, got = self.check_json(top)
        self.assertEqual(rows_of(got, "consult"), [])
        self.assertEqual(notes(got), [])
        self.assertEqual(p.returncode, 0, got["checks"])

    def test_agents_md_over_the_ceiling_fails_at_the_top_and_nested(self):
        files = dict(CLEAN, **{"AGENTS.md": sized(3001), "sub/AGENTS.md": sized(3001)})
        top = self.repo(files=files)
        p, got = self.check_json(top)
        found = [(r["file"], r["status"], r["detail"]) for r in rows_of(got, "consult")]
        detail = "AGENTS.md is 3,001 B, over 3,000 B by 1 B"
        self.assertEqual(found, [("AGENTS.md", "fail", detail), ("sub/AGENTS.md", "fail", detail)])
        self.assertEqual(notes(got), [])
        self.assertEqual(p.returncode, 1)
        text = self.run_tool("check", top)
        self.assertEqual(text.returncode, 1)
        self.assertIn(detail, text.stdout)

    def test_agents_md_a_companion_with_the_block_markers_is_counted_too(self):
        body = "# Agents\n\n%s\nx\n<!-- END GENERATED: %s -->\n" % (table.BLOCK_MARK,
                                                                     table.LEDGER_FOLDER)
        files = dict(CLEAN, **{"AGENTS.md": sized(3500, head=body)})
        top = self.repo(files=files)
        p, got = self.check_json(top)
        self.assertEqual([r["detail"] for r in rows_of(got, "consult")],
                         ["AGENTS.md is 3,500 B, over 3,000 B by 500 B"])
        self.assertTrue(rows_of(got, "render-check"))
        self.assertEqual(p.returncode, 1)


class Sizes(Base):
    def test_sizes_bytes_and_tokens_per_file_and_the_kinds_totals(self):
        files = dict(CLEAN, **{"CLAUDE.md": sized(4001), "design/a.md": "# A\n"})
        top = self.repo(files=files)
        p, got = self.check_json(top)
        by_file = {f["file"]: f for f in got["files"]}
        self.assertEqual((by_file["CLAUDE.md"]["bytes"], by_file["CLAUDE.md"]["tokens"]),
                         (4001, 1001))
        self.assertIn("consult", by_file["CLAUDE.md"]["checkers"])
        self.assertEqual((by_file["design/a.md"]["bytes"], by_file["design/a.md"]["tokens"]),
                         (None, None))
        self.assertEqual(by_file["README.md"]["bytes"], None)
        loaded = ["CLAUDE.md", "plugin/skills/paint/SKILL.md", "plugin/commands/paint.md"]
        size = sum(by_file[f]["bytes"] for f in loaded)
        count = sum(by_file[f]["tokens"] for f in loaded)
        self.assertEqual(count, sum(gaps.tokens(len(files[f].encode())) for f in loaded))
        text = self.run_tool("check", top)
        last = text.stdout.splitlines()[-1]
        self.assertIn("; {:,} B, ~{:,} tokens in claude-md, skill, command)".format(size, count),
                      last)
        self.assertEqual(text.returncode, p.returncode)

    def test_sizes_a_symlinked_agents_md_is_counted_once(self):
        # N9: a file is counted once by its real path, and R2 judges it once
        top = self.repo(files=dict(CLEAN, **{"CLAUDE.md": sized(3001)}))
        before = self.run_tool("check", top).stdout.splitlines()[-1]
        os.symlink("CLAUDE.md", os.path.join(top, "AGENTS.md"))
        os.makedirs(os.path.join(top, "sub"))
        os.symlink("../CLAUDE.md", os.path.join(top, "sub", "AGENTS.md"))
        p, got = self.check_json(top)
        self.assertEqual(consult(got, "fail"), [
            ("fail", "AGENTS.md is 3,001 B, over 3,000 B by 1 B")])
        after = self.run_tool("check", top).stdout.splitlines()[-1]
        self.assertEqual(before.split("; ")[1], after.split("; ")[1])
        self.assertIn("tokens in claude-md, skill, command)", after)
        self.assertEqual(p.returncode, 1)

    def test_sizes_the_estimate_is_a_named_constant(self):
        self.assertEqual(gaps.BYTES_PER_TOKEN, 4)
        self.assertEqual([gaps.tokens(n) for n in (0, 1, 4, 5, 4001)], [0, 1, 1, 2, 1001])


class Unread(Base):
    def test_unread_kinds_lose_their_note_and_are_counted(self):
        files = dict(CLEAN, **{"sub/CLAUDE.md": "# Sub\n", "CLAUDE.local.md": "# Mine\n",
                               ".claude/rules/x.md": "# Rule\n", "design/a.md": "# A\n"})
        top = self.repo(files=files)
        p, got = self.check_json(top)
        self.assertEqual(notes(got), [("design/a.md", "not checked: no checker reads design yet")])
        by_file = {f["file"]: f for f in got["files"]}
        for name in ("sub/CLAUDE.md", "CLAUDE.local.md", ".claude/rules/x.md"):
            self.assertEqual(by_file[name]["bytes"], len(files[name]), name)
            self.assertIn("consult", by_file[name]["checkers"], name)
        self.assertEqual(p.returncode, 0, got["checks"])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode 000 file")
    def test_unread_a_file_that_cannot_be_read_is_not_credited_to_consult(self):
        # A file the check could not read gets its unknown row and no `consult` in its checkers.
        files = dict(CLEAN, **{".claude/rules/x.md": "# Rule\n"})
        top = self.repo(files=files)
        locked = os.path.join(top, ".claude", "rules", "x.md")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        p, got = self.check_json(top)
        by_file = {f["file"]: f for f in got["files"]}
        self.assertNotIn("consult", by_file[".claude/rules/x.md"]["checkers"])
        self.assertIn("consult", by_file["CLAUDE.md"]["checkers"])
        self.assertTrue([r for r in got["checks"] if r["status"] == "unknown"
                         and "cannot be read" in r["detail"]], got["checks"])

    def test_unread_a_top_claude_md_with_no_ledger_is_counted_with_no_note(self):
        files = {k: v for k, v in CLEAN.items() if k != table.LEDGER}
        top = self.repo(files=files)
        p, got = self.check_json(top)
        self.assertEqual(notes(got), [])
        by_file = {f["file"]: f for f in got["files"]}
        self.assertEqual(by_file["CLAUDE.md"]["bytes"], len(CLEAN["CLAUDE.md"]))


class References(Base):
    TEXT = ("# Widgets\n\nSee `docs/here.md`, `docs/here.md:12`, `docs/` and `docs/gone.md`.\n"
            "Notes in `~/notes/x.md`; any `<file>`, every `*.md`, `https://example.com/a.md`,\n"
            "`/paint:brush`, `/help`, `--out=a/b` and `widgets paint`.\n\n```\n"
            "`docs/fenced.md`\n```\n")

    def test_references_one_warn_for_the_path_that_does_not_resolve(self):
        files = with_top(self.TEXT)
        files["docs/here.md"] = "# Here\n"
        top = self.repo(files=files)
        write(self.home, {"notes/x.md": "x\n"})
        p, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `docs/gone.md` does not resolve")])
        self.assertEqual(p.returncode, 0, got["checks"])
        text = self.run_tool("check", top)
        self.assertIn("CLAUDE.md:3: reference `docs/gone.md` does not resolve", text.stdout)
        self.assertEqual(text.returncode, 0)

    def test_references_home_is_the_given_environments_not_the_process(self):
        top = self.repo(files=with_top("# W\n\n`~/notes/x.md`\n"))
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `~/notes/x.md` does not resolve")])
        write(self.home, {"notes/x.md": "x\n"})
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [])

    def test_references_a_nested_file_resolves_from_its_own_folder_and_the_top(self):
        files = dict(CLEAN, **{"sub/CLAUDE.md": "`near.md`, `docs/top.md`, `far.md`\n",
                               "sub/near.md": "x\n", "docs/top.md": "x\n"})
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "sub/CLAUDE.md:1: reference `far.md` does not resolve")])

    def test_references_the_plugin_root_and_an_import_resolve(self):
        # row 8's misread: a skill names `corpus/x.yaml` from its plugin's root (the nearest
        # folder above it with .claude-plugin/plugin.json); an instruction file imports with `@`
        skill = "---\nname: paint\ndescription: Paint.\n---\n\n`corpus/x.yaml`, `corpus/gone.yaml`\n"
        files = with_top("# W\n\n`@docs/here.md`, `../outside.md`\n")
        files.update({"plugin/corpus/x.yaml": "x: 1\n", "docs/here.md": "# Here\n",
                      "plugin/.claude-plugin/plugin.json": "{}\n",
                      "plugin/skills/paint/SKILL.md": skill})
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `../outside.md` does not resolve"),
            ("warn", "plugin/skills/paint/SKILL.md:6: reference `corpus/gone.yaml` does not "
             "resolve")])

    def test_plugin_root_stops_before_a_sibling_with_the_same_prefix(self):
        top = self.repo("app", files={gaps.PLUGIN: "{}"})
        sibling = self.repo("app-other", files={gaps.PLUGIN: "{}", "CLAUDE.md": "# Other"})
        os.symlink(sibling, os.path.join(top, "linked"))
        for rel in ("../app-other/CLAUDE.md", "linked/CLAUDE.md"):
            self.assertIsNone(gaps.plugin_root(discover.File(top, rel, rel)), rel)
        self.assertEqual(gaps.plugin_root(discover.File(top, "a/b.md", "a/b.md")), top)

    def test_a_skill_that_links_to_a_shared_file_keeps_its_own_plugin(self):
        text = "---\nname: s\ndescription: Go.\n---\n\nRun `scripts/go.sh`, `scripts/gone.sh`.\n"
        top = self.repo(files={"a/" + gaps.PLUGIN: "{}\n", "a/scripts/go.sh": "#!/bin/sh\n",
                               "shared/SKILL.md": text, "b/keep": "x\n"})
        skill = "a/skills/s/SKILL.md"
        os.makedirs(os.path.dirname(os.path.join(top, skill)))
        os.symlink("../../../shared/SKILL.md", os.path.join(top, skill))
        self.assertEqual(gaps.plugin_root(discover.File(top, skill, skill)),
                         os.path.join(top, "a"))
        self.assertIsNone(gaps.plugin_root(discover.File(top, "shared/SKILL.md", "s")))
        # a folder linked from inside the repository reads as where it is listed
        os.symlink("../a/skills", os.path.join(top, "b/skills"))
        self.assertIsNone(gaps.plugin_root(discover.File(top, "b/skills/s/SKILL.md", "s")))
        self.git(top, "add", "-A")
        _, got = self.check_json(top)
        rows = [r for r in consult(got) if skill in r[1]]
        self.assertEqual([r for r in rows if "go.sh" in r[1]], [])
        self.assertEqual(len([r for r in rows if "gone.sh" in r[1]]), 1, got)

    def test_references_only_the_ruled_bases_resolve(self):
        # B3: a stale path is caught though a file elsewhere in the repo ends with its parts
        text = "# W\n\n`docs/gone.md`, `gone.md`, `skills/paint/SKILL.md`\n"
        files = with_top(text)
        files["vendor/old/docs/gone.md"] = "x\n"
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `%s` does not resolve" % t)
            for t in ("docs/gone.md", "gone.md", "skills/paint/SKILL.md")])

    def test_references_lines_are_counted_on_newlines_alone(self):
        # B4: a form feed, U+2028 and a lone or paired \r split no line
        text = ("# W\n\nalpha\x0cbeta gamma\rdelta\r\n`docs/gone1.md`\r\nx\x85y\n"
                "`docs/gone2.md`\n")
        top = self.repo(files=with_top(text))
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:4: reference `docs/gone1.md` does not resolve"),
            ("warn", "CLAUDE.md:6: reference `docs/gone2.md` does not resolve")])

    def test_references_a_fence_in_a_list_item_or_a_blockquote_is_skipped(self):
        # B5: a fence after leading spaces or `>` markers; closed only by its own marker
        text = ("# W\n\n1. Run this:\n\n    ```\n    cat `docs/inside.md`\n    ```\n\n"
                "> ~~~\n> `docs/quoted.md`\n> ~~~\n\n```\n~~~\n`docs/still.md`\n```\n\n"
                "`docs/after.md`\n")
        top = self.repo(files=with_top(text))
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:18: reference `docs/after.md` does not resolve")])

    def test_references_home_in_process_is_the_given_environments(self):
        # N1: the HOME `check` is given, never the process's own
        other = os.path.join(self.tmp, "process-home")
        write(other, {"notes/y.md": "x\n"})
        write(self.home, {"notes/x.md": "x\n"})
        top = self.repo(files=with_top("# W\n\n`~/notes/x.md`, `~/notes/y.md`\n"))
        with mock.patch.dict(os.environ, {"HOME": other}):
            self.assertNotEqual(os.environ["HOME"], self.env["HOME"])
            code, got = self.in_process([top], {})
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `~/notes/y.md` does not resolve")])
        self.assertEqual(code, 0)

    def test_references_misread_classes_are_no_paths(self):
        # N3 and N10
        text = ("# W\n\n`origin/main`, `text/plain`, `owner/repo`, `and/or`, `example.com/a.md`\n"
                "`\"docs/q.md\"`, `“docs/here.md”`, `'docs/here.md'`, `docs/`\n"
                "`docs/here.md#L12`, `docs/here.md#usage`, `docs/gone.md#L3`, `.claude/gone.md`\n"
                "`AGENTS.md`, `docs/here.md:4#x`\n")
        skill = "---\nname: paint\ndescription: Paint.\n---\n\nEdit `AGENTS.md` and `notes.md`.\n"
        files = with_top(text)
        files.update({"docs/here.md": "# Here\n", "plugin/skills/paint/SKILL.md": skill})
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:4: reference `docs/q.md` does not resolve"),
            ("warn", "CLAUDE.md:5: reference `docs/gone.md#L3` does not resolve"),
            ("warn", "CLAUDE.md:5: reference `.claude/gone.md` does not resolve"),
            ("warn", "CLAUDE.md:6: reference `AGENTS.md` does not resolve")])

    def test_references_a_claude_folder_path_in_a_skill_agent_or_command_is_no_path(self):
        # the coordinator's ruling after row 8: in a skill, an agent or a command a path whose
        # first segment is `.claude` names the user's project; in a CLAUDE.md it is still read
        body = "`.claude/paint/config.yaml`, `@.claude/paint/include.md`, `docs/gone.md`\n"
        head = "---\nname: paint\ndescription: Paint.\n---\n\n"
        files = with_top("# W\n\n" + body)
        files.update({"plugin/skills/paint/SKILL.md": head + body,
                      "plugin/agents/painter.md": head + body,
                      "plugin/commands/paint.md": head + body})
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `%s` does not resolve" % t)
            for t in (".claude/paint/config.yaml", "@.claude/paint/include.md", "docs/gone.md")]
            + [("warn", "%s:6: reference `docs/gone.md` does not resolve" % f)
               for f in ("plugin/agents/painter.md", "plugin/commands/paint.md",
                         "plugin/skills/paint/SKILL.md")])

    def test_references_a_fence_on_a_list_marker_line_is_skipped(self):
        # fix 2, B1: a fence opened on a list item's marker line, bullet or ordered, is a fence,
        # and its own closing line closes it
        text = "# W\n\n- ```\n  cat `docs/inside.md`\n  ```\n\nSee `docs/gone.md`.\n"
        top = self.repo(files=with_top(text))
        p, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:7: reference `docs/gone.md` does not resolve")])
        self.assertEqual(p.returncode, 0, got["checks"])
        for marker in ("- ", "* ", "+ ", "1. ", "12) ", "> - "):
            text = ("# W\n\n%s```sh\n   cat `docs/inside.md`\n   ```\n\n`docs/after.md`\n"
                    % marker)
            self.assertEqual(list(gaps.spans(text)), [(7, "docs/after.md")], marker)

    def test_references_a_one_slash_span_under_an_existing_folder_is_a_path(self):
        # fix 2, N2: `scripts/gone` with a `scripts/` folder is a path and warns; `origin/main`
        # with no `origin/` folder, `./gone` and `/help` are not
        files = with_top("# W\n\n`scripts/gone`, `scripts/hygiene`, `origin/main`, `./gone`, "
                         "`/help`\n")
        files["scripts/hygiene"] = "#!/bin/sh\n"
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `scripts/gone` does not resolve")])
        self.assertIsNone(gaps.path_of("scripts/gone", "claude-md"))
        self.assertEqual(gaps.path_of("scripts/gone", "claude-md", [top]), "scripts/gone")
        self.assertIsNone(gaps.path_of("origin/main", "claude-md", [top]))

    def test_references_a_dot_slash_claude_path_in_a_skill_is_no_path(self):
        # fix 2, N3: a leading `./` is dropped before the `.claude` first-segment test
        body = "`./.claude/gone.md`, `././.claude/gone.md`\n"
        head = "---\nname: paint\ndescription: Paint.\n---\n\n"
        files = with_top("# W\n\n" + body)
        files["plugin/skills/paint/SKILL.md"] = head + body
        top = self.repo(files=files)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `%s` does not resolve" % t)
            for t in ("./.claude/gone.md", "././.claude/gone.md")])


class Verbs(Base):
    def setUp(self):
        super(Verbs, self).setUp()
        self.stub(table.LEDGER_TOOL, COUNTING % sys.executable)
        self.described = os.path.join(self.tmp, "described")
        self.env["CONSULT_DESCRIBED"] = self.described
        with open(self.spec_path) as fh:
            self.spec(json.load(fh), describe=RECORDED["describe"])

    def runs(self):
        if not os.path.exists(self.described):
            return 0
        with open(self.described) as fh:
            return len(fh.read().split())

    def test_verbs_a_listed_verb_resolves_and_another_warns_one_describe(self):
        text = ("# W\n\nRun `agentik %s render`, then `%s frob`,\nthen `%s render --check`.\n"
                % (WORD, table.LEDGER_TOOL, table.LEDGER_TOOL))
        top = self.repo(files=with_top(text, allow=True))
        p, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("warn", "CLAUDE.md:3: reference `%s frob` does not resolve" % table.LEDGER_TOOL)])
        self.assertEqual(self.runs(), 1)
        self.assertEqual(p.returncode, 0, got["checks"])

    def test_verbs_a_tool_not_on_path_is_one_note_and_the_exit_is_unchanged(self):
        text = "# W\n\n`agentik-frobber paint` and\n`agentik-frobber brush --all`\n"
        top = self.repo(files=with_top(text))
        p, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("note", "agentik-frobber is not on PATH, so 2 reference(s) to its verbs are not "
             "checked: CLAUDE.md:3, CLAUDE.md:4")])
        self.assertEqual(rows_of(got, "consult")[0]["name"], "consult agentik-frobber")
        self.assertEqual(p.returncode, 0)

    def test_verbs_a_verb_of_the_suite_command_is_no_tool(self):
        top = self.repo(files=with_top("# W\n\n`agentik update all`, `agentik paint brush`\n"))
        # no suite command on PATH: each word gives the note the hyphen form gives (n11)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("note", "agentik-%s is not on PATH, so 1 reference(s) to its verbs are not "
             "checked: CLAUDE.md:3" % word) for word in ("update", "paint")])
        self.stub("agentik", "#!/bin/sh\nprintf '%%s\\n' '%s'\n" % SUITE)
        _, got = self.check_json(top)
        self.assertEqual(consult(got), [
            ("note", "agentik-paint is not on PATH, so 1 reference(s) to its verbs are not "
             "checked: CLAUDE.md:3")])

    def test_verbs_a_tool_whose_describe_gives_no_verdict_is_a_note(self):
        with open(self.spec_path) as fh:
            self.spec(json.load(fh), describe={"exit": 0, "stdout": "not json"})
        top = self.repo(files=with_top("`%s render`\n" % table.LEDGER_TOOL, allow=True))
        p, got = self.check_json(top)
        self.assertEqual([s for s, _ in consult(got)], ["note"])
        self.assertIn("gave no verdict", consult(got)[0][1])
        self.assertEqual(p.returncode, 0)

    def test_verbs_a_tool_inside_the_repo_under_review_is_not_run(self):
        files = with_top("`agentik-inner paint`\n")
        files["bin/agentik-inner"] = "#!/bin/sh\necho ran >> %s\n" % self.described
        top = self.repo(files=files)
        os.chmod(os.path.join(top, "bin", "agentik-inner"), 0o755)
        _, got = self.check_json(top, PATH=os.path.join(top, "bin") + ":" + self.env["PATH"])
        self.assertEqual([s for s, _ in consult(got)], ["note"])
        self.assertIn("is inside the repo under review", consult(got)[0][1])
        self.assertEqual(self.runs(), 0)


class ReadonlyGaps(Base):
    snapshot = Readonly.snapshot

    def test_readonly_a_reference_outside_the_repo_is_never_opened(self):
        outside = os.path.join(self.tmp, "elsewhere", "kept.md")
        write(self.tmp, {"elsewhere/kept.md": "x\n"})
        write(self.home, {"notes/x.md": "x\n"})
        os.chmod(outside, 0)
        self.addCleanup(os.chmod, outside, 0o644)
        text = "# W\n\n`%s`, `~/notes/x.md`, `docs/gone.md`, `agentik-frobber paint`\n" % outside
        top = self.repo(files=with_top(text))
        notes_folder = os.path.join(self.home, "notes")
        before, home = self.snapshot(top), self.snapshot(notes_folder)
        p, got = self.check_json(top)
        self.assertEqual([s for s, _ in consult(got)], ["warn", "note"])
        self.assertEqual(self.snapshot(top), before)
        self.assertEqual(self.snapshot(notes_folder), home)
        self.assertEqual(os.stat(outside).st_mode & 0o777, 0)
        self.assertEqual(p.returncode, 0)


class Riders(Base):
    def test_riders_a_long_detail_is_cut_in_the_text_form_and_whole_in_json(self):
        line = table.LEDGER + ":7: "
        line += "x" * (5000 - len(line))
        with open(self.spec_path) as fh:
            self.spec(json.load(fh), **{"render-lint": {"exit": 1, "stdout": line + "\n"}})
        top = self.repo()
        p, got = self.check_json(top)
        self.assertEqual([r["detail"] for r in rows_of(got, "render-lint")], [line])
        text = self.run_tool("check", top)
        self.assertEqual((p.returncode, text.returncode), (1, 1))
        self.assertIn(line[:300] + " ", text.stdout)
        self.assertIn("(4700 more)", text.stdout)
        self.assertNotIn(line[:301], text.stdout)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode 000 folder")
    def test_riders_a_child_at_mode_000_is_one_unknown_row_and_exit_3(self):
        shelf = os.path.join(self.tmp, "shelf")
        os.makedirs(shelf)
        alpha = self.repo("alpha", where=shelf)
        locked = os.path.join(shelf, "locked")
        os.makedirs(locked)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        p, got = self.check_json(shelf)
        unknown = [r for r in got["checks"] if r["status"] == "unknown"]
        self.assertEqual([(r["file"], r["remedy"]) for r in unknown],
                         [(locked, "check its permissions")])
        self.assertIn(alpha, [r["repo"] for r in got["checks"]])
        self.assertEqual(p.returncode, 3)
        text = self.run_tool("check", shelf)
        self.assertEqual(text.returncode, 3)
        self.assertIn("fix: check its permissions", text.stdout)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode 000 folder")
    def test_riders_a_folder_with_no_checkout_and_a_locked_child_is_refused(self):
        # B1: the unknown row is only for a folder of checkouts
        plain = os.path.join(self.tmp, "plain")
        write(plain, {"notes.txt": "x\n"})
        locked = os.path.join(plain, "locked")
        os.makedirs(locked)
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        p = self.run_tool("check", plain)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("holds no checkout", p.stderr)

    def test_riders_a_stale_gitdir_child_is_named_as_git_s_misread(self):
        # B2: a readable child whose .git git does not answer for is named truly
        shelf = os.path.join(self.tmp, "shelf")
        os.makedirs(shelf)
        self.repo("alpha", where=shelf)
        old = os.path.join(shelf, "old")
        write(old, {".git": "gitdir: /nonexistent/worktrees/old\n", "a.md": "x\n"})
        p, got = self.check_json(shelf)
        unknown = [(r["file"], r["detail"], r["remedy"]) for r in got["checks"]
                   if r["status"] == "unknown"]
        self.assertEqual(unknown, [(old, "%s: git does not read it as a checkout, so it is not "
                                    "checked" % old, "run git -C %s status" % old)])
        self.assertEqual(p.returncode, 3)

    def test_riders_the_remedy_quotes_the_child_for_a_shell(self):
        # fix 2, N7: a child whose path holds a space is copied and run as shown
        shelf = os.path.join(self.tmp, "my shelf")
        os.makedirs(shelf)
        self.repo("alpha", where=shelf)
        old = os.path.join(shelf, "old one")
        write(old, {".git": "gitdir: /nonexistent/worktrees/old\n", "a.md": "x\n"})
        _, got = self.check_json(shelf)
        remedies = [r["remedy"] for r in got["checks"] if r["status"] == "unknown"]
        self.assertEqual(remedies, ["run git -C '%s' status" % old])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads a mode 000 folder")
    def test_riders_two_locked_children_print_the_folder_once(self):
        # N8: the folder's header once, however many children are unreadable
        shelf = os.path.join(self.tmp, "shelf")
        os.makedirs(shelf)
        self.repo("alpha", where=shelf)
        for name in ("locked1", "locked2"):
            locked = os.path.join(shelf, name)
            os.makedirs(locked)
            os.chmod(locked, 0)
            self.addCleanup(os.chmod, locked, 0o755)
        text = self.run_tool("check", shelf)
        self.assertEqual(text.returncode, 3)
        self.assertEqual([ln.strip() for ln in text.stdout.splitlines()].count(shelf), 1,
                         text.stdout)
        self.assertEqual(text.stdout.count("fix: check its permissions"), 2)
