#!/usr/bin/env python3
"""hygiene: the public-hygiene scan (conventions section 6, overhaul-r1 section 5).

Scans the working tree of a repo (`git ls-files -co --exclude-standard`: the
tracked and untracked-not-ignored regular files and symlinks) for pattern groups
and prints counts only, never a matched line: an uncommitted file is
scanned before its commit, an ignored one never. Each file's path is a scanned
line of that file, for every group; a symlink is its path and its target
(`readlink`), never the target's content. A file over 4 MiB is streamed in 1 MiB
chunks, cut at a line boundary (a longer line carried at most 64 KiB, then kept
by a 4 KiB overlap), with the first chunk's codec, and counted as `oversize`
(ADV11-3): every byte is scanned, memory stays bounded. A file starting with a UTF-16
BOM, or whose first 8 KB have NULs on 90% or more of the odd or the even bytes
(not both), is decoded as UTF-16 and scanned as text. Else a file whose first
8 KB hold a NUL is binary: it is scanned for the in-file `home`, `secret` and
`email` patterns only (ADV10-17), over its printable runs of 8 or more bytes (as
`strings` would), one line per run; the private list's rows scan those runs too, and
a row no run matches scans its whole content, decoded as UTF-8 with bad bytes
replaced, one line per file (per chunk when streamed; packet h2). `.hygiene-allow` lists
exceptions, one per line: `<path-glob>: <group>[,<group>]`, `#` comments; a
glob's `*` stays inside one path segment; a `secret` exception outside
`tests/fixtures/` is a usage error. Under `history/sittings/` (charters are
records) the `sibling` group is not evaluated; the rest still scan there.
`secret` is matched case-sensitively, the others ignore case. `secret` holds
token shapes alone (keys by their vendor's prefix, a JWT, a key block's first
line, a payment key, a webhook's URL); a URL's userinfo, a `password=` assignment,
a bearer or basic header and a key block's body are left to the issue reporter's
own scrub, since in a tree's scan they would hit code.

A pattern of SHAPES counts a match only where its test keeps it, so a value that
names no one is no hit: `home` reads a Linux `/home/<user>` or Windows
`<drive>:\\Users\\<user>` folder unless the user is a made-up or stock one
(PLACEHOLDER_USERS); `lan` reads a dotted quad outside loopback, `0/8`, RFC 1918,
RFC 5737, the benchmark range, multicast and reserved space and not shaped as a
version (three one-digit parts), and an IPv6 ULA or link-local address with a host
part (RFC 3849's documentation range is neither); `email` reads an address with no
dotted domain only where an address stands (in angle brackets, after `ssh`, `scp`,
`sftp`, `rsync` or `mosh`, or before a remote path), never on a reserved host
(`example`, `.invalid`, `.test`, `localhost`) or a one-letter one (a fixture's). `lan` also reads `.lan`,
`.internal`, `.home.arpa` and `.ts.net` host names, and `email` an address spelled
out with `(at)` and `(dot)`. `account` holds an account's public identifiers: an AWS ARN's
account id, an age recipient, an SSH public key.

The `renamed` group (agentik-r1 section 6.1) finds the names the tools had before
agentik-r1 as whole names, never inside a longer word or slug (a URL that runs on
past a tool name is not an old id), in the live files only: outside `design/`,
`bugs/` and `history/`, and not a `NICE_TO_HAVE.md` or a `CHANGELOG*` at any depth. Under `history/` the
live files are those a start line reads: `history/sessions/PROMPT-*`,
`history/sessions/BRIEF-*`, and the newest charter of each running chain. A
charter is `history/sittings/<YYYY-MM-DD>-<n>[-<chain>].md`. A repo declares its
running chains in `.hygiene-live` at its root, one chain per line (`#` comments
and blank lines skipped, `-` for the unsuffixed chain); per declared chain the
greatest (date, n) is the newest, n compared as an integer. No file, or no
line, means no charter is live; a line holding a `/` or a space exits 2.
Its verb pattern wants a lowercase verb; the rest ignore case.

The `records` group (hq design/28 section 3 item 10) is judged by path alone. A repo
declares its working records out with the line `records: out` in `.hygiene-allow`: a
line as `str.splitlines` cuts it, equal to that text but for trailing white space,
the rule `scripts/agentik_records.py` reads it by. That line is no allow row; any other
line naming the group `out`, and any row naming `records`, is a bad entry (exit 2), so
the scanner and the resolver never differ on a line in silence. In a tree that declares
(the working `.hygiene-allow`, the one at `HEAD` or the `--allow` file), each scanned
path under a record name is one `records` line that no row excuses: `history/`,
`design/packets/`, `bugs/`, `HANDOFF.md`, `NICE_TO_HAVE.md`, `OPEN-QUESTIONS.md`,
`relay/queue.yaml` and `.hygiene-live`, each at the root, the names case-folded (a
case-blind file system holds `History/` as `history/`). Under `--commits` each path a
commit adds or modifies under a record name is one line where the tip or the base
declares (each read from its `.hygiene-allow` blob, the base being the range's negative
revisions), a merge's against its first parent (`git diff-tree`; its diff is still
never scanned for the other groups); a removal is none; a base that declares with a tip
that does not is one more line, on `.hygiene-allow`, so the push it would refuse cannot
switch the guard off. Read for the declaration alone, an allow file never fails a scan:
an entry that is no regular file (a symlink) declares nothing, and bytes that are not
UTF-8 decode as the resolver's (`surrogateescape`); the read as rows fails as before.
The group shows only where the scan declares.

This file holds the generic groups only: patterns that name nobody. The terms
private to one owner (a name, a host, a domain, a private repo) live outside the
repo, in the private list: `$AGENTIK_HYGIENE_PRIVATE` when set and not empty,
else `${XDG_CONFIG_HOME:-$HOME/.config}/agentik/hygiene-private.tsv`. It is UTF-8,
one `group<TAB>regex` per line; `#` comments and blank lines are skipped. Its
patterns are compiled case-insensitively and multiline (`^` and `$` meet a line's
edges, inside a binary's content too) and scanned as the in-file ones; a row
that opens with an unanchored `.*` (after an optional leading flags group such
as `(?i)`), or ends with one, searches without it, never under DOTALL: a search
tries every start and `.` may match nothing, so a line holds a match of the one
exactly when it holds one of the other, and such a row costs a literal's time,
never the square of a long line (packet h2-hygiene-binary); a group
it names that this file lacks is a new group, one this file has gains the
patterns. A regex from the list is never printed, not even in an error: a bad
line is reported by its number. An absent list prints one stderr line and the
scan runs on the generic groups; `--require-private` makes an absent or
unreadable list, or one holding no term, exit 2 with one line naming it, nothing
scanned (packet h2).

`--json` gives each group `lines` and `files`, every hit with the allowlisted
ones, and `outside_lines` and `outside_files`, the hits outside the allowlist
only (a `renamed` count of 0 reads `outside_files`); then the outside rows in
`files`, `hits_outside_allowlist` and `oversize`. The text table shows `lines`
and `files`, then the outside rows.

`--commits RANGE` scans a git revision range instead of the tree (packet h1), so a
term a branch adds and a later commit removes is red before its merge. Each
commit's added lines (`git log -p`, streamed, never held whole; a line over 1 MiB
comes in pieces, each led by the last 4 KiB of the one before, counted once and in
`oversize`) count on their path under the path rules above, and a new file's path
is a line; a removed or context line never counts. A binary's new blob is scanned
as the tree scan scans a binary. Each line of each message is scanned under every
group but `sibling` and `renamed` (public tool names); on a `Co-Authored-By:` or
`Signed-off-by:` line in the trailer block (the last paragraph, never the subject's)
the generic `email` patterns skip a no-reply address alone, read whole (a vendor's
`noreply@`, a forge's `<id>+<login>@users.noreply.github.com`), while a private list's row scans the whole line; its rows name
`(commit message)` and no allowlist row covers them. Each commit's author and
committer (name and address), each distinct one once, is one `identity` line on
`(commit identity)` unless an allow row `(commit identity)/<address-glob>: identity`
names its address; an identity with an empty address or one on a test's reserved
host (`example`, `.invalid`, `.test`) is no line, and the private list's rows scan its name and address instead. `renamed` reads live files and is not scanned on
history. The allowlist is the range tip's `.hygiene-allow` blob (none when the tip
has none), never the working tree's, unless `--allow` names a file: one policy for
every commit, so a row added and dropped inside the range blesses nothing; a range
naming more than one tip exits 2. Where `--repo` is a folder below its work tree's
top (a component), the allowlist and the declaration are that folder's blobs, the
diffs are that folder's alone and each path is named from it, as at a repo's top;
every commit's message is still scanned. A merge's message is scanned, never its diff:
what it brings is in the range or behind it. `commits` gives the number scanned,
the 12-hex shas with a hit outside the allowlist and, when any, in
`allowlist_changed` and one text line, those touching `.hygiene-allow`. Git runs
with `--no-replace-objects`, and in both modes without `GIT_DIR`, `GIT_WORK_TREE`
or `GIT_INDEX_FILE`. A range git cannot read, or a git that fails mid-stream,
exits 2: a cut stream is never clean. An empty value, or one opening `-`, is a
usage error.

Usage: hygiene [--json] [--allow FILE] [--repo DIR] [--require-private] [--commits RANGE]
Exit codes report the task, not the content (the agentik guide): 0 when no hit
lies outside the allowlist, 1 when one does (a check said no), 2 on usage, a bad
line in the allowlist or the private list, git failing, a file it cannot read
(one stderr line), any other error, or `--require-private` without a readable
list holding a term; `--help` prints the usage and exits 0. Stdlib only; one
file, its canonical copy in agentik-commons, vendored into each repo by
`scripts/sync` and pinned in `scripts/vendored.sha256`.

The patterns below are written so that this file does not match itself.
"""
import codecs
import fnmatch
import itertools
import json
import os
import re
import subprocess
import sys

