#!/usr/bin/python3
"""agentik_core.ancestry: the check a cutover or an upgrade runs before it writes any file.

    /usr/bin/python3 -I -m agentik_core.ancestry <top> <installed-plugins file> [--ref REF]

hq ADR 146: every `<name>-final` tag (each name a row of the import's `components.tsv`) and the
commit of every installed plugin of this marketplace must be an ancestor of the import, read at
REF (refs/heads/main unless given); and ADR 142's lookups must resolve: the root ledger is a
case-exact `DECISIONS.md` with `format: 2` front matter beside a case-exact `decisions/` folder,
and each plugin's `source` in `.claude-plugin/marketplace.json` names a case-exact folder of the
tree. Everything in the repository is read as git objects at REF, never from the disk.

The installed-plugins file is version 2: `plugins` maps `<name>@<marketplace>` to a list of
entries holding `version` and `gitCommitSha`. A plugin of this marketplace whose entry records no
commit is named (`no-commit`) for a person to check by hand, and refuses nothing.

Exit 0: accepted. Exit 1: refused, one `ancestry: refused: <reason>: <subject>: <detail>` line a
finding. Exit 2: unreadable input (an installed-plugins file that is missing or not version 2, a
ref or `components.tsv` that is not there, a git call that failed). Nothing is written.
"""

import json
import os
import sys
from dataclasses import dataclass
from typing import Optional, Tuple

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentik_core.settle import (EXIT_ERROR, EXIT_OK, EXIT_REFUSED, GitError,  # noqa: E402
                                 Refusal, _decode, run_git, scrubbed_env)

COMPONENTS = "components.tsv"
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


class InputError(Exception):
    pass


def is_commit_id(s):
    return isinstance(s, str) and len(s) in (40, 64) and set(s) <= HEX


def read_installed(path):
    """`plugins` of a version-2 installed-plugins file, each value a list of entry objects."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise InputError("the installed-plugins file %s cannot be read: %s" % (path, exc))
    if not isinstance(data, dict) or data.get("version") != INSTALLED_VERSION:
        raise InputError("the installed-plugins file %s is not version %d"
                         % (path, INSTALLED_VERSION))
    plugins = data.get("plugins")
    if not isinstance(plugins, dict):
        raise InputError("the installed-plugins file %s holds no `plugins` object" % path)
    out = {}
    for key, value in plugins.items():
        entries = value if isinstance(value, list) else [value]
        for e in entries:
            if not isinstance(e, dict):
                raise InputError("the installed entry of %s is not an object" % key)
            sha = e.get("gitCommitSha")
            if sha not in (None, "") and not is_commit_id(sha):
                raise InputError("the installed entry of %s records %r, not a commit id"
                                 % (key, sha))
        out[key] = entries
    return out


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
    def __init__(self, top, installed, ref, env=None):
        self.top = os.path.realpath(top)
        self.installed = installed
        self.ref = ref
        self.env = scrubbed_env(env)
        self.refusals = []
        self.named = []
        self.stats = {}
        self._trees = {}
        self.empty = None

    def git(self, *args, ok=(0,), stdin=None, listing=False):
        return run_git(self.top, args, self.env, stdin=stdin, ok=ok,
                       attr_source=self.empty if listing else None)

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

    def run(self):
        plugins = read_installed(self.installed)
        if not os.path.isdir(self.top):
            raise InputError("%s is not a folder" % self.top)
        _rc, out = self.git("rev-parse", "--show-toplevel")
        if os.path.realpath(_decode(out).strip()) != self.top:
            raise InputError("%s is not the top of a git checkout" % self.top)
        _rc, out = self.git("hash-object", "-t", "tree", "--stdin", stdin=b"")
        self.empty = _decode(out).strip()
        commit = self.resolve(self.ref)
        if not commit:
            raise InputError("no commit at %s" % self.ref)
        names = self.components(commit)
        self.check_tags(names, commit)
        market = self.check_marketplace(commit)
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

    def check_tags(self, names, commit):
        for name in names:
            tag = name + "-final"
            oid = self.resolve("refs/tags/" + tag)
            if not oid:
                self.refuse("final-tag-missing", tag, "no tag refs/tags/%s" % tag)
            elif not self.is_ancestor(oid, commit):
                self.refuse("final-tag-not-ancestor", tag, "its commit %s is not an ancestor "
                            "of %s" % (oid[:12], self.ref))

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
            if not isinstance(src, str):
                self.refuse("prefix-lookup", name, "its source is not a path in this repository")
                continue
            found = self.entry(commit, src)
            if not found or found[1] != "tree":
                self.refuse("prefix-lookup", name, "its source %s names no case-exact folder "
                            "at %s" % (src, self.ref))
        self.stats["marketplace"] = data["name"]
        return data["name"]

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
            for e in plugins[key]:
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
    a = None
    try:
        a = Ancestry(top, installed, ref, env)
        a.run()
    except (GitError, InputError) as exc:
        return Verdict(EXIT_ERROR, (), str(exc), dict(a.stats) if a else {})
    except Exception as exc:                      # noqa: BLE001 - fail closed, never raise
        return Verdict(EXIT_ERROR, (), "%s: %s" % (type(exc).__name__, exc),
                       dict(a.stats) if a else {})
    refusals = tuple(a.refusals)
    return Verdict(EXIT_REFUSED if refusals else EXIT_OK, refusals, None, dict(a.stats),
                   tuple(a.named))


USAGE = "usage: ancestry <top> <installed-plugins file> [--ref REF]\n"


def main(argv):
    args, ref = [], "refs/heads/main"
    it = iter(argv[1:])
    for a in it:
        if a == "--ref":
            ref = next(it, "")
        elif a in ("-h", "--help"):
            sys.stdout.write(__doc__)
            return EXIT_OK
        elif a.startswith("-"):
            sys.stderr.write("ancestry: unknown option %s\n" % a + USAGE)
            return EXIT_ERROR
        else:
            args.append(a)
    if len(args) != 2 or not ref:
        sys.stderr.write(USAGE)
        return EXIT_ERROR
    v = check(args[0], args[1], ref=ref)
    if v.code == EXIT_ERROR:
        print("ancestry: error: %s" % v.error)
        return EXIT_ERROR
    for r in v.refusals:
        print("ancestry: refused: %s: %s: %s" % (r.reason, r.path, r.detail))
    for r in v.named:
        print("ancestry: named: %s: %s: %s" % (r.reason, r.path, r.detail))
    if v.refusals:
        return EXIT_REFUSED
    print("ancestry: accepted %s (%d components, %d plugins of %s)"
          % (ref, v.stats["components"], v.stats["plugins"], v.stats.get("marketplace")))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
