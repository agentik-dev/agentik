"""Dual `CLAUDE.md` + `AGENTS.md` rendering and Antigravity `ask_question` formatting."""

import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess

from .io_util import atomic_write_text, new_file_mode
from .yaml_lite import find_git_top, find_ledger_top

__all__ = [
    "BEGIN",
    "END",
    "cmd_ask",
    "cmd_render",
    "is_gated_path",
    "sync_agents_md",
]

BEGIN = "<!-- BEGIN GENERATED: decisions -->"
END = "<!-- END GENERATED: decisions -->"
GATES_HEAD = (
    "# The edit gates: the files below are refused to an edit tool and a shell write;\n"
    "# change one through the instruct skill. A path or glob a line; `agentik\n"
    "# decisions render` and `answer` add the files they write.\n"
)
Q_HEAD_RE = re.compile(r"^##\s+(\d+)\.\s+(.+?)\s*$")
OPT_RE = re.compile(r"^-\s+\*\*(.+?)\.\*\*\s*(.*)$")


def _extract_block(text):
    lines = text.splitlines(keepends=True)
    b_idx = e_idx = None
    fence = None
    for i, line in enumerate(lines):
        s = line.lstrip()
        if s.startswith("```") or s.startswith("~~~"):
            ch = s[0]
            fence = None if fence == ch else (fence or ch)
            continue
        if fence is not None:
            continue
        if line.strip() == BEGIN and b_idx is None:
            b_idx = i
        elif line.strip() == END and b_idx is not None and e_idx is None:
            e_idx = i
    if b_idx is None or e_idx is None or e_idx < b_idx:
        return None
    return b_idx, e_idx, lines


def _write_project_file(path, text):
    try:
        mode = stat.S_IMODE(os.lstat(path).st_mode)
    except FileNotFoundError:
        mode = new_file_mode()  # a new project file is 0666 less the umask, as open() makes it
    atomic_write_text(path, text, mode=mode)


