"""Packet lc2-session-lines: the reader against the suite's file of shell lines.

`scripts/shell-lines.json` is agentik-commons' file (its GUIDE §6), placed by its `scripts/sync`:
shell lines, each with the commands it `holds`, which real shells answered there. Here no line is
run: `commands` reads each one, and what it names is compared with `holds`. Where the reader is
known to differ, `KNOWN` says how and why; a difference it does not hold is red, and so is one
it holds that is no longer so.
"""
import json
from pathlib import Path

import pytest

from claude_session.shellreader import commands

FILE = Path(__file__).resolve().parents[1] / "scripts" / "shell-lines.json"
SCHEMA = "agentik.shell-lines/1"
HERE = "/lc2/repo"
ENV = {"HOME": "/lc2/home"}

# An entry's id: (missed, extra, reason). `missed` is each held command the reader does not name,
# `extra` each one it names that is not held. The reason says in one line what the reader does,
# or `not known`, and names each `Unread.why` the line gives, in backticks.
KNOWN = {
    "dollar-quoted": (
        [["mimzo", "it's"], ["zanby", "two"]], [],
        "`split`: `_mask` and the lexer read `$'...'` as a plain quote, in which a backslash "
        "escapes nothing, so a later quote never closes and no command is given"),
    "here-string-script": (
        [["mimzo", "one"], ["zanby", "two"]], [],
        "`piped`: `_walk` gives a here-string that is a shell's script as a part not read, and "
        "never walks it"),
    "sh-c-nested": (
        [["zanby", "two"]], [],
        "`below`: `_walk` follows a first-level shell's script alone, and gives the script of "
        "a shell inside it as a part not read"),
    "empty-words": (
        [["mimzo", "", "one", ""]], [["mimzo", "", "one"]],
        "`_walk` drops a command's last word when it is empty with its backticks stripped, "
        "meant for a lone closing backtick, and an empty word is dropped too"),
    "redirect-after": (
        [["zanby", "two", "3"]], [["zanby", "two"]],
        "`_commands` takes a word of digits before a redirection as its descriptor, and cannot "
        "tell `3 >` from `3>`, since the lexer keeps no blank"),
}


def _differences(data, known):
    """Each way the reader and the file differ other than `known` says, one string each."""
    if data.get("schema") != SCHEMA:
        return [f"the file: its schema is not {SCHEMA}"]
    if not data.get("lines") or not data.get("words"):
        return ["the file: no lines, or no words"]
    found = []
    for entry in data["lines"]:
        name, held = entry["id"], {tuple(h) for h in entry["holds"]}
        try:
            cmds, unread = commands(entry["line"], HERE, ENV)
        except Exception as e:            # red, listed or not
            found.append(f"{name}: the reader raised {type(e).__name__}")
            continue
        read = {(c.name, *c.args) for c in cmds if c.name in data["words"]}
        missed, extra = held - read, read - held
        says = f"missed {sorted(missed)}, extra {sorted(extra)}"
        if name not in known:
            if missed or extra:
                found.append(f"{name}: not listed: {says}")
            continue
        its_missed, its_extra, reason = known[name]
        if not missed and not extra:
            found.append(f"{name}: listed, and reads right")
        elif missed != set(map(tuple, its_missed)) or extra != set(map(tuple, its_extra)):
            found.append(f"{name}: listed otherwise: {says}")
        if not reason.strip() or "\n" in reason:
            found.append(f"{name}: its reason is not one line")
        found += [f"{name}: its reason does not name `{why}`"
                  for why in sorted({u.why for u in unread}) if f"`{why}`" not in reason]
    ids = {entry["id"] for entry in data["lines"]}
    return found + [f"{name}: listed, and not in the file" for name in known if name not in ids]


def test_the_placed_file():
    assert _differences(json.loads(FILE.read_text(encoding="utf-8")), KNOWN) == []


# ---- the comparison can fail, on made-up entries (R5) -------------------------------------

