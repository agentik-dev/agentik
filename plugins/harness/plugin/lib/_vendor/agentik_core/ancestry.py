#!/usr/bin/python3
"""agentik_core.ancestry: the check a cutover or an upgrade runs before it writes any file.

    /usr/bin/python3 -I -m agentik_core.ancestry <top> <installed-plugins file> [--ref REF]
    /usr/bin/python3 -I <this file> --guard <top> <installed-plugins file> [--ref REF] [--bindir DIR]

hq ADR 146: every `<name>-final` tag (each name a row of the import's `components.tsv`) and the
commit of every installed plugin of this marketplace must be an ancestor of the import, read at
REF (refs/heads/main unless given); and ADR 142's lookups must resolve: the root ledger is a
case-exact `DECISIONS.md` with `format: 2` front matter beside a case-exact `decisions/` folder,
and each plugin's `source` in `.claude-plugin/marketplace.json` names a case-exact folder of the
tree. Everything in the repository is read as git objects at REF, never from the disk.

The installed-plugins file is version 2: `plugins` maps `<name>@<marketplace>` to a list of
entries holding `version` and `gitCommitSha`. A plugin of this marketplace whose entry records no
commit is named (`no-commit`) for a person to check by hand, and refuses nothing. An entry of any
other marketplace is not read past its key. The file is opened without blocking and must be a
regular file, so a FIFO is exit 2 and never a hang (R12).

Where `import.lock` stands at REF (row s2-cutover-ancestry-refusal R2), each component has a row
in it whose commit is an ancestor of REF (else `import-lock`), and its final tag is that commit or
its ancestor (else `final-tag-not-in-import`). An installed commit is judged against REF, since a
plugin installed after the cutover is at no import. Each name of `import.lock` and each plugin of
the marketplace file has a row in `components.tsv` (else `components`), so a table with a row
missing never hides a final tag (R15). A `<name>-final` tag whose name has no row there is an
ancestor of REF (else `final-tag-not-ancestor`), so each one in the repository is judged (R23).

The git calls fetch nothing: in a partial clone an object that is not here is unreadable (R16).
An installed commit that is not here is no ancestor of REF, since a clone that leaves out files
or folders still holds every commit of its history.

`guard` is what a command that is about to write calls (R1, R3): it applies only where
`import.lock` stands at REF, HEAD unless given, and is silent for any other repository or folder.
Where its caller installs from TOP and so needs a repository there, as `--guard` and the gate's
install do, a TOP that is no repository's top is refused (`no-repository`, hq ADR 163).
It reads an installed-plugins file that does not exist as no plugin installed, named in a line
with the tags, the ledger and the prefixes still judged, and names a plugin of the marketplace
that has no entry while DIR/agentik-<name> is a file. `--guard` prints its lines on stderr, each
one line with no control character.

Exit 0: accepted. Exit 1: refused, one `ancestry: refused: <reason>: <subject>: <detail>` line a
finding. Exit 2: unreadable input (an installed-plugins file that is missing or not version 2, a
ref or `components.tsv` that is not there, a git call that failed). Nothing is written.
"""

import json
import os
import stat
import sys
import unicodedata
from dataclasses import dataclass
from typing import NamedTuple, Optional, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentik_core.settle import (EXIT_ERROR, EXIT_OK, EXIT_REFUSED, GitError,  # noqa: E402
                                 Refusal, _decode, run_git, scrubbed_env)

COMPONENTS = "components.tsv"
LOCK = "import.lock"
MARKETPLACE = ".claude-plugin/marketplace.json"
LEDGER, LEDGER_FOLDER = "DECISIONS.md", "decisions"
INSTALLED_VERSION = 2
HEX = set("0123456789abcdef")


@dataclass(frozen=True)
class Verdict:
    """code: EXIT_OK, EXIT_REFUSED or EXIT_ERROR; error is set on EXIT_ERROR alone.
    named: the plugins whose installed copy records no commit; they refuse nothing."""
    code: int
    refusals: Tuple[Refusal, ...]
    error: Optional[str]
    stats: dict
    named: Tuple[Refusal, ...] = ()


class Guard(NamedTuple):
    """guard's answer: whether the repository is an import at all, EXIT_OK, EXIT_REFUSED or
    EXIT_ERROR, and the lines to print, a refusal's findings first."""
    applies: bool
    code: int
    lines: Tuple[str, ...]


class InputError(Exception):
    pass


def is_commit_id(s):
    return isinstance(s, str) and len(s) in (40, 64) and set(s) <= HEX