def _ensure_hygiene_allow(repo_top):
    allow_path = os.path.join(repo_top, ".hygiene-allow")
    if not os.path.isfile(allow_path):
        return False
    with open(allow_path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines(keepends=True)
    claude_idx = None
    for idx, raw in enumerate(lines):
        code = raw.split("#", 1)[0].strip()
        if not code or ":" not in code:
            continue
        glob, _sep, groups = code.rpartition(":")
        glob = glob.strip()
        names = {g.strip() for g in groups.split(",") if g.strip()}
        if glob == "AGENTS.md" and "sibling" in names:
            return False
        if glob == "CLAUDE.md" and "sibling" in names and claude_idx is None:
            claude_idx = idx
    if claude_idx is None:
        return False
    if not lines[claude_idx].endswith("\n"):
        lines[claude_idx] = lines[claude_idx] + "\n"
    lines.insert(claude_idx + 1, "AGENTS.md: sibling\n")
    _write_project_file(allow_path, "".join(lines))
    return True


def _ensure_edit_gate(repo_top, rel_entry):
    gates_path = os.path.join(repo_top, ".claude", "edit-gates")
    existing = ""
    if os.path.isfile(gates_path):
        with open(gates_path, encoding="utf-8", errors="replace") as fh:
            existing = fh.read()
        if rel_entry in [ln.strip() for ln in existing.splitlines()]:
            return False
    body = GATES_HEAD if not existing else (existing if existing.endswith("\n") else existing + "\n")
    os.makedirs(os.path.dirname(gates_path), exist_ok=True)
    _write_project_file(gates_path, body + rel_entry + "\n")
    return True


def is_gated_path(target_path, cwd=None):
    """Return `(True, gates_file)` if `target_path` matches a checkout's `.claude/edit-gates`.

    The path is read as written and again with its symbolic links resolved, the working folder's
    and the target's, and a match of either gates it. So a link never reaches a gated file
    ungated, and a path gated as written stays gated wherever its links lead. A `..` is read
    both ways: after the link it follows, as the system opens the path, and as text."""
    joined = os.path.join(cwd, target_path) if cwd else target_path
    apath = os.path.abspath(joined)
    found = _gate_match(apath, cwd)
    if found[0]:
        return found
    real_cwd = os.path.realpath(cwd) if cwd else None
    for real in dict.fromkeys((os.path.realpath(joined), os.path.realpath(apath))):
        if real == apath and real_cwd == cwd:
            continue
        found = _gate_match(real, real_cwd)
        if found[0]:
            return found
    return False, None


def _gate_match(apath, cwd):
    top = find_git_top(apath) or (find_git_top(cwd) if cwd else None)
    if not top:
        return False, None
    gates_path = os.path.join(top, ".claude", "edit-gates")
    if not os.path.isfile(gates_path):
        return False, None
    rel = os.path.relpath(apath, top).replace(os.sep, "/")
    try:
        with open(gates_path, encoding="utf-8", errors="replace") as fh:
            patterns = [
                ln.strip()
                for ln in fh
                if ln.strip() and not ln.lstrip().startswith("#")
            ]
    except OSError:
        return False, None
    for pat in patterns:
        if rel == pat or fnmatch.fnmatch(rel, pat) or os.path.basename(apath) == pat:
            return True, gates_path
    return False, None


def _agents_block_from_claude_block(block_lines):
    rewritten = []
    for line in block_lines:
        if line.startswith("Generated from `") and "by `agentik decisions render`" in line:
            line = line.replace(
                "by `agentik decisions render`",
                "by `agentik decisions render --into AGENTS.md`",
            )
        rewritten.append(line)
    return "".join(rewritten)


def sync_agents_md(repo_dir, check_only=False, dry_run=False):
    """Synchronize `AGENTS.md` beside `DECISIONS.md` and `CLAUDE.md` with zero em-dashes."""
    top = find_ledger_top(repo_dir) or os.path.abspath(repo_dir)
    ledger_path = os.path.join(top, "DECISIONS.md")
    claude_path = os.path.join(top, "CLAUDE.md")
    agents_path = os.path.join(top, "AGENTS.md")

    if not os.path.isfile(ledger_path) or not os.path.isfile(claude_path):
        return {"ok": True, "status": "skipped", "reason": "no DECISIONS.md + CLAUDE.md pair"}

    # A ledger excludes the content-only AGENTS.md link exception.
    for path in (claude_path, agents_path, os.path.join(top, ".hygiene-allow"),
                 os.path.join(find_git_top(top) or top, ".claude", "edit-gates")):
        if os.path.lexists(path) and not stat.S_ISREG(os.lstat(path).st_mode):
            return {"ok": False, "status": "error", "path": path, "reason": f"{path} must be a regular file"}
    with open(claude_path, encoding="utf-8") as fh:
        claude_text = fh.read()
    found = _extract_block(claude_text)
    if found is None:
        return {"ok": False, "status": "error", "reason": "CLAUDE.md holds no GENERATED block"}

    b_idx, e_idx, c_lines = found
    agents_block = _agents_block_from_claude_block(c_lines[b_idx : e_idx + 1])

    if os.path.isfile(agents_path):
        with open(agents_path, encoding="utf-8") as fh:
            old_agents = fh.read()
        a_found = _extract_block(old_agents)
        if a_found is not None:
            ab_idx, ae_idx, a_lines = a_found
            new_agents = "".join(a_lines[:ab_idx]) + agents_block + "".join(a_lines[ae_idx + 1 :])
        else:
            prefix = old_agents.rstrip("\n")
            new_agents = (prefix + "\n\n" if prefix else "") + agents_block
    else:
        old_agents = ""
        header = "".join(c_lines[:b_idx]).replace("\u2014", ": ")
        new_agents = header + agents_block

    new_agents = new_agents.replace("\u2014", ": ")
    stale = old_agents != new_agents
    if check_only:
        return {
            "ok": not stale,
            "status": "stale" if stale else "fresh",
            "path": agents_path,
        }
    if dry_run:
        return {
            "ok": True,
            "status": "would_write" if stale else "fresh",
            "path": agents_path,
        }
    if stale:
        _write_project_file(agents_path, new_agents)
    git_top = find_git_top(top) or top
    rel_agents = os.path.relpath(agents_path, git_top).replace(os.sep, "/")
    gated = _ensure_edit_gate(git_top, rel_agents)
    hygiene_added = _ensure_hygiene_allow(top)
    return {
        "ok": True,
        "status": "wrote" if stale else "fresh",
        "path": agents_path,
        "gate_added": gated,
        "hygiene_allow_added": hygiene_added,
    }


def _parse_open_questions_agy(qpath, wanted_numbers=None):
    if not os.path.isfile(qpath):
        return []
    with open(qpath, encoding="utf-8") as fh:
        lines = fh.read().splitlines()

    blocks = []
    cur = None
    section = None
    for line in lines:
        if line.startswith("## Decided") or line.startswith("## Answered"):
            break
        m = Q_HEAD_RE.match(line)
        if m:
            if cur is not None:
                blocks.append(cur)
            cur = {
                "number": int(m.group(1)),
                "title": m.group(2).strip(),
                "stands": [],
                "choice": [],
                "options": [],
                "recommend": [],
                "answered": False,
            }
            section = None
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("<!--") and s.endswith("-->"):
            continue
        if s.startswith("**Where things stand.**"):
            section = "stands"
            rest = s[len("**Where things stand.**") :].strip()
            if rest:
                cur["stands"].append(rest)
        elif s.startswith("**The choice.**"):
            section = "choice"
            rest = s[len("**The choice.**") :].strip()
            if rest:
                cur["choice"].append(rest)
        elif s.startswith("**What each answer sets in motion.**"):
            section = "options"
        elif s.startswith("**Recommendation.**"):
            section = "recommend"
            rest = s[len("**Recommendation.**") :].strip()
            if rest:
                cur["recommend"].append(rest)
        elif s.startswith("**Report.**"):
            section = "report"
        elif s.startswith("**Your answer:**"):
            section = "answer"
            if s[len("**Your answer:**") :].strip():
                cur["answered"] = True
        elif section == "answer" and s:
            cur["answered"] = True
        elif section == "options" and s.startswith("- **"):
            om = OPT_RE.match(s)
            if om:
                raw_label = om.group(1).strip()
                if raw_label.endswith(" (Recommended)"):
                    raw_label = raw_label[: -len(" (Recommended)")].strip()
                cur["options"].append((raw_label, om.group(2).strip()))
        elif section in ("stands", "choice", "recommend") and s:
            cur[section].append(s)

    if cur is not None:
        blocks.append(cur)

    wanted = set(wanted_numbers or [])
    items = []
    for b in blocks:
        if b["answered"]:
            continue
        if wanted and b["number"] not in wanted:
            continue
        stands = " ".join(b["stands"]).strip()
        choice = " ".join(b["choice"]).strip()
        rec_full = " ".join(b["recommend"]).strip()
        rec_first = rec_full.split(". ", 1)[0].strip()
        if rec_first and rec_first[-1] not in ".!?":
            rec_first += "."
        opts = []
        for idx, (label, effect) in enumerate(b["options"]):
            desc = effect
            if idx == 0 and rec_first and rec_first.lower() not in desc.lower():
                if desc and desc[-1] not in ".!?":
                    desc += "."
                desc = (" ".join(filter(None, [desc, rec_first]))).strip()
            pref = "(Recommended) " if idx == 0 else ""
            opt_str = ("%s%s: %s" % (pref, label, desc)) if desc else ("%s%s" % (pref, label))
            opts.append(opt_str.replace("\u2014", ": "))
        q_text = "[Decision %d: %s] %s" % (
            b["number"],
            b["title"],
            " ".join(filter(None, [stands, choice])),
        )
        items.append({
            "question": q_text.replace("\u2014", ": "),
            "options": opts,
            "is_multi_select": False,
        })

    return [{"questions": items[i : i + 4]} for i in range(0, len(items), 4)]


def cmd_render(args, out, err):
    repo = os.path.abspath(args.repo or os.getcwd())
    top = find_ledger_top(repo) or repo
    ledger_path = os.path.join(top, "DECISIONS.md")
    env = getattr(args, "_env", None)
    env = os.environ if env is None else env
    dec_bin = shutil.which("agentik-decisions", path=env.get("PATH", ""))
    rc = 0
    if dec_bin and os.path.isfile(ledger_path):
        cmd = [dec_bin, "render", "--ledger", ledger_path]
        if args.check:
            cmd.append("--check")
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        if proc.stdout:
            out.write(proc.stdout)
        if proc.stderr:
            err.write(proc.stderr)
        rc = proc.returncode
        # The file the lookup found, by name, so that a log shows what was read (hq ruling R11).
        out.write("render: read %s (agentik-decisions exit %d)\n" % (ledger_path, rc))
        if rc != 0 and not args.check:
            return rc
    elif os.path.isfile(ledger_path):
        out.write("render: %s not linted: agentik-decisions is not on PATH\n" % ledger_path)

    if args.agents_md:
        res = sync_agents_md(top, check_only=args.check)
        if args.check:
            if not res["ok"]:
                out.write("render: %s is stale\n" % res.get("path", "AGENTS.md"))
                rc = 1
            elif res.get("status") == "fresh":
                out.write("render: %s is fresh\n" % res.get("path", "AGENTS.md"))
        else:
            if not res["ok"]:
                err.write("render: %s\n" % res.get("reason", "failed"))
                return 2
            out.write("render: %s: %s\n" % (res.get("path", "AGENTS.md"), res["status"]))
    return rc


def cmd_ask(args, out, err):
    repo = os.path.abspath(args.repo or os.getcwd())
    top = find_ledger_top(repo) or repo
    if args.format == "claude":
        env = getattr(args, "_env", None)
        env = os.environ if env is None else env
        dec_bin = shutil.which("agentik-decisions", path=env.get("PATH", ""))
        if dec_bin:
            cmd = [dec_bin, "ask", "--ledger", os.path.join(top, "DECISIONS.md")] + [
                str(n) for n in (args.numbers or [])
            ]
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180)
            if proc.stdout:
                out.write(proc.stdout)
            if proc.stderr:
                err.write(proc.stderr)
            return proc.returncode
    calls = _parse_open_questions_agy(
        os.path.join(top, "OPEN-QUESTIONS.md"), wanted_numbers=args.numbers
    )
    out.write(json.dumps(calls, indent=2, ensure_ascii=False) + "\n")
    return 0
