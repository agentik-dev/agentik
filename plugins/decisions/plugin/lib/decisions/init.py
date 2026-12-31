"""`init` (dc1, dc2): an empty ledger where `locate` finds none, and its block in the CLAUDE.md
beside it, written by `render`'s own `block` and `apply`; both files go on the edit-gates
list, and the run says so. Where a ledger is already there and that CLAUDE.md holds no block
or is absent (dc2 R4), it lints the ledger as `render` does, then adds the block rendered
from it under the file's own lines, the ledger untouched, and lists CLAUDE.md alone; `render`
only rewrites a block that is there. dc3: after the gate's line, a CLAUDE.md that held
hand-written lines is said with what they load and the skill that audits them. It refuses, writing nothing, where a ledger and its
block are both there, where a folder or a link to nothing stands at the ledger's path,
outside a git work tree with no `--ledger`, and where the CLAUDE.md holds markers that are
not one block or a block another ledger rendered."""

import os

from .common import Refusal, commit_texts, disk_text, keeps_crlf, read_text
from .initial_files import held_files, held_said
from .ledger import (IN_FORCE, PROPOSED, SUPERSEDED, display, in_the_way, lint, parse,
                     where)
from .render import (AGENTS_TARGET, TARGET, checkout_top, apply, block, gate_said, growth,
                     hand_said, hard_names, holds_markers, is_ledger, link_again, list_gate,
                     one_block, refuse_another, refuse_link_to_nothing, same_file,
                     seed_agents_text)
from .tree import shell_word

__all__ = ["cmd_init", "EMPTY"]

EMPTY = "# Decisions\n\n## %s\n\n## %s\n\n## %s\n" % (IN_FORCE, PROPOSED, SUPERSEDED)


def cmd_init(args, out, err):
    path = where(getattr(args, "ledger", None), os.getcwd())
    if getattr(args, "format", None) != "1" and linked_format2(path):
        # e5 R3 (n281): as `render` refuses it; `--format 1` refuses as before
        refuse_link_to_nothing(os.path.join(os.path.dirname(path), TARGET), "init")
    if getattr(args, "format", None) != "1" and unmarked_format2(path):
        # e1 R3 (c2 N5), with or without `--format 2`; r1 N2: `--format 1` refuses as before
        if getattr(args, "agents_md", False):
            # r1 N3: the flag is named, never dropped in silence
            named = getattr(args, "ledger", None)
            raise Refusal("init: --agents-md seeds no AGENTS.md beside a format-2 ledger that is "
                          "already there; nothing written; `agentik decisions init%s` adds the "
                          "block to %s" % (" --ledger %s" % shell_word(named) if named else "",
                                           display(os.path.join(os.path.dirname(path), TARGET))))
        return add_block2(path, out, err)
    if getattr(args, "format", None) == "2":
        return init_format2(args, out, err)
    if os.path.lexists(path):
        way = in_the_way(path)  # dc1 r1 F4, F5: a folder or a link to nothing is said
        if way:
            raise Refusal("init: %s; nothing written" % way)
        return add_block(path, out, err, agents_md=getattr(args, "agents_md", False))
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise Refusal("init: %s is no folder; nothing written" % folder)
    target = os.path.join(folder, TARGET)
    # dc1 r1 F3: by name, never by the disk, so `claude.md` refuses on a disk of either case
    if os.path.basename(path).casefold() == TARGET.casefold() or is_ledger(target, path):
        raise Refusal("init: the ledger %s would be its own CLAUDE.md; nothing written"
                      % display(path))
    old = read_text(target) if os.path.exists(target) else ""
    apply(old, "", display(target))  # markers that are not one block refuse before a write
    refuse_another(old, target, path, "init")  # d36 ruling 4 (dc1 r1 F1)
    was, crlf = disk_text(target), keeps_crlf(target)
    new = apply(old, block(parse(EMPTY, display(path)), path, target), display(target))
    one_block(new, display(target), "init")  # a text with not one block is never written
    writes = [(path, EMPTY), (target, new)]
    agents_path = os.path.join(folder, AGENTS_TARGET) if getattr(args, "agents_md", False) else None
    was_a, crlf_a, new_a = None, False, None
    if agents_path is not None and not is_ledger(agents_path, path) \
            and not same_file(agents_path, target):
        old_a = read_text(agents_path) if os.path.exists(agents_path) else ""
        apply(old_a, "", display(agents_path))
        base_a = old_a if old_a else seed_agents_text(new)
        refuse_another(base_a, agents_path, path, "init")
        was_a, crlf_a = disk_text(agents_path), keeps_crlf(agents_path)
        new_a = apply(base_a, block(parse(EMPTY, display(path)), path, agents_path),
                      display(agents_path))
        one_block(new_a, display(agents_path), "init")
        writes.append((agents_path, new_a))
    linked = hard_names(target)
    commit_texts(writes)  # all or none (dc1 r1 F2)
    linked = link_again(target, linked, "init", err)
    out.write("init: wrote %s: # Decisions and its three sections, empty\n" % display(path))
    out.write("init: wrote %s: %s\n" % (display(target), growth(was, new, crlf)))
    listed = [(path, list_gate(path, err, "init")),
              (target, list_gate(target, err, "init"))]
    listed += [(name, list_gate(name, err, "init")) for name in linked]
    if new_a is not None:
        out.write("init: wrote %s: %s\n" % (display(agents_path), growth(was_a, new_a, crlf_a)))
        listed.append((agents_path, list_gate(agents_path, err, "init")))
    gate_said(out, "init", listed)
    hand_said(out, "init", target, old)  # dc3 R2
    next_act(out, target)
    scan_said(out, "init", path, [path, target] + ([agents_path] if new_a is not None else []))
    return 0


