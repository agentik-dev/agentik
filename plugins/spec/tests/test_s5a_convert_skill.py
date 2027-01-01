"""Packet s5a-convert, the skill: plugin/skills/convert/SKILL.md, its frontmatter and bounds, its
five prohibitions, each by its whole bullet, and every command line of the skill and of docs/spec-convert.md held against
the usage lines of the tool's `cli.py`.

A command is `agentik spec <verb>` or `agentik-spec <verb>`; its options are the `--option`
words after the verb, up to the end of its code span or its line, or the next command. A command
is also the bare form: a code span, or a line of a fenced block (after its `$ `, where it has
one), that opens with a verb of the tool followed by an option, as `accept --except`; its options
are the `--option` words of the span or the line. A code span that breaks a line is read as one
line. A text is split on `\\n` alone.
"""

import os
import re
import subprocess
import sys
import unittest

from tests.test_s2_intake import ROOT

sys.path.insert(0, os.path.join(ROOT, "plugin", "lib"))
from spec import cli  # noqa: E402
from tests._timing import scaled  # noqa: E402

SKILL = os.path.join(ROOT, "plugin", "skills", "convert", "SKILL.md")
PAGE = os.path.join(ROOT, "docs", "spec-convert.md")
# row sp1 R4: the verbs the skill runs, never a writing verb it forbids
TOOLS = ["Bash(agentik spec statements *)", "Bash(agentik-spec statements *)",
         "Bash(agentik spec status *)", "Bash(agentik-spec status *)",
         "Bash(agentik spec intake *)", "Bash(agentik-spec intake *)",
         "Bash(agentik spec raise *)", "Bash(agentik-spec raise *)",
         "Bash(agentik spec allocation *)", "Bash(agentik-spec allocation *)",
         "Bash(agentik spec propose *)", "Bash(agentik-spec propose *)",
         "Bash(agentik spec accept *)", "Bash(agentik-spec accept *)",
         "Bash(agentik decisions propose *)", "Read", "Grep", "Glob"]
NEVER = ("Never edit the live requirements file, `requirements/<key>.md`: the product side alone "
         "writes it.",
         "Never answer a product question yourself: an unclear id is sent back with "
         "`agentik spec raise`.",
         "Never write a statement for a goal or a non-goal: they take no line.",
         "Never name a product id inside a statement or a spec record of a public repo: the "
         "allocation log holds the link.",
         "Never accept an ADR draft: the owner does.")
COMMAND = re.compile(r"(?<![\w-])agentik(?: |-)spec ([a-z][a-z-]*)")
OPTION = re.compile(r"(?<![\w-])--[a-z][a-z-]*")
BARE = re.compile(r"([a-z][a-z-]*) (?=--[a-z])")
SPAN = re.compile(r"`([^`]*)`")
CITED = re.compile(r"`docs/([a-z0-9-]+\.md)`, \"([^\"]+)\"")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def usage():
    """Each verb's options, as the usage lines of its help in cli.py name them."""
    found = {}
    for verb in cli.NAMES:
        lines = cli.DETAIL.get(verb, ())
        block = list(lines[:lines.index("")] if "" in lines else lines)
        found[verb] = set(OPTION.findall(" ".join(block)))
    return found


def parse(line, whole=False):
    """Each command of one line: (verb, its options)."""
    found = []
    matches = list(COMMAND.finditer(line))
    for n, m in enumerate(matches):
        end = matches[n + 1].start() if n + 1 < len(matches) else len(line)
        rest = line[m.end():end]
        if not whole:
            rest = rest.split("`", 1)[0]
        found.append((m.group(1), OPTION.findall(rest)))
    return found


def bare(text):
    """The bare form at the start of `text`: [(verb, its options)], or [] where `text` does not
    open with a verb of the tool followed by an option."""
    m = BARE.match(text)
    if not m or m.group(1) not in cli.NAMES:
        return []
    return [(m.group(1), OPTION.findall(text[m.end():]))]


def commands(text):
    """Every command of a markdown text: (verb, options, the line it was read from)."""
    found, prose, fenced = [], [], False
    for line in text.split("\n"):
        if line.startswith("```"):
            fenced = not fenced
        elif fenced:
            run = line.startswith("$ ")
            body = line[2:] if run else line
            found += [(v, o, line) for v, o in parse(body, whole=run) + bare(body)]
        else:
            prose.append(line)
    joined = re.sub(r"`[^`]*`", lambda m: " ".join(m.group(0).split()), "\n".join(prose))
    for line in joined.split("\n"):
        found += [(v, o, line) for v, o in parse(line)]
        for span in SPAN.findall(line):
            found += [(v, o, line) for v, o in bare(span)]
    return found