def read_regular(path):
    """The bytes of the regular file at `path`, a link followed. Anything else is an OSError and
    is never waited on: the open does not block, and the open file is judged again."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise OSError("not a regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read()
    finally:
        os.close(fd)


def read_installed(path):
    """`plugins` of a version-2 installed-plugins file, each value a list. Its entries are judged
    by entries_of, for the one marketplace that is read."""
    try:
        data = json.loads(read_regular(path).decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError("the installed-plugins file %s cannot be read: %s" % (path, exc))
    if not isinstance(data, dict) or data.get("version") != INSTALLED_VERSION:
        raise InputError("the installed-plugins file %s is not version %d"
                         % (path, INSTALLED_VERSION))
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        raise InputError("the installed-plugins file %s holds no `plugins` object" % path)
    return {key: value if isinstance(value, list) else [value] for key, value in plugins.items()}


def entries_of(plugins, key):
    """The installed entries of `key`, each an object with a commit id or none."""
    for e in plugins[key]:
        if not isinstance(e, dict):
            raise InputError("the installed entry of %s is not an object" % key)
        sha = e.get("gitCommitSha")
        if sha not in (None, "") and not is_commit_id(sha):
            raise InputError("the installed entry of %s records %r, not a commit id" % (key, sha))
    return plugins[key]


def one_line(text):
    """`text` as one line: each run of white space is one space, then no control character."""
    return "".join(c for c in " ".join(text.split())
                   if unicodedata.category(c) not in ("Cc", "Cf"))


def is_absent(path):
    """True where nothing stands at `path`. A link that leads nowhere, at the path or at a folder
    above it, is there and cannot be read, and so is a path below a file."""
    try:
        os.lstat(path)
        return False
    except FileNotFoundError:
        pass
    except OSError:
        return False
    above = os.path.dirname(os.path.abspath(path))
    while not os.path.lexists(above):
        above = os.path.dirname(above)
    return os.path.exists(above)


def ledger_format(text):
    """The `format:` value of a ledger's front matter, or None where it has none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        key, sep, value = line.partition(":")
        if sep and key.strip() == "format":
            return value.strip().strip("'\"")
    return None


