"""Read the runner reply, separate its report and publish the narrative."""
import json
from pathlib import Path
import re
import sys

from respeak_io import replace_bytes

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def fences(t):
    """The (start, end) span of each fenced block, opening line to closing line."""
    out, pos, opened = [], 0, None
    for line in t.splitlines(True):
        m = FENCE.match(line)
        if opened is None and m:
            opened = (pos, m.group(1))
        elif opened is not None and re.match(r" {0,3}%s%s*[ \t]*$" % (re.escape(opened[1]), re.escape(opened[1][0])), line.rstrip("\r\n")):
            out.append((opened[0], pos + len(line.rstrip("\n"))))
            opened = None
        pos += len(line)
    if opened is not None:
        out.append((opened[0], len(t)))
    return out


def in_fence(t, i):
    return any(a <= i < b for a, b in fences(t))

# Technical mode: the agent's edit report at the reply's end, below a thematic
# break with no heading after it, is for its caller: it goes to stderr, never
# into the file (wish-list n22). A report line with no break above it is
# narrative and stays, as does any report in another mode, or in a file whose
# source has such a line of its own. A reply that is only a report fails.
report_line = re.compile(r"^[*_ \t]*(?:edit|editorial) report\b", re.M | re.I)
report = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*\n\s*" + report_line.pattern, re.M | re.I)
# A heading is a `#` line, or a setext title: a paragraph's last line
# underlined with `=` or `-` (review 2 F1). A line of a list item or a quote
# is no paragraph's, so a `---` below it is a thematic break (wish-list n24).
atx = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")
underline = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")
# A line no paragraph runs through: a break, a fence, or an ATX heading ends
# the paragraph above it; a list item or a quote holds the lines below it.
ends_above = re.compile(r" {0,3}(?:(?:-[ \t]*){3,}$|(?:\*[ \t]*){3,}$|(?:_[ \t]*){3,}$|`{3,}|~{3,}|#{1,6}(?:[ \t]|$))")
item = re.compile(r" {0,3}(?:[-*+](?:[ \t]|$)|>)")
numbered = re.compile(r" {0,3}(\d{1,9})[.)](?:[ \t]|$)")
# A line indented less than four columns; one indented four spaces or a tab
# is a code line or a list item's continuation (review 1 F1).
unindented = re.compile(r" {0,3}\S")


def headings(t, start):
    """The offset of each heading line at or after `start`."""
    lines, pos = [], 0
    for line in t.split("\n"):
        lines.append((pos, line))
        pos += len(line) + 1
    for i, (at, line) in enumerate(lines):
        if at < start:
            continue
        if atx.match(line):
            yield at
        elif i + 1 < len(lines) and underline.match(lines[i + 1][1]) and setext(lines, i):
            yield at


def setext(lines, i):
    """True when line `i`, above an underline, ends a paragraph: walking up
    to a blank line, a break, a fence or a heading meets no list item or
    quote (a numbered item interrupts a paragraph only from 1). Line `i`
    itself is indented less than four columns, as before n24; an indented
    line that starts a run is a code line, and the paragraph begins below it."""
    if not unindented.match(lines[i][1]):
        return False
    for j in range(i, -1, -1):
        line = lines[j][1]
        top = j == 0 or not lines[j - 1][1].strip()
        if not line.strip() or ends_above.match(line):
            return j < i
        n = numbered.match(line)
        if item.match(line) or (n and (top or n.group(1) == "1")):
            return False
        if top:
            return True
    return True