# A short prefix that a longer word can hold starts a token only after a character that is no
# letter, or after a JSON escape (`\n`, `\r`, `\t` as two characters) or a percent-encoded `=`.
TOKEN_START = r"(?:(?<![A-Za-z])|(?<=\\[nrt])|(?<=%3[Dd]))"
# A JWT's match starts only where a base64url run starts, its `eyJ` within the run's first 32
# characters (after `my_`, a digit, an escape's letter, `3D`), so a long run is read a bounded
# number of times and not once for each `eyJ` in it.
JWT_START = r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{0,32}?"
GROUPS = (
    ("home", (r"/Users/[a-z]+", r"~/cod[e]/")),
    ("lan", (r"192\.168\.", r"\b10\.\d+\.\d+\.\d+",
             r"\b172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+",
             # an mDNS host, and a private network's (never a method, `.internal(`)
             r"\b[a-z0-9-]+\.(?:loca[l](?![\w.-])"
             r"|(?:la[n]|interna[l]|home\.arp[a]|ts\.ne[t])(?![\w(-]|\.[\w-]))")),
    ("sibling", (r"respea[k]", r"decision[s]",
                 r"claude-code-sessio[n]", r"claude-code-agent[s]")),
    ("secret", (r"sk-an[t]-[A-Za-z0-9_-]+", r"gh[p]_[A-Za-z0-9]{20,}",
                r"github_pa[t]_[A-Za-z0-9_]{20,}", r"AGE-SECRET-KE[Y]-1[0-9A-Z]{20,}",
                r"\bAKI[A][0-9A-Z]{16}\b", r"BEGI[N] [A-Z0-9 ]*PRIVATE KEY",
                r"gh[ousr]_[A-Za-z0-9]{20,}",
                JWT_START + r"ey[J][A-Za-z0-9_-]{10,}\.ey[J][A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}",
                r"xox[baprs]-[A-Za-z0-9-]{20,}", TOKEN_START + r"s[k]-[A-Za-z0-9]{20,}",
                TOKEN_START + r"s[k]-pro[j]-[A-Za-z0-9_-]{20,}", r"AIz[a][A-Za-z0-9_-]{35}",
                r"np[m]_[A-Za-z0-9]{36}", r"glpa[t]-[A-Za-z0-9_-]{20,}",
                TOKEN_START + r"h[f]_[A-Za-z0-9]{30,}",
                TOKEN_START + r"[sr]k_(?:liv[e]|tes[t])_[A-Za-z0-9]{16,}",
                r"hooks\.slac[k]\.com/services/[A-Z0-9]{8,}/[A-Z0-9]{8,}/[A-Za-z0-9]{16,}")),
    ("email", (r"\b[A-Za-z0-9._%+-]+[@][A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b",)),
    ("renamed", (r"(?<![\w-])claude-cod[e]-(?:session|decision[s]|respea[k]|agents)(?![\w-])",
                 r"agent-rela[y]", r"claude-sessio[n]",
                 r"claude-(?:api-agent|local|fanout|costs|agents)\b",
                 r"\blocalri[g]\b", r"\bagentrout[e]\b",
                 r"(?-i:`(?:relay|decision[s]) [a-z])")),
    # an account's public identifiers: an AWS account's ARN, an age recipient, an SSH public key
    ("account", (r"\barn:aw[s][\w-]*:[\w-]*:[\w-]*:\d{12}:",
                 r"\bag[e]1[ac-hj-np-z02-9]{58}(?![a-z0-9])",
                 r"\b(?:ssh-(?:ed25519|rsa|dss)|ecdsa-sha2-nistp\d+) AAA[A][0-9A-Za-z+/]{16,}")),
)
CASE_SENSITIVE = ("secret",)
# Hosts and addresses that name no one: reserved for documentation (RFC 2606, 5737, 6761).
RESERVED_HOST = re.compile(r"(?:^|\.)(?:example(?:\.(?:com|net|org))?|invalid|test|localhost)\Z",
                           re.IGNORECASE)
# A no-reply address, a vendor's or a forge's, made to be published.
# Read whole: a local part `noreply` or `no-reply`, or a forge's id-and-login address; a
# plus-addressed, dotted or look-alike private address still counts.
NOREPLY = re.compile(r"^no-?repl[y]@[^@]+$|^\d+\+[\w-]+@users\.norepl[y]\.github\.com$",
                     re.IGNORECASE)