class Ancestry:
    def __init__(self, top, installed, ref, env=None, guarding=False, bindir=None):
        self.top = os.path.realpath(top)
        self.installed = installed
        self.ref = ref
        self.env = dict(scrubbed_env(env), GIT_NO_LAZY_FETCH="1")    # R16: no remote is asked
        self.refusals = []
        self.named = []
        self.stats = {}
        self._trees = {}
        self.listed = []                # the marketplace file's plugin names
        self.empty = None
        self.commit = None
        self.guarding = guarding        # R3's two lines are guard's alone
        self.bindir = bindir

    def git(self, *args, ok=(0,), stdin=None, listing=False):
        # without the hint that settle's graft switch draws, a failure's own words come first
        return run_git(self.top, args, self.env, stdin=stdin, ok=ok,
                       attr_source=self.empty if listing else None,
                       config=("-c", "advice.graftFileDeprecated=false"))

    def refuse(self, reason, subject, detail):
        self.refusals.append(Refusal(reason, subject, detail))

    def resolve(self, ref):
        _rc, out = self.git("rev-parse", "--verify", "--quiet", "--end-of-options",
                            ref + "^{commit}", ok=(0, 1))
        return _decode(out).strip() or None

    def is_ancestor(self, oid, commit):
        rc, _ = self.git("merge-base", "--is-ancestor", oid, commit, ok=(0, 1))
        return rc == 0

    def has_commit(self, oid):
        rc, _ = self.git("cat-file", "-e", oid + "^{commit}", ok=(0, 1, 128))
        return rc == 0

    def listing(self, tree):
        """name -> (mode, type, oid) of one tree object, names exactly as stored."""
        if tree not in self._trees:
            _rc, out = self.git("ls-tree", "-z", tree, listing=True)
            entries = {}
            for rec in out.split(b"\0"):
                if rec:
                    meta, _, name = rec.partition(b"\t")
                    mode, typ, oid = meta.decode().split(" ")
                    entries[_decode(name)] = (mode, typ, oid)
            self._trees[tree] = entries
        return self._trees[tree]

    def entry(self, commit, path):
        """(mode, type, oid) at `path` of the commit's tree, each part matched case-exactly, or
        None. A path that is absolute or climbs out of the tree has no entry."""
        parts = [p for p in path.split("/") if p not in ("", ".")]
        if not parts or path.startswith("/") or ".." in parts:
            return None
        cur = ("040000", "tree", commit + "^{tree}")
        for p in parts:
            if cur[1] != "tree":
                return None
            cur = self.listing(cur[2]).get(p)
            if cur is None:
                return None
        return cur

    def blob_text(self, ent):
        _rc, out = self.git("cat-file", "blob", ent[2])
        return out.decode("utf-8", "replace")

    # -- the run

    def installed_plugins(self):
        if self.guarding and is_absent(self.installed):
            self.named.append(Refusal("no-installed-file", str(self.installed), "no such file, so "
                                      "no plugin is installed here and none is judged"))
            return {}
        return read_installed(self.installed)

    def open(self):
        """The commit at `ref`, or None where there is none; the first call judges the checkout."""
        if self.commit:
            return self.commit
        if not os.path.isdir(self.top):
            raise InputError("%s is not a folder" % self.top)
        _rc, out = self.git("rev-parse", "--show-toplevel")
        # by device and inode: git prints the stored spelling, realpath keeps the typed one (R13)
        if not os.path.samefile(_decode(out).rstrip("\n"), self.top):
            raise InputError("%s is not the top of a git checkout" % self.top)
        _rc, out = self.git("hash-object", "-t", "tree", "--stdin", stdin=b"")
        self.empty = _decode(out).strip()
        self.commit = self.resolve(self.ref)
        return self.commit

    def unborn(self):
        """True where HEAD names a branch with no commit yet, and not one that cannot be read."""
        rc, out = self.git("symbolic-ref", "-q", "HEAD", ok=(0, 1))
        branch = _decode(out).strip()
        if self.ref != "HEAD" or rc != 0 or not branch:
            return False
        _rc, out = self.git("for-each-ref", "--format=%(refname)", branch)
        if out.strip():
            return False
        _rc, out = self.git("rev-parse", "--git-path", branch)
        return not os.path.lexists(os.path.join(self.top, _decode(out).rstrip("\n")))

    def is_top(self):
        try:
            os.lstat(os.path.join(self.top, ".git"))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    def is_import(self):
        """True where `import.lock` stands at the ref of a repository whose top is `top`."""
        if not self.is_top():
            return False                # a plain folder, or one inside a repository
        commit = self.open()
        if not commit and self.unborn():
            return False
        if not commit:
            raise InputError("no commit at %s" % self.ref)
        return self.entry(commit, LOCK) is not None

    def run(self):
        self.plugins = plugins = self.installed_plugins()
        commit = self.open()
        if not commit:
            raise InputError("no commit at %s" % self.ref)
        names = self.components(commit)
        lock = self.lock(commit)
        self.check_tags(names, commit, lock)
        market = self.check_marketplace(commit)
        if lock is not None:
            self.check_table(names, lock)
            self.check_stray_tags(names, commit)
        self.check_ledger(commit)
        self.check_installed(plugins, market, commit)
        self.stats.update({"commit": commit, "components": len(names)})

    def components(self, commit):
        ent = self.entry(commit, COMPONENTS)
        if not ent or ent[1] != "blob":
            raise InputError("no case-exact %s at %s" % (COMPONENTS, self.ref))
        names = []
        for line in self.blob_text(ent).splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) < 2 or not cols[0].strip():
                raise InputError("%s: a row that is not `<name>\\t<prefix>...`: %r"
                                 % (COMPONENTS, line))
            names.append(cols[0].strip())
        return names

    def lock(self, commit):
        """{name: its import's commit} of `import.lock`, or None where the file is not there."""
        ent = self.entry(commit, LOCK)
        if ent is None:
            return None
        if ent[0] not in ("100644", "100755"):
            raise InputError("%s at %s is not a regular file" % (LOCK, self.ref))
        rows = {}
        for line in self.blob_text(ent).splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) < 3 or not cols[0] or cols[0] in rows or not is_commit_id(cols[2]):
                raise InputError("%s: a row that is not one component's "
                                 "`<name>\\t<prefix>\\t<commit>...`: %r" % (LOCK, line))
            rows[cols[0]] = cols[2]
        return rows

    def check_tags(self, names, commit, lock=None):
        for name in names:
            tag, base = name + "-final", commit
            reason, of = "final-tag-not-ancestor", self.ref
            if lock is not None:
                own = lock.get(name)
                if own is None:
                    self.refuse("import-lock", name, "no row in %s" % LOCK)
                elif not self.has_commit(own) or not self.is_ancestor(own, commit):
                    self.refuse("import-lock", name, "the commit %s of its row in %s is not an "
                                "ancestor of %s" % (own[:12], LOCK, self.ref))
                else:
                    base, reason = own, "final-tag-not-in-import"
                    of = "%s, the import of %s in %s" % (own[:12], name, LOCK)
            oid = self.resolve("refs/tags/" + tag)
            if not oid:
                self.refuse("final-tag-missing", tag, "no tag refs/tags/%s" % tag)
            elif not self.is_ancestor(oid, base):
                self.refuse(reason, tag, "its commit %s is not an ancestor of %s"
                            % (oid[:12], of))

    def check_table(self, names, lock):
        """R15: refuse each name of the lock and of the marketplace that `components.tsv` lacks."""
        for name in dict.fromkeys(list(lock) + self.listed):
            if name not in names:
                where = [f for f, found in ((LOCK, lock), (MARKETPLACE, self.listed))
                         if name in found]
                self.refuse("components", name, "in %s and with no row in %s, so its final tag "
                            "is held to no import" % (" and ".join(where), COMPONENTS))

    def check_stray_tags(self, names, commit):
        """R23: hold each local `<name>-final` tag that `components.tsv` has no row for to the ref."""
        _rc, out = self.git("for-each-ref", "--format=%(refname)", "refs/tags/")
        for ref in _decode(out).splitlines():
            tag = ref[len("refs/tags/"):]
            if not tag.endswith("-final") or tag[:-len("-final")] in names:
                continue
            oid = self.resolve(ref)
            if not oid or not self.is_ancestor(oid, commit):
                self.refuse("final-tag-not-ancestor", tag, "no row in %s names it, and %s"
                            % (COMPONENTS, "its commit %s is not an ancestor of %s"
                               % (oid[:12], self.ref) if oid else "it names no commit"))

    def check_marketplace(self, commit):
        """The marketplace's name, after each plugin's source is found in the tree; None where
        the file is not there."""
        ent = self.entry(commit, MARKETPLACE)
        if not ent or ent[1] != "blob":
            self.refuse("prefix-lookup", MARKETPLACE, "no case-exact file at %s" % self.ref)
            return None
        try:
            data = json.loads(self.blob_text(ent))
        except ValueError as exc:
            raise InputError("%s at %s is not JSON: %s" % (MARKETPLACE, self.ref, exc))
        if (not isinstance(data, dict) or not isinstance(data.get("name"), str)
                or not isinstance(data.get("plugins"), list)
                or not all(isinstance(p, dict) for p in data["plugins"])):
            raise InputError("%s at %s holds no `name` and `plugins` list"
                             % (MARKETPLACE, self.ref))
        for p in data["plugins"]:
            name, src = str(p.get("name", "?")), p.get("source")
            self.listed.append(name)
            if not isinstance(src, str):
                self.refuse("prefix-lookup", name, "its source is not a path in this repository")
                continue
            found = self.entry(commit, src)
            if not found or found[1] != "tree":
                self.refuse("prefix-lookup", name, "its source %s names no case-exact folder "
                            "at %s" % (src, self.ref))
        self.stats["marketplace"] = data["name"]
        self.name_launchers(data)
        return data["name"]

    def name_launchers(self, data):
        """Name each plugin of the marketplace with no installed entry whose launcher is here."""
        if not (self.guarding and self.bindir):
            return
        for p in data["plugins"]:
            name = p.get("name")
            key = "%s@%s" % (name, data["name"])
            if not isinstance(name, str) or "/" in name or self.plugins.get(key):
                continue
            path = os.path.join(self.bindir, "agentik-" + name)
            if os.path.isfile(path):
                self.named.append(Refusal("no-plugin-entry", key, "no entry in the installed-"
                                          "plugins file, and %s records no commit; check it by "
                                          "hand" % path))

    def check_ledger(self, commit):
        ent = self.entry(commit, LEDGER)
        if not ent or ent[1] != "blob":
            self.refuse("root-ledger", LEDGER, "no case-exact %s file at the top" % LEDGER)
        else:
            fmt = ledger_format(self.blob_text(ent))
            if fmt != "2":
                self.refuse("root-ledger", LEDGER, "a format-%s ledger; the root ledger needs "
                            "`format: 2` front matter" % (fmt or "1"))
        folder = self.entry(commit, LEDGER_FOLDER)
        if not folder or folder[1] != "tree":
            self.refuse("root-ledger", LEDGER_FOLDER, "no case-exact %s/ folder at the top"
                        % LEDGER_FOLDER)

    def check_installed(self, plugins, market, commit):
        judged = 0
        for key in sorted(plugins):
            _name, at, mk = key.rpartition("@")
            if not at or market is None or mk != market:
                continue
            judged += 1
            for e in entries_of(plugins, key):
                sha = e.get("gitCommitSha")
                if not sha:
                    self.named.append(Refusal("no-commit", key, "version %s records no commit; "
                                              "check it by hand against its old repository's "
                                              "head" % e.get("version", "?")))
                elif not self.has_commit(sha):
                    self.refuse("not-ancestor", key, "its commit %s is not in this repository, "
                                "so not an ancestor of %s" % (sha[:12], self.ref))
                elif not self.is_ancestor(sha, commit):
                    self.refuse("not-ancestor", key, "its commit %s is not an ancestor of %s"
                                % (sha[:12], self.ref))
        self.stats["plugins"] = judged