def problems(text):
    """One line for each verb the tool lacks and each option its verb's usage lacks."""
    known, out = usage(), []
    for verb, options, line in commands(text):
        if verb not in known:
            out.append("no verb %s: %s" % (verb, line))
            continue
        out += ["%s has no %s: %s" % (verb, o, line) for o in options if o not in known[verb]]
    return out


def bullets(text, heading):
    """The bullets of the `## heading` section of a markdown text, each with its continuation
    lines joined by one space."""
    lines = text.split("\n")
    found = []
    for line in lines[lines.index("## " + heading) + 1:]:
        if line.startswith("## "):
            break
        if line.startswith("- "):
            found.append(line[2:].strip())
        elif line.strip() and found:
            found[-1] += " " + line.strip()
    return found


def frontmatter(text):
    lines = text.split("\n")
    assert lines[0] == "---"
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, value = line.split(": ", 1)
        fields[key] = value
    return fields, lines[end + 1:]


class TheFrontmatter(unittest.TestCase):
    def test_the_skill_has_its_three_keys_inside_their_bounds(self):
        fields, body = frontmatter(read(SKILL))
        self.assertEqual(sorted(fields), ["allowed-tools", "description", "name"])
        self.assertEqual(fields["name"], "convert")
        self.assertLessEqual(len(fields["description"].encode("utf-8")), 160)
        self.assertIn("use after an intake", fields["description"])
        self.assertEqual(fields["allowed-tools"].split(", "), TOOLS)
        if body and body[-1] == "":
            body = body[:-1]
        self.assertLessEqual(len(body), 120)

    def test_the_plugins_description_bytes_are_inside_the_ceiling(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                         "plugin-description-bytes"),
                            os.path.join(ROOT, "plugin")], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertIn(b"  skill  convert\n", p.stdout)


class TheText(unittest.TestCase):
    def test_the_skill_names_each_of_the_five_things_it_never_does(self):
        self.assertEqual(bullets(read(SKILL), "What you never do"), list(NEVER))

    def test_the_skill_names_the_page_and_each_heading_it_cites_is_there(self):
        text = " ".join(read(SKILL).split())
        self.assertIn("`docs/spec-convert.md`", text)
        cited = CITED.findall(text)
        self.assertGreaterEqual(len(cited), 5)
        for name, heading in cited:
            with self.subTest(page=name, heading=heading):
                lines = read(os.path.join(ROOT, "docs", name)).split("\n")
                self.assertTrue({"## " + heading, "### " + heading} & set(lines))

    def test_the_skills_steps_are_seven_and_numbered(self):
        steps = [ln for ln in read(SKILL).split("\n") if re.match(r"^\d+\. \*\*", ln)]
        self.assertEqual([s.split(".", 1)[0] for s in steps], [str(n) for n in range(1, 8)])


class TheCommandLines(unittest.TestCase):
    def test_every_command_of_the_skill_and_of_the_page_is_in_the_usage_lines(self):
        for path in (SKILL, PAGE):
            with self.subTest(path=os.path.basename(path)):
                text = read(path)
                found = commands(text)
                self.assertGreaterEqual(len(found), 15)
                self.assertEqual(problems(text), [])

    def test_the_check_reads_each_verb_the_procedure_runs(self):
        verbs = set(v for v, _o, _l in commands(read(SKILL)))
        self.assertLessEqual({"status", "intake", "allocation", "raise", "propose", "accept",
                              "statements"}, verbs)

    def test_a_made_up_verb_or_option_fails_the_check(self):
        for text, want in (
                ("Run `agentik spec convert --key orders`.", "no verb convert"),
                ("Run `agentik spec allocation orders R1.1 --onto kettle-app/1.1`.",
                 "allocation has no --onto"),
                ("```\n$ agentik-spec accept 2 --sources S\n```\n", "accept has no --sources"),
                ("Run `agentik spec status orders\n   --wrote`.", "status has no --wrote")):
            with self.subTest(text=text):
                found = problems(text)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(want), found)
        self.assertEqual(problems("Run `agentik spec allocation --check orders --json`."), [])

    def test_a_made_up_option_in_the_bare_form_fails_the_check(self):
        for path, written, made_up, want in (
                (SKILL, "`accept --except`", "`accept --exceptt`", "accept has no --exceptt"),
                (PAGE, "`propose --renumber`", "`propose --renumbr`", "propose has no --renumbr")):
            with self.subTest(path=os.path.basename(path), made_up=made_up):
                text = read(path)
                self.assertEqual(text.count(written), 1)
                found = problems(text.replace(written, made_up))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(want), found)
        for text, want in (
                ("Run `status --wrote`.", "status has no --wrote"),
                ("```\n$ allocation --chek orders\n```\n", "allocation has no --chek"),
                ("```\npropose --renumbr 3\n```\n", "propose has no --renumbr")):
            with self.subTest(text=text):
                found = problems(text)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(want), found)
        self.assertEqual(problems("Run `allocation --check orders --json` or `make --check`."),
                         [])
