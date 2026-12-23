"""Property tests for `agentik_core.git_sweep_guard.check` under generated quoted messages
and heredoc bodies (row s2-hardening-post-8091, R6; hq ADR 156).

Left out by design (the module's stated limits and the batch read's notes):
- a `<<` inside a quote that spans lines;
- a `<<` in a comment or in arithmetic (`$((1<<2))`);
- a heredoc delimiter quoted only in part (such as `<<E"O"F`);
- ANSI-C `$'…'` strings;
- a heredoc body line ending in a backslash under an unquoted delimiter.
"""

import random
import time
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
if str(LIB) not in sys.path:
    sys.path.append(str(LIB))

from agentik_core import git_sweep_guard  # noqa: E402

SEED_QUOTED = 2026121501
SEED_HEREDOC = 2026121502
COUNT = 600

# R6 (a) alphabet: every sweeping form, shell operators, escapes, whitespace, expansion
# sigils, parentheses and non-ASCII letters (no `<` so `<<` never enters a quoted value).
ALPHABET = (
    "git add -A",
    "git add -u",
    "git add --all",
    "git stage -A",
    "git commit -a",
    "git commit --all",
    "-am",
    ";",
    "&&",
    "||",
    "|",
    "&",
    "#",
    "\\",
    "\n",
    "\t",
    "$",
    "`",
    "(",
    ")",
    "é",
    "λ",
    "日本",
    " ",
    "fix",
    "src/a.py",
)

MIRROR_SWEEPS = (
    ("git add -A", "git add -A"),
    ("git add -u", "git add -u"),
    ("git add --all", "git add --all"),
    ("git add --update", "git add --update"),
    ("git add --no-ignore-removal", "git add --no-ignore-removal"),
    ("git stage -A", "git add -A"),
    ("git commit -a -m ok", "git commit -a"),
    ("git commit --all -m ok", "git commit --all"),
    ("git commit -am ok", "git commit -a"),
)

DELIMITERS = ("EOF", "MSG", "END_BODY", "COMMIT_NOTE", "D9")


def _encode_bytes(s: str) -> int:
    return len(s.encode("utf-8", "surrogatepass"))


def _quote_value(raw: str, style: str) -> str:
    if style == "single":
        # Single-quoted text cannot contain a raw apostrophe; ALPHABET holds none.
        return "'" + raw + "'"
    # Double-quoted text: escape backslashes and double quotes so closing quote stays intact.
    escaped = raw.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped + '"'


def _random_piece(rng: random.Random, *, allow_newline: bool = True) -> str:
    pool = ALPHABET if allow_newline else tuple(t for t in ALPHABET if "\n" not in t)
    k = rng.randint(1, 14)
    out = "".join(rng.choice(pool) for _ in range(k))
    return out or "msg"


def _build_quoted_case(rng: random.Random, idx: int):
    form = idx % 5
    allow_nl = (idx % 3 != 0)
    style1 = "single" if rng.random() < 0.5 else "double"
    val1 = _random_piece(rng, allow_newline=allow_nl)
    q1 = _quote_value(val1, style1)
    prefix = rng.choice(("git commit", "git -C repo commit", "git --no-pager commit"))
    tail = rng.choice(("", " src/app.py", " -- path/to/file.py"))
    if form == 0:
        line = f"{prefix} -m {q1}{tail}"
    elif form == 1:
        line = f"{prefix} --message {q1}{tail}"
    elif form == 2:
        line = f"{prefix} --message={q1}{tail}"
    elif form == 3:
        # `-m` joined directly to its quoted value; keep non-empty raw text so the shell word
        # after quote removal is `-m<msg>`, not bare `-m`.
        line = f"{prefix} -m{q1}{tail}"
    else:
        style2 = "double" if style1 == "single" else "single"
        val2 = _random_piece(rng, allow_newline=allow_nl)
        q2 = _quote_value(val2, style2)
        line = f"{prefix} -m {q1} -m {q2}{tail}"

    sep = ";" if (idx % 2 == 0) else "&&"
    sweep_cmd, expected = MIRROR_SWEEPS[idx % len(MIRROR_SWEEPS)]
    mirror = f"{line} {sep} {sweep_cmd}"
    return line, mirror, expected