def check(top, installed, *, ref="refs/heads/main", env=None):
    """hq ADR 146's verdict on the import at `top`, read at `ref`, against the installed-plugins
    file `installed`. Never raises: unreadable input or a git failure is EXIT_ERROR (fail
    closed). `env` is the base environment git's is scrubbed from (os.environ when None)."""
    return _verdict(lambda: Ancestry(top, installed, ref, env))


def _verdict(make):
    a = None
    try:
        a = make()
        a.run()
    except (GitError, InputError) as exc:
        return Verdict(EXIT_ERROR, (), str(exc), dict(a.stats) if a else {})
    except Exception as exc:                      # noqa: BLE001 - fail closed, never raise
        return Verdict(EXIT_ERROR, (), "%s: %s" % (type(exc).__name__, exc),
                       dict(a.stats) if a else {})
    refusals = tuple(a.refusals)
    return Verdict(EXIT_REFUSED if refusals else EXIT_OK, refusals, None, dict(a.stats),
                   tuple(a.named))


def report(v):
    """A verdict's lines: its error, or each refusal, then each plugin named."""
    if v.code == EXIT_ERROR:
        return ("ancestry: error: %s" % v.error,)
    return tuple("ancestry: %s: %s: %s: %s" % (kind, r.reason, r.path, r.detail)
                 for kind, found in (("refused", v.refusals), ("named", v.named)) for r in found)