# A test's reserved host, for a commit identity: RESERVED_HOST less `localhost`.
TEST_HOST = re.compile(r"(?:^|\.)(?:example(?:\.(?:com|net|org))?|invalid|test)\Z", re.IGNORECASE)
# The made-up and the stock users of a Linux or Windows home folder: they name no one.
PLACEHOLDER_USERS = frozenset((
    "a", "b", "x", "y", "u", "me", "you", "user", "username", "name", "someone", "somebody",
    "alice", "bob", "carol", "dave", "eve", "jdoe", "example", "owner", "dev", "developer",
    "code", "test", "tester", "demo", "runner", "ubuntu", "debian", "ec2-user", "admin",
    "node", "vscode", "codespace", "linuxbrew", "git", "app", "default", "public", "nobody",
    "guest", "foo", "bar", "baz"))


class Shape:
    """A pattern whose match is a hit only where `keep` accepts it, so a reserved or made-up
    value is none; it answers `search` and `finditer` as a compiled pattern does, so a group
    holds it beside its regex. With `needles`, a line holding none of them, case folded, is
    not searched: each match holds one, and a substring test costs a regex's tenth."""

    def __init__(self, pattern, keep, flags=re.IGNORECASE, needles=()):
        self.rx = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        self.keep, self.needles = keep, needles
        self.fold = any(n.lower() != n.upper() for n in needles)

    def holds(self, line):
        if not self.needles:
            return True
        text = line.lower() if self.fold else line
        for n in self.needles:
            if n in text:
                return True
        return False

    def finditer(self, line):
        if not self.holds(line):
            return iter(())
        return (m for m in self.rx.finditer(line) if self.keep(m))

    def search(self, line):
        if self.holds(line):
            for m in self.rx.finditer(line):
                if self.keep(m):
                    return m
        return None


def after(m, chars):
    """True where the match does not follow a word character or one of `chars`: a pattern's
    leading look-behind, kept out of the pattern so that its first character starts it."""
    return m.start() == 0 or not (m.string[m.start() - 1].isalnum()
                                  or m.string[m.start() - 1] in "_" + chars)


def home_user(m):
    """A home folder's user that is not made up or stock, the Linux one not inside a path."""
    if m.group(1) is not None and not after(m, ".~-"):
        return False
    if m.group(1) is None and not after(m, ""):
        return False
    return (m.group(1) or m.group(2)).lower() not in PLACEHOLDER_USERS


def public_v4(m):
    """A dotted quad that names a host: no loopback, `0/8`, RFC 1918 (the other rows'),
    RFC 5737 or benchmark range, no multicast, reserved or mask value, and no version's shape
    (`21.0.5.1`: three one-digit parts, as a public resolver's `8.8.8.8` too)."""
    if not after(m, "."):
        return False
    o = [int(x) for x in m.groups()]
    if max(o) > 255 or any(len(x) > 1 and x[0] == "0" for x in m.groups()):
        return False
    if all(len(x) == 1 for x in m.groups()[1:]):
        return False
    a, b, c = o[0], o[1], o[2]
    return not (a in (0, 10, 127) or a >= 224 or (a, b) == (192, 168)
                or (a == 172 and 16 <= b <= 31) or (a == 198 and b in (18, 19))
                or (a, b, c) in ((192, 0, 2), (198, 51, 100), (203, 0, 113), (192, 0, 0)))


def private_v6(m):
    """A ULA or link-local address with a host part: never the bare range (`fd00::`)."""
    text = m.group()
    return (after(m, ":") and ":::" not in text and ("::" in text or text.count(":") == 7)
            and bool(re.search(r"[1-9a-f]", m.group(2), re.IGNORECASE)))


SHAPES = (
    # a Linux or Windows home folder, as `/Users/` is the macOS one, unless its user is made up
    ("home", Shape(r"/hom[e]/([a-z_][\w.-]*)|[a-z]:(?:\\{1,2}|/)User[s](?:\\{1,2}|/)([a-z_][\w.-]*)",
                   home_user, needles=("/hom" + "e/", "user" + "s"))),
    # a dotted quad that names a host (CGNAT, link-local, public), as RFC 1918's rows do
    ("lan", Shape(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\w]|\.\d)", public_v4)),
    # an IPv6 ULA or link-local address
    ("lan", Shape(r"(f[cd][0-9a-f]{2}|f[e][89ab][0-9a-f])((?::[0-9a-f]{0,4}){2,7})(?![\w:])",
                  private_v6, needles=("fc", "fd", "fe"))),
    # an address with no dotted domain (`user@host`) where only an address stands: in angle
    # brackets, after an ssh-family command or in its URL (`ssh://`), or before a remote path
    # (`:~/x`, `:/x`, `:dir/x`); a
    # plugin's `name@marketplace` or a package's `name@tag` stands elsewhere
    # (at most ten options before the address: an unbounded run is quadratic on a line of
    # repeated `ssh -a `, review N6)
    ("email", Shape(r"(?:<|\b(?:ssh|sftp|scp|rsync)://|\b(?:ssh|scp|sftp|rsync|mosh)\s+(?:-\S+\s+(?:[^\s@-][^\s@]*\s+)?){0,10})"
                    r"[\w.%+-]+@([a-z][\w-]*)>?"
                    r"|(?<![\w.%+@/-])[\w.%+-]+@([a-z][\w-]*):(?:[~/]|[\w.-]+/)",
                    lambda m: len(m.group(1) or m.group(2)) > 1
                    and not RESERVED_HOST.search(m.group(1) or m.group(2))
                    and (m.group(0)[0] != "<" or m.group(0)[-1] == ">"), needles=("@",))),
    # an address spelled out against a scraper, with `(at)` and `(dot)`
    ("email", Shape(r"\b[\w.+-]+\s*[(\[{<]a[t][)\]}>]\s*[\w-]+"
                    r"(?:\s*[(\[{<]do[t][)\]}>]\s*[\w-]+)+", lambda m: True,
                    needles=("(a" + "t)", "[a" + "t]", "{a" + "t}", "<a" + "t>"))),
)
COMPILED = [(name, re.compile("|".join(pats), 0 if name in CASE_SENSITIVE else re.IGNORECASE))
            for name, pats in GROUPS] + list(SHAPES)
GROUP_NAMES = [name for name, _ in GROUPS]
PRIVATE_ENV = "AGENTIK_HYGIENE_PRIVATE"
PRIVATE_NAME = os.path.join("agentik", "hygiene-private.tsv")
GROUP_NAME = re.compile(r"[A-Za-z0-9_-]+\Z")
LEAD_FLAGS = re.compile(r"\(\?[aiLmsux]+\)")
ALL = None  # a text line is scanned for every group
BINARY_PROBE = 8192
UTF16_NUL = 0.9
READ_CAP = 4 * 1024 * 1024
CHUNK = 1024 * 1024
LINE_CARRY = 64 * 1024
OVERLAP = 4 * 1024
LAST_BREAK = re.compile(rb"[^\x20-\x7e\t][\x20-\x7e\t]*\Z")
RECORDS = ("history/sittings/",)
RECORDS_SKIP = ("sibling",)
LIVE_ONLY = ("renamed",)
NOT_LIVE_DIRS = ("design/", "bugs/", "history/")
NOT_LIVE_NAMES = ("NICE_TO_HAVE.md", "CHANGELOG*")
LIVE_BRIEFS = ("history/sessions/PROMPT-*", "history/sessions/BRIEF-*")
LIVE_FILE = ".hygiene-live"
UNSUFFIXED = "-"
CHARTER = re.compile(r"history/sittings/(\d{4}-\d{2}-\d{2})-(\d+)(?:-([^/]+))?\.md\Z")
BINARY_GROUPS = ("home", "secret", "email")  # their in-file patterns, over printable runs
PRIVATE_ONLY = ("the private list's rows",)  # a binary's whole content: the rows no run hit
GENERIC = {id(rx) for _, rx in COMPILED}
PRINTABLE_RUN = re.compile(rb"[\x20-\x7e\t]{8,}")
SECRET_ALLOW_ROOT = ["tests", "fixtures"]
USAGE = ("usage: hygiene [--json] [--allow FILE] [--repo DIR] [--require-private]"
         " [--commits RANGE]")