def scan_said(out, verb, path, files):
    """s4c R4: the line, after the others, on the files written that a repo's secret or
    hygiene scan may flag, as paths or globs to copy; it names no tool. r1 B3: each is
    relative to the folder of the ledger at `path`, the same from any working directory."""
    place = os.path.dirname(os.path.abspath(path))
    out.write("%s: a repo's secret or hygiene scan may flag these written files: %s\n"
              % (verb, ", ".join(os.path.relpath(f, place) for f in files)))


# d48 R1: a format-2 ledger's front matter; the rest of DECISIONS.md is its render
FRONT2 = "---\nformat: 2\n---\n"


def union_held(text):
    """s4f1 R4: True when a line of the `.gitattributes` text `text` is the union line once
    its blanks are made one space and a leading `/` is dropped."""
    from . import format2
    return any(" ".join(line.split()).lstrip("/") == format2.UNION
               for line in text.splitlines())


def init_format2(args, out, err):
    """d48 R1: where format 1's `init` writes its ledger, `DECISIONS.md` with `format: 2` and
    the empty live view, `decisions/proposed/`, an empty `decisions/log.jsonl` and the block
    as format 1 writes it; in a checkout, `decisions/log.jsonl merge=union` once in the
    `.gitattributes` beside the ledger. All or none; a ledger already there is refused."""
    from . import adrlog, format2
    path = where(getattr(args, "ledger", None), os.getcwd())
    if os.path.lexists(path):
        way = in_the_way(path)
        if way:
            raise Refusal("init: %s; nothing written" % way)
        # c2 R2 (n203): `render` writes the block where CLAUDE.md is absent or holds one;
        # c2 r1 B2: a name on disk, a link to nothing among them, with no markers gets no hint
        target = os.path.join(os.path.dirname(path), TARGET)
        named = getattr(args, "ledger", None)
        text = read_text(target) if os.path.exists(target) else ""
        hint = "" if os.path.lexists(target) and not holds_markers(text) else \
            "; `agentik decisions render%s` writes its block" % (
                " --ledger %s" % shell_word(named) if named else "")
        raise Refusal("init: a ledger is already at %s; nothing written%s" % (path, hint))
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise Refusal("init: %s is no folder; nothing written" % folder)
    target = os.path.join(folder, TARGET)
    if os.path.basename(path).casefold() == TARGET.casefold() or is_ledger(target, path):
        raise Refusal("init: the ledger %s would be its own CLAUDE.md; nothing written"
                      % display(path))
    adrs = format2.folder_of(path)
    try:
        held = held_files(adrs)
    except OSError as exc:
        # s4c r1 B2: a folder that cannot be listed counts as holding a file
        raise Refusal("init: %s cannot be listed: %s; nothing written"
                      % (display(exc.filename or adrs), exc.strerror or exc)) from exc
    if held:
        # s4c R5, r1 B1: the temp files and empty folders an interrupted run left count as
        # absent; a written file is named
        raise Refusal("init: %s is already there%s; nothing written"
                      % (display(adrs), held_said(adrs, held, display)))
    state = adrlog.State({}, [])
    view = format2.live_view(FRONT2, state)
    texts = [(path, view), (os.path.join(adrs, adrlog.LOG), "")]
    said = []
    for dest in [target] + ([os.path.join(folder, AGENTS_TARGET)]
                            if getattr(args, "agents_md", False) else []):
        if dest != target and (is_ledger(dest, path) or same_file(dest, target)):
            continue
        old = read_text(dest) if os.path.exists(dest) else ""
        apply(old, "", display(dest))
        base = old if old or dest == target else seed_agents_text(texts[2][1])
        refuse_another(base, dest, path, "init")
        new = apply(base, block(format2.View(view, state), path, dest), display(dest))
        one_block(new, display(dest), "init")
        texts.append((dest, new))
        said.append((dest, disk_text(dest), new, keeps_crlf(dest), old))
    attributes = os.path.join(folder, ".gitattributes")
    union = None
    if checkout_top(os.path.abspath(path)) is not None:
        old = read_text(attributes) if os.path.exists(attributes) else ""
        if not union_held(old):
            union = old + ("\n" if old and not old.endswith("\n") else "") + format2.UNION + "\n"
            texts.append((attributes, union))
    linked = hard_names(target)
    made = [p for p in (adrs, os.path.join(adrs, format2.DRAFTS)) if not os.path.isdir(p)]
    for place in made:
        os.mkdir(place)
    try:
        commit_texts(texts)  # all or none
    except Refusal:
        for place in reversed(made):
            os.rmdir(place)
        raise
    linked = link_again(target, linked, "init", err)
    out.write("init: wrote %s: format 2, the live view of no ADR\n" % display(path))
    out.write("init: wrote %s, empty, and %s/ for drafts\n" % (
        display(os.path.join(adrs, adrlog.LOG)), display(os.path.join(adrs, format2.DRAFTS))))
    for dest, was, new, crlf, _old in said:
        out.write("init: wrote %s: %s\n" % (display(dest), growth(was, new, crlf)))
    if union is not None:
        out.write("init: wrote %s: `%s`, so two clones' log lines merge\n"
                  % (display(attributes), format2.UNION))
    listed = format2.list_gates(path, err, "init") + [
        (dest, list_gate(dest, err, "init")) for dest in [d for d, *_rest in said] + linked]
    gate_said(out, "init", listed)
    for dest, _was, _new, _crlf, old in said:
        hand_said(out, "init", dest, old)
    next_act2(out, target)
    scan_said(out, "init", path, [path, os.path.join(adrs, adrlog.LOG)] +
              [dest for dest, *_rest in said] + ([attributes] if union is not None else []))
    return 0


