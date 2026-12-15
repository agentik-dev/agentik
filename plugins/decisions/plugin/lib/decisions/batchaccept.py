"""`accept LEDGER:N[,N...]...`: one batch over the drafts of several format-2 ledgers (row
dc2-batch-accept-fold).

R1: each target is a ledger's file, as `--ledger` takes it, a colon, and its draft numbers;
the batch form takes no bare number, no `--ledger` and no `--source`. R2: `--preview` prints
each ledger's batch as `accept --preview` prints one, in the order given, then one line
`batch: sha256 <hex>` (`digest`); one ledger's refusal refuses the batch. Two targets that
name one ledger, or two ledgers kept in one records folder, are refused before any lock is
taken, since `_lock` is the records folder's lock (hq 2026-12-15-5).
"""

import argparse
import hashlib
import os

from . import adrlog, format2
from .common import Refusal, commit_texts, read_text, records_of
from .ledger import display, format_of, where

__all__ = ["Target", "accept_arg", "is_batch", "digest", "cmd_accept_batch"]

VERB = "accept"
SEP = ":"
LOG_KIND, DRAFT_KIND = "log", "draft"
# R3: the terminal's lookups, each replaced by a test
HOST = {}


class Target:
    """One `LEDGER:N[,N...]` word: `word` as typed, `ledger` before the last colon,
    `numbers` after it."""

    def __init__(self, word, ledger, numbers):
        self.word, self.ledger, self.numbers = word, ledger, numbers

    def __repr__(self):
        return "Target(%r)" % self.word


def accept_arg(text):
    """R1: `accept`'s word: a draft number as an int, as before; a word with a colon, a
    Target. argparse makes the error its usage error, exit 2."""
    if SEP not in text:
        try:
            return int(text)
        except ValueError:
            raise argparse.ArgumentTypeError("invalid int value: %r" % text)
    ledger, _sep, listed = text.rpartition(SEP)
    numbers = []
    for part in listed.split(","):
        if not part.isdigit() or not part.isascii() or int(part) < 1:
            raise argparse.ArgumentTypeError(
                "%r: a target is LEDGER:N[,N...], each N a draft's number" % text)
        numbers.append(int(part))
    if not ledger:
        raise argparse.ArgumentTypeError(
            "%r: a target names its ledger's file before the colon" % text)
    return Target(text, ledger, numbers)


def is_batch(args):
    """True when `accept`'s words hold a target."""
    return any(isinstance(word, Target) for word in getattr(args, "numbers", ()) or ())


def _targets(args):
    """R1: the targets, or a Refusal for a bare number beside one, `--ledger` or `--source`."""
    bare = [str(word) for word in args.numbers if not isinstance(word, Target)]
    if bare:
        raise Refusal("accept: the batch form takes targets alone, LEDGER:N[,N...]; the bare "
                      "number %s names no ledger; nothing written" % ", ".join(bare))
    for flag, value in (("--ledger", getattr(args, "ledger", None)),
                        ("--source", getattr(args, "source", None))):
        if value is not None:
            raise Refusal("accept: the batch form takes no %s: each target names its ledger, "
                          "and the code typed at the terminal is the source; nothing written"
                          % flag)
    return list(args.numbers)


def _ledger(target, cwd):
    """The format-2 ledger `target` names from `cwd`, or a Refusal naming the target."""
    path = where(target.ledger, cwd)
    try:
        text = read_text(path)
    except Refusal:
        raise Refusal("accept: %s: no ledger at %s; nothing written"
                      % (target.word, target.ledger))
    if format_of(text) != format2.FORMAT:
        raise Refusal("accept: %s: %s is format 1, and the batch form accepts the drafts of "
                      "format-2 ledgers alone; nothing written" % (target.word, target.ledger))
    found = format2.located(target.ledger, cwd, refuse=True)
    if found is None:
        raise Refusal("accept: %s: no format-2 ledger at %s; nothing written"
                      % (target.word, target.ledger))
    return found


