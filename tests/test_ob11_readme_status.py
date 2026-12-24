"""Every plugin's README names its manifest's version on one Status line (row ob11).

For each folder of `plugins/` with `plugin/.claude-plugin/plugin.json`, `README.md`, and
`design/readme/source.md` where it exists, holds exactly one line starting `Status: version `,
and the version it names (backquoted or bare, a leading `v` allowed) equals the manifest's. One
test a plugin, named for it, so a red names the plugin."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "plugins"
MANIFEST = Path("plugin") / ".claude-plugin" / "plugin.json"
PREFIX = "Status: version "
VERSION = re.compile(r"^Status: version (`?)v?([0-9]+(?:\.[0-9A-Za-z-]+)*)\1(?:[.,;:]?(?:\s|$))")


def plugins():
    """The plugin folders that carry a manifest, sorted by name."""
    return sorted(p for p in PLUGINS.iterdir() if (p / MANIFEST).is_file())


def status_version(text):
    """The version the one Status line names; raises AssertionError when there is not one."""
    lines = [line for line in text.splitlines() if line.startswith(PREFIX)]
    if len(lines) != 1:
        raise AssertionError("%d lines start %r, want 1" % (len(lines), PREFIX))
    match = VERSION.match(lines[0])
    if not match:
        raise AssertionError("no version on the Status line: %r" % lines[0][:80])
    return match.group(2)


class ParseTest(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(status_version("Status: version `0.2.4`, rendered."), "0.2.4")
        self.assertEqual(status_version("Status: version `v2.0.0-alpha.3`, x."), "2.0.0-alpha.3")
        self.assertEqual(status_version("Status: version 0.7. The format"), "0.7")
        self.assertEqual(status_version("x\nStatus: version 1.46.4\n"), "1.46.4")

    def test_none_or_two_lines_fail(self):
        with self.assertRaises(AssertionError):
            status_version("Version 0.2.0 checks.")
        with self.assertRaises(AssertionError):
            status_version("Status: version 1.0.\nStatus: version 1.0.\n")


class ReadmeStatusTest(unittest.TestCase):
    def test_plugins_found(self):
        self.assertGreaterEqual(len(plugins()), 9)

    def check(self, folder):
        want = json.loads((folder / MANIFEST).read_text())["version"]
        files = [folder / "README.md"]
        source = folder / "design" / "readme" / "source.md"
        if source.is_file():
            files.append(source)
        for path in files:
            name = "%s/%s" % (folder.name, path.relative_to(folder))
            try:
                got = status_version(path.read_text())
            except AssertionError as exc:
                got, error = None, str(exc)
            if got is None:
                self.fail("%s: %s" % (name, error))
            self.assertEqual(got, want.lstrip("v"),
                             "%s: Status names %s, manifest %s" % (name, got, want))


def _add(folder):
    def test(self):
        self.check(folder)
    test.__doc__ = "plugins/%s: README Status names the manifest's version" % folder.name
    setattr(ReadmeStatusTest, "test_" + folder.name.replace("-", "_"), test)


for _folder in plugins():
    _add(_folder)


if __name__ == "__main__":
    unittest.main()