def guard(top, installed, *, ref="HEAD", bindir=None, env=None, needed=False):
    """What a cutover or an upgrade asks before its first write: `check`'s code and lines on the
    import at `top`, read at `ref`, and (False, EXIT_OK, ()) for a folder that is no repository's
    top or a repository with no `import.lock` there; with `needed` the first is EXIT_REFUSED, since
the caller installs from `top`. `bindir` is where launchers stand. Local git
    reads alone; never raises, and what cannot be read is EXIT_ERROR in one line."""
    try:
        if needed and not (top and Ancestry(top, installed, ref, env).is_top()):
            return Guard(True, EXIT_REFUSED, (one_line(
                "ancestry: refused: no-repository: %s: no git repository has its top there, and what "
                "is installed from it cannot be checked" % (top or "")),))
        if not top:
            raise InputError("no repository is named")
        a = Ancestry(top, installed, ref, env, guarding=True, bindir=bindir)
        if not a.is_import():
            return Guard(False, EXIT_OK, ())
        v = _verdict(lambda: a)
        lines = report(v)
    except Exception as exc:                      # noqa: BLE001 - fail closed, never raise
        v = Verdict(EXIT_ERROR, (), str(exc) or type(exc).__name__, {})
        lines = report(v)
    return Guard(True, v.code, tuple(one_line(x) for x in lines))


USAGE = ("usage: ancestry <top> <installed-plugins file> [--ref REF]\n"
         "       ancestry --guard <top> <installed-plugins file> [--ref REF] [--bindir DIR]\n")


def main(argv):
    args, ref, bindir, guarding = [], None, None, False
    it = iter(argv[1:])
    for a in it:
        if a == "--ref":
            ref = next(it, "")
        elif a == "--bindir":
            bindir = next(it, "")
        elif a == "--guard":
            guarding = True
        elif a in ("-h", "--help"):
            sys.stdout.write(__doc__)
            return EXIT_OK
        elif a.startswith("-"):
            sys.stderr.write("ancestry: unknown option %s\n" % a + USAGE)
            return EXIT_ERROR
        else:
            args.append(a)
    if len(args) != 2 or ref == "" or (bindir is not None and not (bindir and guarding)):
        sys.stderr.write(USAGE)
        return EXIT_ERROR
    if guarding:
        g = guard(args[0], args[1], ref=ref or "HEAD", bindir=bindir, needed=True)
        for line in g.lines:
            sys.stderr.write(line + "\n")
        return g.code
    ref = ref or "refs/heads/main"
    v = check(args[0], args[1], ref=ref)
    for line in report(v):
        print(line)
    if v.code != EXIT_OK:
        return v.code
    print("ancestry: accepted %s (%d components, %d plugins of %s)"
          % (ref, v.stats["components"], v.stats["plugins"], v.stats.get("marketplace")))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
