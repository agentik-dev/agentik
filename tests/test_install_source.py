"""Row is1-install-source-root-marketplace, R8(a): keep archived install sources out of code
and tests. Walks tracked files under plugins/, packages/, scripts/ and tests/, skipping *.md
outside a plugin/ folder, every history/ and design/ folder, and CHANGELOG*."""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = "tests/test_install_source.py"
PREFIXES = ("plugins", "packages", "scripts", "tests")
BANNED = (
    "agentik-dev/agentik-commons",
    "agentik-commons/setup",
    "agentik-harness/setup",
)

# Exact (path, substring) exceptions, each with its reason. Entries are allowed, not required.
EXCEPT = (
    (
        "packages/commons/tests/test_marketplace.py",
        '"url": "https://github.com/agentik-dev/agentik-commons.git"',
        "legacy suite entry that marketplace-check must refuse (R6)",
    ),
    (
        "plugins/session/tests/test_readme.py",
        '"claude plugin marketplace add agentik-dev/agentik-commons"',
        "session README fixture owned by L4 qa4-readmes-and-public-docs (R6, Open 5)",
    ),
    (
        "plugins/harness/plugin/lib/agentik_suite/plan.py",
        'FORMER_SOURCES = ("agentik-dev/agentik-commons",)',
        "former marketplace source still removable by remove --all (R2)",
    ),
    (
        "plugins/harness/plugin/lib/public.json",
        '"suite": "agentik-dev/agentik-commons"',
        "issue destination link, not an install source (Open 3, R9)",
    ),
    (
        "plugins/harness/tests/test_is1_install_source.py",
        'FORMER = "agentik-dev/agentik-commons"',
        "R8(c) fixture naming the former source for mirror() and remove --all",
    ),
    (
        "packages/commons/tests/test_door.py",
        'FORMER_CLONES = ("agentik-commons/setup", "agentik-harness/setup")',
        "R8(b) fixture verifying legacy clone paths are ignored by the front door",
    ),
)


def skipped(path):
    parts = path.split("/")
    name = parts[-1]
    if path == SELF:
        return True
    if "history" in parts[:-1] or "design" in parts[:-1]:
        return True
    if name.startswith("CHANGELOG"):
        return True
    if name.endswith(".md") and "plugin" not in parts[:-1]:
        return True
    return False


def allowed(path, line):
    for exc_path, needle, _reason in EXCEPT:
        if path == exc_path and needle in line:
            return True
    return False


def scan(root=ROOT):
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", *PREFIXES],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout.decode("utf-8")
    hits = []
    for path in (p for p in out.split("\0") if p):
        if skipped(path):
            continue
        full = root / path
        if not full.is_file():
            continue
        raw = full.read_bytes()
        if b"\x00" in raw:
            continue
        for lineno, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
            for bad in BANNED:
                if bad in line and not allowed(path, line):
                    hits.append("%s:%d: %s: %s" % (path, lineno, bad, line.strip()))
                    break
    return hits


class InstallSourceGuardTest(unittest.TestCase):
    def test_no_archived_install_sources_in_code_or_tests(self):
        hits = scan(ROOT)
        self.assertEqual(
            hits,
            [],
            "archived install sources found (%d lines):\n%s" % (len(hits), "\n".join(hits)),
        )


if __name__ == "__main__":
    unittest.main()