def extract(src: str, dest: str, err_log: str, status: str, account_re: str,
            source: str, mode: str) -> None:
    account = re.compile(account_re, re.I)
    raw = Path(src).read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        data, parse_error = None, e
    result = data.get("result") if data else None
    if result is None and data is not None and "response" in data:
        result = data.get("response", "")
    if not isinstance(result, str):
        result = ""
    agy_status = data.get("status") if data is not None else None
    agy_failed = agy_status is not None and str(agy_status).upper() != "SUCCESS"
    failed = status != "0" or (data is not None and (
        data.get("is_error") is True or agy_failed or (
            "response" not in data and data.get("subtype", "success") != "success")))
    if failed:
        try:
            err_lines = Path(err_log).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            err_lines = []
        # The result, the runner's stderr, then the raw stdout whether or not
        # it parsed as JSON: a plain-text limit line is still the account's.
        line = next((part for part in result.splitlines() + err_lines + raw.splitlines()
                     if account.search(part)), None)
        if line is not None:
            sys.stderr.write("respeak-render: account failure: %s\n" % line.strip())
            sys.exit(4)
        if status == "0":
            first = next((part for part in result.splitlines() if part.strip()), "(no result)")
            sys.stderr.write("respeak-render: the runner reported an error (is_error %s, subtype %s): %s\n"
                             % (data.get("is_error"), data.get("subtype"), first.strip()))
        sys.exit(2)
    if data is None:
        sys.stderr.write(f"respeak-render: could not parse the runner output as JSON: {parse_error}\n")
        sys.exit(2)
    if not result.strip():
        sys.stderr.write("respeak-render: no non-empty string .result in the runner output\n")
        sys.exit(2)
    source_bytes = Path(source).read_bytes()
    source_text = source_bytes.decode("utf-8", errors="replace")
    marker = re.match(r"\s*\U0001F4E3[^\n]*\n+", result)
    m = None if marker else re.search(r"^(?:---|#)", result, re.M)
    if m and re.match(r"\s*(?:---|#)", source_text):
        result = result[m.start():]
    # The agent opens with an activation marker for interactive readers; a
    # rendered file does not want it, nor the closing lines it writes for its caller.
    result = result[marker.end():] if marker else result
    if mode == "technical" and not report_line.search(source_text):
        # CRLF line ends are read as LF (review 2 F3); the cut, a line start, is
        # mapped back to the reply by its line count.
        lf = result.replace("\r\n", "\n")
        # A front matter (the reply's first line is `---`) is never the break,
        # its closing `---` included (review 2 F2): the search starts below it.
        front = re.match(r"---[ \t]*\n(?:[^\n]*\n)*?(?:---|\.\.\.)[ \t]*(?:\n|\Z)", lf)
        for m in report.finditer(lf, front.end() if front else 0):
            if in_fence(lf, m.start()) or any(
                    not in_fence(lf, h) for h in headings(lf, m.end())):
                continue
            sys.stderr.write("respeak-render: the runner's report, kept out of the file:\n%s\n"
                             % lf[m.start():].strip("\n"))
            cut = sum(len(part) + 1 for part in result.split("\n")[:lf.count("\n", 0, m.start())])
            result = re.sub(r"(\r?\n)(?:\r?\n)*\Z", r"\1", result[:cut])
            if not result.strip():
                sys.stderr.write("respeak-render: the runner's reply holds only its report, no narrative\n")
                sys.exit(2)
            break
    closing = re.compile(r"\n+(?:gate: \d+ banned terms? removed from source"
                         r"|config: approximated from files \(no resolved block\))\s*\Z")
    while closing.search(result):
        result = closing.sub("", result)
    # Technical mode: a fenced block that differs from the source's only in
    # whitespace is put back byte for byte (wish-list n22); any other change stays
    # for the verifier to see.
    if mode == "technical":
        have, want = fences(result), fences(source_text)
        if len(have) == len(want):
            for (a, b), (c, d) in reversed(list(zip(have, want))):
                r, w = result[a:b], source_text[c:d]
                if r != w and "".join(r.split()) == "".join(w.split()):
                    result = result[:a] + w + result[b:]
    source_newline = source_bytes.endswith(b"\n")
    result = result.rstrip("\n") + ("\n" if source_newline else "")
    replace_bytes(dest, result.encode("utf-8"))


if __name__ == "__main__":
    try:
        extract(*sys.argv[1:])
    except (OSError, UnicodeError) as exc:
        sys.exit(f"respeak-render: {exc}")