MESSAGE = "(commit message)"
MESSAGE_SKIP = ("sibling", "renamed")
TRAILER = re.compile(r"(?:co-authored-by|signed-off-by):", re.IGNORECASE)
# A commit's author and committer: one row per identity no allow row names, on this path
IDENTITY = "(commit identity)"
IDENTITY_GROUP = "identity"
SHORT = 12
ALLOW_FILE = ".hygiene-allow"
# hq design/28 section 3 items 5, 7 and 10: the one declaration, read as the resolver
# (`scripts/agentik_records.py`'s DECLARED) reads it, and the names it holds out of the tree
DECLARATION = "records: out"
OUT = "out"
RECORDS_GROUP = "records"
RECORD_DIRS = ("history/", "design/packets/", "bugs/")
RECORD_FILES = ("HANDOFF.md", "NICE_TO_HAVE.md", "OPEN-QUESTIONS.md", "relay/queue.yaml",
                LIVE_FILE)
RECORD_DIRS_FOLDED = tuple(n.casefold() for n in RECORD_DIRS)
RECORD_FILES_FOLDED = tuple(n.casefold() for n in RECORD_FILES)
# Git reads these before `-C`: a caller's would point it at another repo, work tree or
# index than `--repo`'s, so they leave its environment in both modes.
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
# Every git call of the range scan sees the objects as written: a local replace ref or
# graft would hide a commit the push still sends.
GIT = ("git", "--no-replace-objects", "-C")
START, END = b"\x00\x01", b"\x00\x02"
# The flags no config moves: quoting, signatures, colour, external diffs, textconv,
# renames, merges' diffs, the index width, prefixes, the root's diff, a relative
# diff, a submodule's inner diff, the output encoding.
LOG = ("-c", "core.quotePath=false", "-c", "log.showSignature=false", "log", "-p",
       "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--diff-merges=off",
       "--full-index", "--src-prefix=a/", "--dst-prefix=b/", "--root", "--no-relative",
       "--submodule=short", "--encoding=UTF-8",
       "--format=%x00%x01%H%x00%an%x00%ae%x00%cn%x00%ce%n%B%x00%x02")


class UsageError(Exception):
    pass


class NoPrivateList(Exception):
    pass


class Help(Exception):
    pass


class Failure(Exception):
    """A failed precondition (a file that cannot be read): one stderr line, exit 2."""


def why(exc):
    """A read error's reason, never the file's content."""
    if isinstance(exc, UnicodeDecodeError):
        return "not UTF-8"
    return getattr(exc, "strerror", None) or type(exc).__name__


def parse_args(argv):
    opts = {"json": False, "allow": None, "repo": ".", "require_private": False,
            "commits": None}
    seen = set()
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--json":
            opts["json"] = True
        elif arg == "--require-private":
            opts["require_private"] = True
        elif arg in ("--allow", "--repo", "--commits"):
            if arg in seen:
                raise UsageError("%s specified more than once" % arg)
            seen.add(arg)
            if i + 1 >= len(argv):
                raise UsageError("%s needs a value" % arg)
            if not argv[i + 1] or argv[i + 1].startswith("-"):
                if arg == "--commits":
                    raise UsageError("--commits needs a revision range, not empty or opening -")
                raise UsageError("%s needs a path (use ./ for a name starting with -)" % arg)
            opts[arg[2:]] = argv[i + 1]
            i += 1
        elif arg in ("-h", "--help"):
            raise Help()
        else:
            raise UsageError("unknown argument: %s" % arg)
        i += 1
    return opts


def private_path():
    """The private list's path: the env's, else the XDG config home's (shell `:-` rules)."""
    path = os.environ.get(PRIVATE_ENV)
    if path:
        return path
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, PRIVATE_NAME)


def unwild(regex, flags):
    """A private row compiled for search: without an unanchored leading `.*` (after an
    optional leading flags group) and an unanchored trailing `.*`, since `.*X` and `X.*`
    match somewhere in a line exactly when X does. Not `.*?`, `.+`, `^.*`, `.*$`, an
    escaped dot or a `.*` inside a group; never under DOTALL. A row whose stripped form
    does not compile keeps its own."""
    rx = re.compile(regex, flags)
    if rx.flags & re.DOTALL:
        return rx
    lead = LEAD_FLAGS.match(regex)
    head, body = (regex[:lead.end()], regex[lead.end():]) if lead else ("", regex)
    if body.startswith(".*") and body[2:3] not in ("?", "+", "*", "{"):
        body = body[2:]
    if body.endswith(".*"):
        dot = len(body) - 2
        slashes = len(body[:dot]) - len(body[:dot].rstrip("\\"))
        if slashes % 2 == 0:
            body = body[:dot]
    if head + body == regex:
        return rx
    try:
        return re.compile(head + body, flags)
    except re.error:
        return rx