def _home(path):
    """The real path of the records folder whose `.new.lock` `format2._lock` takes."""
    return os.path.realpath(records_of(os.path.dirname(os.path.abspath(path)), VERB,
                                       write=True))


def _resolved(targets, cwd):
    """[(target, path, home)], or a Refusal naming both targets where two name one ledger
    or two ledgers share a records folder; no lock is taken."""
    found = []
    for target in targets:
        path = _ledger(target, cwd)
        home = _home(path)
        for other, other_path, other_home in found:
            if os.path.realpath(other_path) == os.path.realpath(path):
                raise Refusal("accept: %s and %s name one ledger; name each ledger once, its "
                              "numbers joined by commas; nothing written"
                              % (other.word, target.word))
            if other_home == home:
                raise Refusal("accept: %s and %s are ledgers kept in one records folder, "
                              "whose lock a batch takes once; accept them in two batches; "
                              "nothing written" % (other.word, target.word))
        found.append((target, path, home))
    return found


def _plan(resolved, date):
    """[(target, path, Batch)] of every ledger, each checked as `accept` checks one: the
    main working tree on its branch, a sound folder, every draft accepted; the first
    ledger's refusal refuses the batch, naming its target."""
    planned = []
    for target, path, _home_ in resolved:
        try:
            format2.main_tree_only(path, VERB)
            format2._sound(path, VERB)
            batch = format2.Batch(path, target.numbers, VERB, date)
        except Refusal as exc:
            said = str(exc)
            said = said[len(VERB) + 2:] if said.startswith(VERB + ": ") else said
            raise Refusal("%s: %s: %s" % (VERB, target.word, said))
        if batch.refusals:
            raise Refusal("accept: %s: %s Nothing written." % (target.word,
                                                               " ".join(batch.refusals)))
        planned.append((target, path, batch))
    return planned


def _parts(planned):
    """R2's order: for each target as given, each named draft in the order named, then the
    ledger's `decisions/log.jsonl`."""
    for _target, path, batch in planned:
        for _number, draft, _text, _parsed in batch.items:
            yield DRAFT_KIND, draft
        yield LOG_KIND, os.path.join(format2.folder_of(path), adrlog.LOG)


def digest(planned):
    """R2: SHA-256 over `_parts`, each part a line `<kind> <real path> <size>` (`-` where a
    log is absent) and then its bytes."""
    h = hashlib.sha256()
    for kind, path in _parts(planned):
        real = os.path.realpath(path)
        try:
            with open(real, "rb") as handle:
                data = handle.read()
        except FileNotFoundError:
            if kind != LOG_KIND:
                raise Refusal("accept: %s is gone; nothing written" % display(path))
            data = None
        except OSError as exc:
            raise Refusal("accept: %s cannot be read (%s); nothing written"
                          % (display(path), exc.strerror or exc))
        h.update(("%s %s %s\n" % (kind, real, "-" if data is None else len(data)))
                 .encode("utf-8"))
        h.update(data or b"")
    return h.hexdigest()


def _show(planned, out, err):
    """Each ledger's batch and diffs as `accept --preview` prints one, under its name."""
    for target, path, batch in planned:
        out.write("ledger %s (%s)\n" % (target.ledger, target.word))
        format2.preview(path, batch, format2.vocabulary(path), out)
        format2._warn(err, VERB, format2.preference_warnings(path, format2._batch_adrs(batch),
                                                             VERB))


def cmd_accept_batch(args, out, err):
    """R1, R2: the batch form of `accept`."""
    from .ask import today
    targets = _targets(args)
    resolved = _resolved(targets, os.getcwd())
    date = today()
    planned = _plan(resolved, date)
    _show(planned, out, err)
    previewed = digest(planned)
    out.write("batch: sha256 %s\n" % previewed)
    if args.preview:
        return 0
    raise Refusal("accept: the batch form writes nothing yet")


def _lock_all(resolved, err):
    raise Refusal("accept: the batch form writes nothing yet")