def next_act2(out, target):
    out.write("init: next, `agentik decisions propose --title T --area A` writes a draft ADR, "
              "and `agentik decisions accept N --source S` records it and reaches %s\n"
              % display(target))


def linked_format2(path):
    """e5 R3 (n281): True where the file at `path` is a format-2 ledger this version reads
    and the CLAUDE.md beside it is a link to nothing."""
    from . import format2
    target = os.path.join(os.path.dirname(path), TARGET)
    if not os.path.islink(target) or os.path.exists(target) or not os.path.isfile(path) \
            or os.path.basename(path).casefold() == TARGET.casefold():
        return False
    return format2.located(path, os.path.dirname(path)) is not None


def unmarked_format2(path):
    """e1 R3 (c2 N5): True where the file at `path` is a format-2 ledger this version reads
    and the CLAUDE.md beside it is a file that holds no marker line, the case `render`
    refuses and names `init` for."""
    from . import format2
    target = os.path.join(os.path.dirname(path), TARGET)
    if not os.path.isfile(path) or not os.path.isfile(target) or is_ledger(target, path) \
            or os.path.basename(path).casefold() == TARGET.casefold():
        return False
    if format2.located(path, os.path.dirname(path)) is None:
        return False
    try:
        return not holds_markers(read_text(target))
    except Refusal:
        return False  # an unreadable CLAUDE.md is refused where it was before


def add_block2(path, out, err):
    """e1 R3 (c2 N5): the block from the format-2 ledger at `path` under the lines of the
    CLAUDE.md beside it, which holds none, as format 1's `add_block` adds it; the ledger,
    its ADR folder and its log untouched. A lint problem prints as `render` prints it,
    exit 1, nothing written."""
    from . import adrlog, format2
    folder = format2.folder_of(path)
    problems = format2.problems_of(path, folder)
    if problems:
        out.writelines(problem + "\n" for problem in problems)
        return 1
    target = os.path.join(os.path.dirname(path), TARGET)
    old = read_text(target)
    refuse_another(old, target, path, "init")
    view = format2.View(read_text(path), adrlog.fold(folder))
    was, crlf = disk_text(target), keeps_crlf(target)
    new = apply(old, block(view, path, target), display(target))
    one_block(new, display(target), "init")
    linked = hard_names(target)
    commit_texts([(target, new)])
    linked = link_again(target, linked, "init", err)
    out.write("init: %s is already there; it stays as it is\n" % display(path))
    out.write("init: wrote %s: %s\n" % (display(target), growth(was, new, crlf)))
    gate_said(out, "init", [(name, list_gate(name, err, "init")) for name in [target] + linked])
    hand_said(out, "init", target, old)
    next_act2(out, target)
    scan_said(out, "init", path, [target])
    return 0