def load_private(path, required):
    """[(group, compiled)] from the private list, in its order; one stderr line and []
    when it is absent (NoPrivateList when required or unreadable). Never prints a regex."""
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except FileNotFoundError:
        if required:
            raise NoPrivateList("no private list at %s; nothing scanned (--require-private)"
                                % path)
        sys.stderr.write("hygiene: no private list at %s; generic groups only\n" % path)
        return []
    except (OSError, UnicodeDecodeError):
        if required:
            raise NoPrivateList("the private list at %s is unreadable; nothing scanned"
                                " (--require-private)" % path)
        sys.stderr.write("hygiene: the private list at %s is unreadable; generic groups only\n"
                         % path)
        return []
    entries = []
    for n, line in enumerate(raw.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        group, sep, regex = line.partition("\t")
        group = group.strip()
        try:
            if not sep or not GROUP_NAME.match(group) or not regex:
                raise re.error("bad entry")
            entries.append((group, unwild(regex, re.IGNORECASE | re.MULTILINE)))
        except re.error:
            raise UsageError("%s:%d: bad entry (group<TAB>regex)" % (path, n)) from None
    if required and not entries:
        raise NoPrivateList("the private list at %s holds no term; nothing scanned"
                            " (--require-private)" % path)
    return entries


def git_env():
    return {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP}


def load_allow(path, required, known, strict):
    """Return [(glob, {groups})]; a missing default file is an empty list. A group not in
    `known` is a bad entry when `strict` (the private list loaded), else tolerated."""
    if not os.path.exists(path):
        if required:
            raise UsageError("allow file not found: %s" % path)
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Failure("cannot read the allow file %s: %s" % (path, why(exc))) from None
    return parse_allow(text, path, known, strict)


def git_out(repo, args, what):
    """A git call's stdout under the range scan's flags; its failure is a Failure naming
    `what` (git's stderr dropped)."""
    try:
        return subprocess.run(list(GIT) + [repo] + args, capture_output=True, check=True,
                              env=git_env()).stdout
    except OSError as exc:
        raise Failure("%s in %s: %s" % (what, repo, why(exc))) from None
    except subprocess.CalledProcessError as exc:
        raise Failure("%s in %s: exit %d" % (what, repo, exc.returncode)) from None


def range_ends(repo, rng):
    """(tip, [base, ...]) of the range: its one positive revision and its negative ones.
    A range naming more than one tip is a Failure: the allowlist is one reviewed policy."""
    out = git_out(repo, ["rev-parse", "--revs-only", "--end-of-options", rng, "--"],
                  "git log of the range failed: its tip does not resolve")
    revs = out.decode("ascii", "replace").split()
    tips = [t for t in revs if not t.startswith(("^", "-"))]
    if len(tips) != 1:
        raise Failure("the range names %d tips; its allowlist is one tip's" % len(tips))
    return tips[0], [b[1:] for b in revs if b.startswith("^")]


_PREFIX = {}


def prefix(repo):
    """`repo`'s folder from its work tree's top, `/`-ended, or "" at the top: the range scan
    reads the allowlist and declaration of the folder scanned, a repo's top or a component
    below it, and names its paths from that folder (row mr2-commons)."""
    if repo not in _PREFIX:
        out = git_out(repo, ["rev-parse", "--show-prefix"], "git rev-parse of the folder failed")
        _PREFIX[repo] = out.decode("utf-8", "surrogateescape").rstrip("\n")
    return _PREFIX[repo]


def allow_blob(repo, rev):
    """(text, label) of `.hygiene-allow` in commit `rev`, or (None, label) with no such path."""
    label = "%s:%s%s" % (rev[:SHORT], prefix(repo), ALLOW_FILE)
    entry = git_out(repo, ["ls-tree", "-z", "--full-tree", rev, "--", prefix(repo) + ALLOW_FILE],
                    "git ls-tree of the range's tip failed").split(b"\0")[0]
    if not entry:
        return None, label
    meta = entry.split(b"\t")[0].split()
    if meta[:2] != [b"100644", b"blob"] and meta[:2] != [b"100755", b"blob"]:
        raise Failure("cannot read the allow file %s: not a regular file" % label)
    blob = git_out(repo, ["cat-file", "blob", meta[2].decode("ascii")],
                   "git cat-file of the allow file failed")
    try:
        return blob.decode("utf-8"), label
    except UnicodeDecodeError as exc:
        raise Failure("cannot read the allow file %s: %s" % (label, why(exc))) from None


def load_allow_tip(repo, tip, known, strict):
    """The range tip's `.hygiene-allow` blob, parsed as `load_allow` parses a file; no
    such path at the tip is no row."""
    text, label = allow_blob(repo, tip)
    return [] if text is None else parse_allow(text, label, known, strict)


def declares(text):
    """True where an allow file's text declares its repo's records out: one of its lines,
    as `str.splitlines` cuts them, is `records: out` but for trailing white space. The
    resolver's rule, so the two readers never differ on a line."""
    return any(row.rstrip() == DECLARATION for row in text.splitlines())


def is_record(path):
    """True for a path under a record name of design/28 item 7, at the repo's root, the
    names case-folded: on a case-blind file system `History/` is `history/`."""
    folded = path.casefold()
    return folded.startswith(RECORD_DIRS_FOLDED) or folded in RECORD_FILES_FOLDED


def declared_file(path):
    """Whether a working allow file declares, read for the declaration alone: what is
    absent, no regular file or unreadable declares nothing, and its bytes decode as the
    resolver's (`surrogateescape`). It never fails a scan; the rows' read still does."""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as fh:
            return declares(fh.read().decode("utf-8", "surrogateescape"))
    except OSError:
        return False


def declared_blob(repo, rev):
    """Whether `.hygiene-allow` in commit `rev` declares, read for the declaration alone:
    no such path, an entry that is no regular file, or git failing declares nothing."""
    try:
        entry = git_out(repo, ["ls-tree", "-z", "--full-tree", rev, "--",
                               prefix(repo) + ALLOW_FILE], "git ls-tree failed").split(b"\0")[0]
        meta = entry.split(b"\t")[0].split()
        if meta[:2] not in ([b"100644", b"blob"], [b"100755", b"blob"]):
            return False
        blob = git_out(repo, ["cat-file", "blob", meta[2].decode("ascii")],
                       "git cat-file failed")
    except Failure:
        return False
    return declares(blob.decode("utf-8", "surrogateescape"))


def tree_declares(repo, allow):
    """True where the working `.hygiene-allow`, the one at HEAD or the `--allow` file
    (`allow`, or None) declares: removing the line in the working file alone keeps the
    guard on."""
    if declared_file(os.path.join(repo, ALLOW_FILE)):
        return True
    if allow is not None and declared_file(allow):
        return True
    head = subprocess.run(list(GIT) + [repo, "rev-parse", "--verify", "--quiet",
                                       "HEAD^{commit}"],
                          capture_output=True, env=git_env())
    return head.returncode == 0 and declared_blob(
        repo, head.stdout.decode("ascii", "replace").strip())


def merge_records(repo, rng):
    """[(short sha, path)] for each path a merge of the range adds or modifies against its
    first parent under a record name: a merge's diff is never scanned, but a record its
    resolution alone adds reaches the remote in its tree."""
    out = git_out(repo, ["rev-list", "--min-parents=2", "--end-of-options", rng, "--"],
                  "git rev-list of the range's merges failed")
    found = []
    for merge in out.decode("ascii", "replace").split():
        names = git_out(repo, ["diff-tree", "-z", "-r", "--no-renames", "--no-ext-diff",
                               "--no-textconv", "--name-status", "--no-commit-id"]
                        + (["--relative"] if prefix(repo) else [])
                        + [merge + "^1", merge], "git diff-tree of a merge failed")
        parts = names.split(b"\0")
        for status, path in zip(parts[0::2], parts[1::2]):
            path = path.decode("utf-8", "surrogateescape")
            if status[:1] != b"D" and is_record(path):
                found.append((merge[:SHORT], path))
    return found


def parse_allow(text, path, known, strict):
    entries = []
    for n, raw in enumerate(text.split("\n"), 1):
        if raw.rstrip() == DECLARATION:
            continue  # the declaration, no row
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        glob, sep, groups = line.rpartition(":")
        names = {g.strip() for g in groups.split(",") if g.strip()}
        glob = glob.strip()
        if sep and OUT in names:
            raise UsageError("%s:%d: bad entry (the declaration is the whole line `%s`)"
                             % (path, n, DECLARATION))
        if sep and RECORDS_GROUP in names:
            raise UsageError("%s:%d: bad entry (no row excuses a %s hit)"
                             % (path, n, RECORDS_GROUP))
        if not sep or not glob or not names or (strict and names - set(known)) or any(
                not GROUP_NAME.match(g) for g in names):
            raise UsageError("%s:%d: bad entry" % (path, n))
        parts = glob.split("/")
        if "secret" in names and (parts[:2] != SECRET_ALLOW_ROOT or len(parts) < 3):
            raise UsageError("%s:%d: a secret exception lies only under tests/fixtures/"
                             % (path, n))
        entries.append((glob, names))
    return entries


def glob_match(path, glob):
    parts, pats = path.split("/"), glob.split("/")
    return len(parts) == len(pats) and all(
        fnmatch.fnmatchcase(p, g) for p, g in zip(parts, pats))


def allowed(path, group, entries):
    return any(group in groups and glob_match(path, glob) for glob, groups in entries)


def files(repo):
    try:
        out = subprocess.run(
            [*GIT, repo, "ls-files", "-z", "--cached", "--others",
             "--exclude-standard"], capture_output=True, check=True, env=git_env()).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise UsageError("git ls-files failed in %s: %s" % (repo, exc))
    paths = {p for p in out.decode("utf-8", "surrogateescape").split("\0") if p}
    return sorted(p for p in paths if os.path.islink(os.path.join(repo, p))
                  or os.path.isfile(os.path.join(repo, p)))


def utf16(data):
    """The codec a UTF-16 file decodes with, or None: a BOM, or NULs on at
    least 90% of the odd or the even bytes of the probe (not both: all NUL is
    binary)."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"
    probe = data[:BINARY_PROBE]
    even, odd = probe[0::2], probe[1::2]
    if len(odd) < 2:
        return None
    even_nul = even.count(0) >= UTF16_NUL * len(even)
    odd_nul = odd.count(0) >= UTF16_NUL * len(odd)
    if odd_nul != even_nul:
        return "utf-16-le" if odd_nul else "utf-16-be"
    return None


def line_hits(line, names, rows, seen):
    """The groups a scanned line hits, each once. A text line: every row. A binary's
    printable run: the in-file rows of BINARY_GROUPS and every private row, a private row
    that hits going into `seen`. A binary's whole content: the private rows not in `seen`,
    which it then clears; so a private row counts on a buffer's runs or on its whole
    content, never both, and one occurrence once in its group (packet h2, round 1)."""
    hit = set()
    run = names is not ALL and names is not PRIVATE_ONLY
    for name, rx in rows:
        private = id(rx) not in GENERIC
        if names is PRIVATE_ONLY:
            if not private or id(rx) in seen:
                continue
        elif run and not private and name not in names:
            continue
        if name in hit and not (run and private):
            continue
        if rx.search(line):
            hit.add(name)
            if run and private:
                seen.add(id(rx))
    if names is PRIVATE_ONLY:
        seen.clear()
    return hit


def pieces(buf, binary):
    """The scanned lines of a whole buffer: a text's lines, or a binary's printable runs
    and then its whole content, for the private rows a run missed (`line_hits`)."""
    if binary:
        return [(m.group().decode("ascii"), BINARY_GROUPS) for m in PRINTABLE_RUN.finditer(buf)
                ] + [(buf.decode("utf-8", "replace"), PRIVATE_ONLY)]
    return [(line, ALL) for line in buf.splitlines()]


def stream(full):
    """An oversize file's lines, CHUNK at a time: each buffer is cut after its last line
    break (a text's newline, a binary's non-printable byte), so no line or run is split;
    a carry past LINE_CARRY is scanned and only its last OVERLAP kept."""
    with open(full, "rb") as fh:
        yield from stream_fh(fh)


def stream_fh(fh):
    """`stream` over an open binary file or pipe: the codec and the binary test are the
    first chunk's."""
    chunk = fh.read(CHUNK)
    codec = utf16(chunk)
    binary = not codec and b"\0" in chunk[:BINARY_PROBE]
    decoder = None if binary else codecs.getincrementaldecoder(codec or "utf-8")("replace")
    carry = b"" if binary else ""
    while chunk:
        buf = carry + (chunk if binary else decoder.decode(chunk))
        if binary:
            m = LAST_BREAK.search(buf)
            cut = m.start() + 1 if m else 0
        else:
            cut = buf.rfind("\n") + 1
        yield from pieces(buf[:cut], binary)
        carry = buf[cut:]
        if len(carry) > LINE_CARRY:
            yield from pieces(carry, binary)
            carry = carry[-OVERLAP:]
        chunk = fh.read(CHUNK)
    if not binary:
        carry += decoder.decode(b"", final=True)
    yield from pieces(carry, binary)


def read_lines(path, full):
    """([(line, groups)], oversize) for one entry: its path, then a symlink's
    target, a text file's lines (UTF-16 decoded), or a binary's printable runs
    (for BINARY_GROUPS' in-file patterns and the private rows) and its whole content
    (for a private row no run hit); a file over READ_CAP is streamed."""
    rows = [(path, ALL)]
    if os.path.islink(full):
        target = os.readlink(full)
        return rows + [(target, ALL)], False
    with open(full, "rb") as fh:
        data = fh.read(READ_CAP + 1)
    if len(data) > READ_CAP:
        return itertools.chain(rows, stream(full)), True
    codec = utf16(data)
    if codec:
        return rows + pieces(data.decode(codec, "replace"), False), False
    if b"\0" in data[:BINARY_PROBE]:
        return rows + pieces(data, True), False
    return rows + pieces(data.decode("utf-8", "replace"), False), False


def load_live(repo):
    """The running chains `.hygiene-live` declares ("" for the unsuffixed one); an
    absent file declares none."""
    path = os.path.join(repo, LIVE_FILE)
    if not os.path.lexists(path):
        return set()
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Failure("cannot read %s: %s" % (path, why(exc))) from None
    chains = set()
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "/" in line or len(line.split()) > 1:
            raise UsageError("%s:%d: bad entry (one chain per line)" % (path, n))
        chains.add("" if line == UNSUFFIXED else line)
    return chains


def live_files(paths, chains):
    """The live files of section 6.1: outside the record folders and files, plus the
    briefs and the newest charter of each declared chain, its n compared as an integer."""
    newest = {}
    for path in paths:
        m = CHARTER.match(path)
        if m:
            key, chain = (m.group(1), int(m.group(2))), m.group(3) or ""
            if chain not in chains:
                continue
            if chain not in newest or key > newest[chain][0]:
                newest[chain] = (key, path)
    live = {path for _, path in newest.values()}
    for path in paths:
        if any(fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], g) for g in NOT_LIVE_NAMES):
            continue
        if not path.startswith(NOT_LIVE_DIRS) or any(glob_match(path, g) for g in LIVE_BRIEFS):
            live.add(path)
    return live


