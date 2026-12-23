"""Row sp1 R4: each skill's `allowed-tools` names the verbs its text runs, and never a writing
verb the skill forbids.

`spec` is a read skill: it lists each reading verb of `agentik spec` alone, and `render` in its
`--check` form, and `status` in the one form its text runs, with no wildcard after it (row sp1
R10). `convert` lists `agentik decisions propose` and no other verb of that tool.
`author` and `merge` list only the verbs their text names. Each verb is listed in both
spellings, `agentik spec` and `agentik-spec`. The test reads each `SKILL.md`'s front matter,
and matches each entry, as a pattern, against the writing command lines of every verb: none
admits one the skill forbids (R10).
"""

import fnmatch
import os
import unittest

from tests.test_s2_intake import ROOT
from tests.test_s5a_convert_skill import commands, frontmatter, read


def both(*verbs):
    """Each verb in the two spellings of the tool, in the order given."""
    found = []
    for verb in verbs:
        found += ["Bash(agentik spec %s)" % verb, "Bash(agentik-spec %s)" % verb]
    return found


TOOLS = {
    "author": both("lint *", "intake *") + ["Read", "Write", "Edit", "Grep", "Glob",
                                            "AskUserQuestion", "Skill"],
    "convert": both("statements *", "status *", "intake *", "raise *", "allocation *",
                    "propose *", "accept *") + ["Bash(agentik decisions propose *)", "Read",
                                                "Grep", "Glob"],
    "merge": both("status *", "lint *", "intake *") + ["Read", "Edit", "Grep", "Glob",
                                                       "AskUserQuestion", "Skill"],
    "spec": both("statements *", "log *", "render --check", "trace *", "status bakery")
    + ["Read", "Grep", "Glob"],
}
# the verbs of `agentik spec` that only read, in the forms the read skill gives
READERS = {"statements *", "log *", "trace *", "status bakery", "render --check"}

# the command lines that write, each (tool, verb, the words after the tool), in made-up values
WRITES = [(tool, verb, words) for tool in ("spec", "decisions") for verb, words in {
    "spec": (("status", "status area --write"),
             ("status", "status area --json --write --statements a.json"),
             ("status", "status --check --send ../other"),
             ("status", "status --write"),
             ("render", "render"),
             ("render", "render --repo ../other"),
             ("intake", "intake requirements/area.md"),
             ("raise", "raise area --kind remark --from a --reason b"),
             ("allocation", "allocation area R1.1 --to other/1.1"),
             ("propose", "propose --title T --area A"),
             ("accept", "accept 3 --source S"),
             ("reject", "reject 3 --reason R"),
             ("adopt", "adopt export.json"),
             ("milestone", "milestone open M1 --title T"),
             ("milestone", "milestone accept M1 --source S --no-results")),
    "decisions": (("accept", "accept 3"), ("reject", "reject 3"), ("adopt", "adopt 3"),
                  ("new", "new"), ("migrate", "migrate")),
}[tool]]
# each skill's forbidden writes, as (tool, verb): `spec` forbids every write; `merge` the four
# verbs its text names; `convert` the ledger's accept; `author` names no verb it forbids
FORBIDS = {
    "spec": {(tool, verb) for tool, verb, _w in WRITES},
    "merge": {("spec", v) for v in ("raise", "allocation", "propose", "accept")},
    "convert": {("decisions", "accept")},
    "author": set(),
}


def admits(entry, line):
    """Whether the `allowed-tools` entry `Bash(<pattern>)` admits the command line."""
    return entry.startswith("Bash(") and fnmatch.fnmatchcase(line, entry[len("Bash("):-1])


def skill(name):
    return os.path.join(ROOT, "plugin", "skills", name, "SKILL.md")


def listed(name):
    fields, _body = frontmatter(read(skill(name)))
    return fields["allowed-tools"].split(", ")


class TheLists(unittest.TestCase):
    def test_each_skill_lists_the_rows_set(self):
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "plugin", "skills"))),
                         sorted(TOOLS))
        for name, want in sorted(TOOLS.items()):
            with self.subTest(skill=name):
                self.assertEqual(listed(name), want)

    def test_no_skill_admits_every_verb_of_either_tool(self):
        for name in sorted(TOOLS):
            for tool in listed(name):
                with self.subTest(skill=name, tool=tool):
                    self.assertNotIn(tool, ("Bash(agentik spec *)", "Bash(agentik-spec *)",
                                            "Bash(agentik decisions *)",
                                            "Bash(agentik-decisions *)"))

    def test_the_verbs_listed_are_the_verbs_the_text_runs_in_both_spellings(self):
        for name in sorted(TOOLS):
            with self.subTest(skill=name):
                spellings = {}
                for tool in listed(name):
                    for head in ("Bash(agentik spec ", "Bash(agentik-spec "):
                        if tool.startswith(head):
                            spellings.setdefault(head, set()).add(tool[len(head):].split()[0])
                self.assertEqual(spellings["Bash(agentik spec "], spellings["Bash(agentik-spec "])
                ran = set(v for v, _o, _l in commands(read(skill(name))))
                self.assertEqual(spellings["Bash(agentik spec "], ran)

    def test_the_read_skill_lists_reading_verbs_alone(self):
        for tool in listed("spec"):
            if tool.startswith("Bash("):
                verb = tool[len("Bash(agentik spec "):-1] if tool.startswith(
                    "Bash(agentik spec ") else tool[len("Bash(agentik-spec "):-1]
                with self.subTest(tool=tool):
                    self.assertIn(verb, READERS)



class TheWritingForms(unittest.TestCase):
    def test_no_entry_admits_a_write_the_skill_forbids(self):
        self.assertEqual(sorted(FORBIDS), sorted(TOOLS))
        for name in sorted(TOOLS):
            for tool, verb, words in WRITES:
                if (tool, verb) not in FORBIDS[name]:
                    continue
                for head in ("agentik %s " % tool, "agentik-%s " % tool):
                    line = head + words
                    with self.subTest(skill=name, line=line):
                        self.assertEqual([e for e in listed(name) if admits(e, line)], [])

    def test_the_read_skills_status_form_writes_nothing(self):
        self.assertIn("`agentik spec status bakery`", read(skill("spec")))
        for line in ("agentik spec status bakery", "agentik-spec status bakery"):
            with self.subTest(line=line):
                self.assertTrue(any(admits(e, line) for e in listed("spec")))


if __name__ == "__main__":
    unittest.main()