def _build_heredoc_case(rng: random.Random, idx: int):
    delim = DELIMITERS[idx % len(DELIMITERS)]
    kind = idx % 5
    dash = (kind == 4)
    if kind == 0:
        spec = delim
        unquoted = True
    elif kind == 1:
        spec = f"'{delim}'"
        unquoted = False
    elif kind == 2:
        spec = f'"{delim}"'
        unquoted = False
    elif kind == 3:
        spec = f"\\{delim}"
        unquoted = False
    else:
        sub = (idx // 5) % 4
        if sub == 0:
            spec = f"-{delim}"
            unquoted = True
        elif sub == 1:
            spec = f"-'{delim}'"
            unquoted = False
        elif sub == 2:
            spec = f'-"{delim}"'
            unquoted = False
        else:
            spec = f"-\\{delim}"
            unquoted = False

    n_lines = rng.randint(1, 8)
    raw_chunk = "\n".join(_random_piece(rng, allow_newline=True) for _ in range(n_lines))
    body_lines = []
    for phy in raw_chunk.split("\n"):
        if unquoted and phy.endswith("\\"):
            phy = phy + "x"
        check_line = phy.lstrip("\t") if dash else phy
        if check_line == delim:
            phy = phy + "_body"
        if dash:
            phy = ("\t" * rng.randint(1, 3)) + phy
        body_lines.append(phy)

    end_line = ("\t" * rng.randint(1, 2) + delim) if dash else delim
    space = " " if (idx % 2 == 1) else ""
    tail = rng.choice(("", " src/app.py"))
    opener = f"git commit -F - <<{spec[:1] if dash else ''}{space}{spec[1:] if dash else spec}{tail}"
    if dash:
        # `<<-` may have optional space after `-`, never between `<<` and `-`.
        opener = f"git commit -F - <<-{space}{spec[1:]}{tail}"
    else:
        opener = f"git commit -F - <<{space}{spec}{tail}"
    line = "\n".join([opener, *body_lines, end_line])
    sweep_cmd, expected = MIRROR_SWEEPS[idx % len(MIRROR_SWEEPS)]
    mirror = f"{line}\n{sweep_cmd}"
    return line, mirror, expected


class SweepGuardPropertyTest(unittest.TestCase):
    def test_r6_quoted_messages_pass_and_mirrors_refuse(self):
        rng = random.Random(SEED_QUOTED)
        checked = 0
        for idx in range(COUNT):
            line, mirror, expected = _build_quoted_case(rng, idx)
            while _encode_bytes(mirror) > git_sweep_guard.MAX_BYTES:
                line, mirror, expected = _build_quoted_case(rng, idx)
            self.assertLessEqual(_encode_bytes(line), git_sweep_guard.MAX_BYTES)
            self.assertLessEqual(_encode_bytes(mirror), git_sweep_guard.MAX_BYTES)
            got = git_sweep_guard.check(line)
            self.assertIsNone(
                got,
                f"quoted pass failed: seed={SEED_QUOTED} index={idx} got={got!r} line={line!r}",
            )
            mgot = git_sweep_guard.check(mirror)
            self.assertIsNotNone(
                mgot,
                f"quoted mirror passed: seed={SEED_QUOTED} index={idx} mirror={mirror!r}",
            )
            self.assertEqual(
                mgot.split(":")[0],
                expected,
                f"quoted mirror wrong sweep: seed={SEED_QUOTED} index={idx} "
                f"got={mgot!r} want={expected!r} mirror={mirror!r}",
            )
            checked += 1
        self.assertGreaterEqual(checked, 500)

    def test_r6_heredoc_bodies_pass_and_mirrors_refuse(self):
        rng = random.Random(SEED_HEREDOC)
        checked = 0
        for idx in range(COUNT):
            line, mirror, expected = _build_heredoc_case(rng, idx)
            while _encode_bytes(mirror) > git_sweep_guard.MAX_BYTES:
                line, mirror, expected = _build_heredoc_case(rng, idx)
            self.assertLessEqual(_encode_bytes(line), git_sweep_guard.MAX_BYTES)
            self.assertLessEqual(_encode_bytes(mirror), git_sweep_guard.MAX_BYTES)
            got = git_sweep_guard.check(line)
            self.assertIsNone(
                got,
                f"heredoc pass failed: seed={SEED_HEREDOC} index={idx} got={got!r} line={line!r}",
            )
            mgot = git_sweep_guard.check(mirror)
            self.assertIsNotNone(
                mgot,
                f"heredoc mirror passed: seed={SEED_HEREDOC} index={idx} mirror={mirror!r}",
            )
            self.assertEqual(
                mgot.split(":")[0],
                expected,
                f"heredoc mirror wrong sweep: seed={SEED_HEREDOC} index={idx} "
                f"got={mgot!r} want={expected!r} mirror={mirror!r}",
            )
            checked += 1
        self.assertGreaterEqual(checked, 500)

    def test_r6_runs_well_under_three_seconds(self):
        t0 = time.process_time()   # not the load's nor another process's
        self.test_r6_quoted_messages_pass_and_mirrors_refuse()
        self.test_r6_heredoc_bodies_pass_and_mirrors_refuse()
        self.assertLess(time.process_time() - t0, 3.0)


if __name__ == "__main__":
    unittest.main()