def scan(repo, entries, compiled, declared=False):
    """Counts per group over `compiled` ([(group, regex)], a group may hold several);
    a line counts once per group it matches. Where the tree `declared` its records out,
    the group `records` counts each path under a record name, outside every row."""
    order = list(dict.fromkeys(name for name, _ in compiled))
    if declared:
        order.append(RECORDS_GROUP)
    groups = {name: {"lines": 0, "files": 0, "outside_lines": 0, "outside_files": 0}
              for name in order}
    outside, oversize = [], 0
    paths = files(repo)
    live_set = live_files(paths, load_live(repo))
    for path in paths:
        counts = dict.fromkeys(order, 0)
        live = [(name, rx) for name, rx in compiled
                if not (name in RECORDS_SKIP and path.startswith(RECORDS))
                and not (name in LIVE_ONLY and path not in live_set)]
        try:
            lines, big = read_lines(path, os.path.join(repo, path))
            oversize += big
            seen = set()
            for line, names in lines:
                for name in line_hits(line, names, live, seen):
                    counts[name] += 1
        except OSError as exc:
            raise Failure("cannot read %s: %s" % (path, why(exc))) from None
        if declared and is_record(path):
            counts[RECORDS_GROUP] = 1
        for name in order:
            if not counts[name]:
                continue
            groups[name]["lines"] += counts[name]
            groups[name]["files"] += 1
            if name == RECORDS_GROUP or not allowed(path, name, entries):
                outside.append({"path": path, "group": name, "lines": counts[name]})
                groups[name]["outside_lines"] += counts[name]
                groups[name]["outside_files"] += 1
    return {"groups": groups,
            "hits_outside_allowlist": sum(f["lines"] for f in outside),
            "files": outside, "oversize": oversize}


