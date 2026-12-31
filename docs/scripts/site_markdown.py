"""Markdown shared by the structure check and generated source index."""
import re

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
DEFINITION = re.compile(r"^\[\^([^\]\s]+)\]:")


def outside_fences(text):
    """Return numbered lines without examples, preserving inline paths for the index."""
    marker = ""
    for n, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if marker:
            if match and match[1].startswith(marker) and not match[2].strip():
                marker = ""
        elif match and (match[1].startswith("~") or "`" not in match[2]):
            marker = match[1]
        else:
            yield n, line


def definitions(lines):
    """Keep each definition with its indented Markdown continuation lines."""
    key = None
    body = []
    start = 0
    for n, line in lines:
        if key is not None:
            if line.startswith(("    ", "\t")):
                body.append(line)
                continue
            if not line.strip():
                continue
            yield start, key, "\n".join(body)
            key = None
        match = DEFINITION.match(line)
        if match:
            start, key, body = n, match[1], [line]
    if key is not None:
        yield start, key, "\n".join(body)