ONE, TWO = ["plim", "one"], ["frob", "two"]
DEEP = "echo " + "$(" * 40 + "plim one" + ")" * 40       # nested past the reader's bound


def _file(line, *holds, **over):
    return {"schema": SCHEMA, "words": ["plim", "frob"],
            "lines": [{"id": "made", "line": line, "holds": list(holds)}], **over}


@pytest.mark.parametrize("line, holds", [
    ("plim one; frob two", [TWO, ONE]),                  # in any order
    ("plim one; plim one", [ONE]),                       # a repeat
    ("plim one", [ONE, ONE]),
    ("echo frob; plim one >out", [ONE]),                 # a name that is none of `words`
    ("bash -c 'plim one' && frob two", [ONE, TWO]),      # level 1
    ("cat <<EOF\nfrob two\nEOF\nplim one", [ONE]),       # an `Unread`, and reads right
    ("echo plim one", []),
])
def test_a_line_that_reads_right(line, holds):
    assert _differences(_file(line, *holds), {}) == []


@pytest.mark.parametrize("line, holds, says", [
    ("plim one", [ONE, TWO], "missed [('frob', 'two')], extra []"),
    ("plim one; frob two", [ONE], "missed [], extra [('frob', 'two')]"),
    ("plim one; frob two", [], "missed [], extra [('frob', 'two'), ('plim', 'one')]"),
    ("plim one 2", [ONE], "missed [('plim', 'one')], extra [('plim', 'one', '2')]"),
    ("sh <<< 'plim one'", [ONE], "missed [('plim', 'one')], extra []"),
])
def test_a_difference_not_listed(line, holds, says):
    assert _differences(_file(line, *holds), {}) == [f"made: not listed: {says}"]


@pytest.mark.parametrize("missed, extra, right", [
    ([TWO], [ONE], True),
    ([], [ONE], False),                                  # a missed one left out
    ([TWO], [], False),                                  # an extra one left out
    ([TWO, ONE], [ONE], False),                          # one missed too many
    ([TWO], [ONE, TWO], False),                          # one extra too many
    ([ONE], [TWO], False),                               # each in the other's place
    ([], [], False),
])
def test_a_listed_difference_is_exact(missed, extra, right):
    says = "made: listed otherwise: missed [('frob', 'two')], extra [('plim', 'one')]"
    found = _differences(_file("plim one", TWO), {"made": (missed, extra, "why")})
    assert found == ([] if right else [says])


def test_a_listed_line_that_reads_right():
    for listed in (([], [], "why"), ([TWO], [], "why")):
        found = _differences(_file("plim one", ONE), {"made": listed})
        assert found == ["made: listed, and reads right"]


def test_a_listed_id_that_is_not_there():
    found = _differences(_file("plim one", ONE), {"gone": ([TWO], [], "why")})
    assert found == ["gone: listed, and not in the file"]


@pytest.mark.parametrize("reason, found", [
    ("`piped`: why", []),
    ("piped: why", ["made: its reason does not name `piped`"]),
    ("`piped`:\nwhy", ["made: its reason is not one line"]),
    (" ", ["made: its reason is not one line", "made: its reason does not name `piped`"]),
])
def test_a_listed_reason(reason, found):
    listed = {"made": ([ONE], [], reason)}
    assert _differences(_file("sh <<< 'plim one'", ONE), listed) == found


@pytest.mark.parametrize("known", [{}, {"made": ([ONE], [], "why")}])
def test_a_line_the_reader_raises_on_is_red_listed_or_not(known):
    assert _differences(_file(DEEP, ONE), known) == ["made: the reader raised _Bound"]


@pytest.mark.parametrize("over, found", [
    ({"lines": []}, "the file: no lines, or no words"),
    ({"words": []}, "the file: no lines, or no words"),
    ({"schema": "agentik.shell-lines/2"}, f"the file: its schema is not {SCHEMA}"),
    ({"schema": None}, f"the file: its schema is not {SCHEMA}"),
])
def test_a_file_with_nothing_to_read(over, found):
    assert _differences(_file("plim one", ONE, **over), {}) == [found]