def unquote(path):
    """A diff header's path: git C-quotes one holding a quote, a backslash or a control
    byte (octal for the rest, `core.quotePath=false` keeps UTF-8 as it is)."""
    if len(path) < 2 or path[0] != '"' or path[-1] != '"':
        return path
    raw, out, i = path[1:-1].encode("utf-8", "surrogateescape"), bytearray(), 0
    simple = {ord(k): v for k, v in zip('abtnvfr"\\', b'\a\b\t\n\v\f\r"\\')}
    while i < len(raw):
        octal = raw[i + 1:i + 4]
        if raw[i] == 0x5c and len(octal) == 3 and all(0x30 <= b <= 0x37 for b in octal):
            out.append(int(octal, 8) & 0xff)
            i += 4
        elif raw[i] == 0x5c and i + 1 < len(raw) and raw[i + 1] in simple:
            out.append(simple[raw[i + 1]])
            i += 2
        else:
            out.append(raw[i])
            i += 1
    return out.decode("utf-8", "surrogateescape")


def header_path(rest):
    """P from `a/P b/P` (or both sides quoted), what follows `diff --git `: under
    --no-renames both sides are the same path, so the line splits at its middle
    whatever P holds."""
    return unquote(rest[:(len(rest) - 1) // 2])[2:]


def log_pieces(fh):
    """The stream's lines as (bytes, more), newline dropped: a line over CHUNK comes in
    pieces, each after the first led by the last OVERLAP bytes of the one before, so a
    match across a cut is seen; `more` marks every piece of a line but its last."""
    tail = b""
    while True:
        piece = fh.readline(CHUNK)
        if not piece:
            if tail:
                yield b"", False  # a last line without its newline ends here
            return
        more = not piece.endswith(b"\n")
        if not more:
            piece = piece[:-1]
        yield tail + piece, more
        tail = piece[-OVERLAP:] if more else b""


def scan_commits(repo, rng, entries, compiled, declared=False, switched_off=None):
    """Counts per group over the range's added lines (on their path) and its messages'
    lines (on MESSAGE), in the tree scan's shape plus `commits`: the number scanned and
    the short shas with a hit outside the allowlist, and those touching the allowlist
    when any do. A line counts once per group, however many pieces it came in. Where
    an end `declared`, each path a commit adds or modifies under a record name is one
    `records` line; `switched_off`, the tip's short sha where the base declares and the
    tip does not, is one more, on `.hygiene-allow`. Git failing, the log or a blob, is
    a Failure."""
    compiled = [(name, rx) for name, rx in compiled if name not in LIVE_ONLY]
    order = list(dict.fromkeys(name for name, _ in compiled)) + [IDENTITY_GROUP]
    if declared:
        order.append(RECORDS_GROUP)
    message_rx = [(name, rx) for name, rx in compiled if name not in MESSAGE_SKIP]
    # A trailer line's address counts unless it is a no-reply one (a vendor's, a forge's);
    # a private row always scans.
    generic_email = {id(rx) for name, rx in COMPILED if name == "email"}
    trailer_rx = [(name, rx if id(rx) not in generic_email
                   else Shape(rx, lambda m: not NOREPLY.search(m.group().strip("<>"))))
                  for name, rx in message_rx]
    private_rx = [(name, rx) for name, rx in compiled if id(rx) not in GENERIC]
    rules, rows, hit, allow_changed = {}, {}, [], []
    para, prev, paras = [], [], 0  # the message's open paragraph, the one a blank closed

    def live(path):
        if path not in rules:
            rules[path] = [(name, rx) for name, rx in compiled
                           if not (name in RECORDS_SKIP and path.startswith(RECORDS))]
        return rules[path]

    def outside(path, name):
        return (path in (MESSAGE, IDENTITY) or name == RECORDS_GROUP
                or not allowed(path, name, entries))

    def identity(sha, fields):
        """The commit's author and committer, each distinct one once: a row unless an allow
        row `(commit identity)/<address-glob>: identity` names its address, or the address is
        empty or on a test's reserved host (`example`, `.invalid`, `.test`; never `localhost`
        or an address with no `@`, which name someone), whose name and address the private
        rows scan instead."""
        for name, mail in dict.fromkeys(fields):
            if not mail or ("@" in mail and TEST_HOST.search(mail.rpartition("@")[2])):
                found = matches("%s <%s>" % (name, mail), private_rx)
                if found:
                    count(sha, IDENTITY, found)
            elif not allowed(IDENTITY + "/" + mail, IDENTITY_GROUP, entries):
                count(sha, IDENTITY, (IDENTITY_GROUP,))

    record = []  # the open diff's (sha, path) while it may count as a record

    def settle_record():
        if record:
            count(*record.pop(), names=(RECORDS_GROUP,))

    def count(sha, path, names):
        for name in names:
            rows[(path, name)] = rows.get((path, name), 0) + 1
            if sha not in hit and outside(path, name):
                hit.append(sha)

    def matches(text, rxs, names=ALL, seen=None):
        return line_hits(text, names, rxs, set() if seen is None else seen)

    def msg_line(found, found_t, blank):
        """A message line's match sets, held by paragraph: whether a line is in the
        trailer block (the last paragraph, never the subject's) is known at the end."""
        nonlocal para, prev, paras
        if blank:
            if para:
                prev, para = para, []
            return
        if prev:
            settle(prev, False)
            prev = []
        if not para:
            paras += 1
            para = [paras == 1]
        para.append((found, found_t))

    def settle(paragraph, last):
        trailers = last and not paragraph[0]
        for found, found_t in paragraph[1:]:
            names = found_t if trailers and found_t is not None else found
            if names:
                count(sha, MESSAGE, names)

    def end_message():
        nonlocal para, prev, paras
        if para or prev:
            settle(para or prev, True)
        para, prev, paras = [], [], 0

    def blob(sha, path, oid):
        child = subprocess.Popen(list(GIT) + [repo, "cat-file", "blob", oid],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env=git_env())
        seen = set()
        try:
            for line, names in stream_fh(child.stdout):
                count(sha, path, matches(line, live(path), names, seen))
        finally:
            child.stdout.close()
            code = child.wait()
        if code != 0:
            raise Failure("git cat-file of a blob failed in %s: exit %d" % (repo, code))

    scanned, oversize, sha = 0, 0, None
    mode, path, oid = None, None, None
    cont, kind, where, rxs, found = False, None, None, None, set()
    trailer, found_t, blank = False, set(), True
    try:
        # below the top, the diff is the folder's, its paths from it (`--relative`)
        log = [("--relative" if prefix(repo) and a == "--no-relative" else a) for a in LOG]
        proc = subprocess.Popen(list(GIT) + [repo] + log
                                + ["--end-of-options", rng, "--"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=git_env())
    except OSError as exc:
        raise Failure("git log of the range failed in %s: %s" % (repo, why(exc))) from None
    try:
        for piece, more in log_pieces(proc.stdout):
            if not cont:  # a line's first piece: what it is
                kind, trailer = None, False
                if piece.startswith(START):
                    settle_record()
                    end_message()  # a message git never closed is settled as it stands
                    head = piece[len(START):].decode("utf-8", "replace").split("\0")
                    sha, mode = head[0][:SHORT], "msg"
                    scanned += 1
                    identity(sha, list(zip(head[1::2], head[2::2])))
                elif mode == "msg":
                    first = piece.decode("utf-8", "replace")
                    kind, where, rxs = "msg", MESSAGE, message_rx
                    trailer = bool(TRAILER.match(first))
                elif piece.startswith(b"diff --git "):
                    mode, oid = "header", None
                    path = header_path(piece[len(b"diff --git "):]
                                       .decode("utf-8", "surrogateescape"))
                    settle_record()
                    if declared and is_record(path):
                        record.append((sha, path))
                    if path == ALLOW_FILE and sha not in allow_changed:
                        allow_changed.append(sha)
                elif mode == "header":
                    if piece.startswith(b"deleted file mode "):
                        record.clear()  # a removal holds no record
                    elif piece.startswith(b"new file mode "):
                        count(sha, path, matches(path, live(path)))
                    elif piece.startswith(b"index "):
                        oid = piece.split()[1].split(b"..")[-1].decode("ascii", "replace")
                    elif piece.startswith(b"Binary files ") and oid and oid.strip("0"):
                        blob(sha, path, oid)
                    elif piece.startswith(b"@@"):
                        mode = "hunk"
                elif mode == "hunk" and piece.startswith(b"+"):
                    kind, where, rxs, piece = "add", path, live(path), piece[1:]
            if kind in ("add", "msg"):
                text = piece
                if kind == "msg":
                    end = piece.find(END)
                    if end >= 0:  # the message ends; what follows on the line is git's
                        text, mode, kind = piece[:end], "diff", "msg end"
                line = text.decode("utf-8", "replace")
                found |= matches(line, rxs)
                if trailer:
                    found_t |= matches(line, trailer_rx)
                blank = blank and not line.strip()
            if more:
                oversize += not cont
                cont = True
                continue
            if kind in ("msg", "msg end"):
                msg_line(found, found_t if trailer else None, blank)
                if kind == "msg end":
                    end_message()
            elif found:
                count(sha, where, found)
            cont, found, found_t, blank = False, set(), set(), True
        settle_record()
        end_message()
    finally:
        proc.stdout.close()
        code = proc.wait()
    if code != 0:
        raise Failure("git log of the range failed in %s: exit %d" % (repo, code))
    if declared:
        for merge, where in merge_records(repo, rng):
            count(merge, where, (RECORDS_GROUP,))
    if switched_off:
        count(switched_off, ALLOW_FILE, (RECORDS_GROUP,))
    groups = {name: {"lines": 0, "files": 0, "outside_lines": 0, "outside_files": 0}
              for name in order}
    rows_outside = []
    for (where, name), lines in sorted(rows.items(),
                                       key=lambda kv: (kv[0][0], order.index(kv[0][1]))):
        groups[name]["lines"] += lines
        groups[name]["files"] += 1
        if outside(where, name):
            rows_outside.append({"path": where, "group": name, "lines": lines})
            groups[name]["outside_lines"] += lines
            groups[name]["outside_files"] += 1
    return {"groups": groups,
            "hits_outside_allowlist": sum(f["lines"] for f in rows_outside),
            "files": rows_outside, "oversize": oversize,
            "commits": dict({"scanned": scanned, "hit": hit},
                            **({"allowlist_changed": allow_changed} if allow_changed else {}))}


def render(result):
    rows = ["%-8s %6s %6s" % ("group", "lines", "files")]
    for name in result["groups"]:
        g = result["groups"][name]
        rows.append("%-8s %6d %6d" % (name, g["lines"], g["files"]))
    if result["files"]:
        rows.append("")
        rows.append("outside the allowlist:")
        for f in result["files"]:
            rows.append("%s  %s  %d" % (f["path"], f["group"], f["lines"]))
    if result["oversize"]:
        rows.append("oversize (streamed): %d" % result["oversize"])
    if "commits" in result:
        c = result["commits"]
        rows.append("commits: %d scanned, %d with a hit outside the allowlist%s"
                    % (c["scanned"], len(c["hit"]), ": " + " ".join(c["hit"]) if c["hit"] else ""))
        if c.get("allowlist_changed"):
            rows.append("allowlist changed in the range: " + " ".join(c["allowlist_changed"]))
    rows.append("hits outside allowlist: %d" % result["hits_outside_allowlist"])
    return "\n".join(rows)


def main(argv):
    try:
        opts = parse_args(argv[1:])
        repo = opts["repo"]
        allow = opts["allow"] or ALLOW_FILE
        if not os.path.isabs(allow):
            allow = os.path.join(repo, allow)
        private = load_private(private_path(), opts["require_private"])
        compiled = COMPILED + private
        known = [name for name, _ in compiled] + [IDENTITY_GROUP]
        if opts["commits"] is not None:
            tip, bases = range_ends(repo, opts["commits"])
        if opts["commits"] is not None and opts["allow"] is None:
            entries = load_allow_tip(repo, tip, known, bool(private))
        else:
            entries = load_allow(allow, opts["allow"] is not None, known, bool(private))
        if opts["commits"] is not None:
            at_tip = declared_blob(repo, tip)
            at_base = any(declared_blob(repo, b) for b in bases)
            result = scan_commits(repo, opts["commits"], entries, compiled, at_tip or at_base,
                                  tip[:SHORT] if at_base and not at_tip else None)
        else:
            declared = tree_declares(repo, allow if opts["allow"] is not None else None)
            result = scan(repo, entries, compiled, declared)
    except Help:
        print(USAGE)
        return 0
    except NoPrivateList as exc:
        sys.stderr.write("hygiene: %s\n" % exc.args[0])
        return 2
    except UsageError as exc:
        if exc.args and exc.args[0]:
            sys.stderr.write("hygiene: %s\n" % exc.args[0])
        sys.stderr.write(USAGE + "\n")
        return 2
    except Failure as exc:
        sys.stderr.write("hygiene: %s\n" % exc.args[0])
        return 2
    except Exception as exc:  # never 1, which means a hit; the type only, never a value
        sys.stderr.write("hygiene: unexpected %s, nothing scanned to the end\n"
                         % type(exc).__name__)
        return 2
    if opts["json"]:
        print(json.dumps(result, indent=1, sort_keys=True))
    else:
        print(render(result))
    return 0 if result["hits_outside_allowlist"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
