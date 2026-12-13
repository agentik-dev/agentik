"""The version step moves the readme's source with the manifest (row mr2-decisions, review 1's
N5, hq 2026-12-12-10): `design/readme/source.md`'s `--version` row and Status line, and the
rendered `README.md`'s, name `plugin.json`'s version."""

import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


class ReadmeVersion(unittest.TestCase):

    def test_the_readme_names_the_manifest_version(self):
        version = json.loads(read("plugin", ".claude-plugin", "plugin.json"))["version"]
        for parts in (("design", "readme", "source.md"), ("README.md",)):
            text = read(*parts)
            row = re.search(r"^\| `--version` \| `agentik-decisions ([^`]+)`", text, re.M)
            status = re.search(r"^Status: version `([^`]+)`", text, re.M)
            self.assertEqual((row and row.group(1), status and status.group(1)),
                             (version, version), os.path.join(*parts))


if __name__ == "__main__":
    unittest.main()
