"""Row sp1 R4: each skill's `allowed-tools` names the verbs its text runs, and never a writing
verb the skill forbids.

`spec` is a read skill: it lists each reading verb of `agentik spec` alone, and `render` in its
`--check` form. `convert` lists `agentik decisions propose` and no other verb of that tool.
`author` and `merge` list only the verbs their text names. Each verb is listed in both
spellings, `agentik spec` and `agentik-spec`. The test reads each `SKILL.md`'s front matter.
"""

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
    "spec": both("statements *", "log *", "render --check", "trace *", "status *")
    + ["Read", "Grep", "Glob"],
}
# the verbs of `agentik spec` that only read, in the forms the read skill gives
READERS = {"statements *", "log *", "trace *", "status *", "render --check"}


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


if __name__ == "__main__":
    unittest.main()