def next_act(out, target):
    out.write("init: next, `agentik decisions new` records a question; its answer becomes "
              "an entry and reaches %s\n" % display(target))


def add_block(path, out, err, agents_md=False):
    """dc2 R4: the block from the ledger at `path`, which is there, into the CLAUDE.md beside
    it when that file holds no block or is absent; with `agents_md`, also seeds AGENTS.md
    when CLAUDE.md already holds its block."""
    already = Refusal("init: a ledger is already at %s; nothing written" % path)
    target = os.path.join(os.path.dirname(path), TARGET)
    if not os.path.isfile(path) or os.path.basename(path).casefold() == TARGET.casefold() \
            or is_ledger(target, path):
        raise already
    old = read_text(target) if os.path.exists(target) else ""
    if holds_markers(old):
        apply(old, "", display(target))  # markers that are not one block say so
        if not agents_md:
            raise already
        agents_path = os.path.join(os.path.dirname(path), AGENTS_TARGET)
        old_a = read_text(agents_path) if os.path.exists(agents_path) else ""
        if holds_markers(old_a):
            apply(old_a, "", display(agents_path))
            raise already
        ledger, problems = lint(path)
        if problems:
            for name, line, message in problems:
                out.write("%s:%d: %s\n" % (name, line, message))
            return 1
        base_a = old_a if old_a else seed_agents_text(old)
        refuse_another(base_a, agents_path, path, "init")
        was_a, crlf_a = disk_text(agents_path), keeps_crlf(agents_path)
        new_a = apply(base_a, block(ledger, path, agents_path), display(agents_path))
        one_block(new_a, display(agents_path), "init")
        commit_texts([(agents_path, new_a)])
        out.write("init: %s is already there; it stays as it is\n" % display(path))
        out.write("init: wrote %s: %s\n" % (display(agents_path), growth(was_a, new_a, crlf_a)))
        gate_said(out, "init", [(agents_path, list_gate(agents_path, err, "init"))])
        hand_said(out, "init", agents_path, old_a)
        next_act(out, agents_path)
        scan_said(out, "init", path, [agents_path])
        return 0
    ledger, problems = lint(path)
    if problems:
        for name, line, message in problems:
            out.write("%s:%d: %s\n" % (name, line, message))
        return 1
    refuse_another(old, target, path, "init")
    was, crlf = disk_text(target), keeps_crlf(target)
    new = apply(old, block(ledger, path, target), display(target))
    one_block(new, display(target), "init")  # a text with not one block is never written
    writes = [(target, new)]
    agents_path = os.path.join(os.path.dirname(path), AGENTS_TARGET) if agents_md else None
    was_a, crlf_a, new_a, old_a = None, False, None, ""
    if agents_path is not None and not is_ledger(agents_path, path) \
            and not same_file(agents_path, target):
        old_a = read_text(agents_path) if os.path.exists(agents_path) else ""
        if not holds_markers(old_a):
            base_a = old_a if old_a else seed_agents_text(new)
            refuse_another(base_a, agents_path, path, "init")
            was_a, crlf_a = disk_text(agents_path), keeps_crlf(agents_path)
            new_a = apply(base_a, block(ledger, path, agents_path), display(agents_path))
            one_block(new_a, display(agents_path), "init")
            writes.append((agents_path, new_a))
    linked = hard_names(target)
    commit_texts(writes)
    linked = link_again(target, linked, "init", err)
    out.write("init: %s is already there; it stays as it is\n" % display(path))
    out.write("init: wrote %s: %s\n" % (display(target), growth(was, new, crlf)))
    listed = [(name, list_gate(name, err, "init")) for name in [target] + linked]
    if new_a is not None:
        out.write("init: wrote %s: %s\n" % (display(agents_path), growth(was_a, new_a, crlf_a)))
        listed.append((agents_path, list_gate(agents_path, err, "init")))
    gate_said(out, "init", listed)
    hand_said(out, "init", target, old)  # dc3 R2
    next_act(out, target)
    scan_said(out, "init", path, [target] + ([agents_path] if new_a is not None else []))
    return 0
