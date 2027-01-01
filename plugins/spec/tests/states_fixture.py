"""The folders of `tests/fixtures/requirements/states/`: how each is made, and how a test reads
one.

A folder holds what a requirements key's folder holds after its runs (each frozen copy
`<revision>.md`, `intake.jsonl`, `allocation.jsonl`, `proposals.jsonl`), the statements lists
`statements-<repo>.json` its runs read, `status.json`, the object `status <key> --json`
gives for it, and `STATUS.md`, the file `status <key>` prints and `--write` writes for it. The
key is `bakery`; the lists are those of the made-up repos `oven-app` and `till-app`.
`make(name, dest)` builds one by this tool's own verbs (`intake`, `raise`, `allocation`) in a
temp git checkout with a temp home and a fixed date; `read(name)` gives what
`states.states_of` takes, read with the tool's readers. The folders are made once and
kept; a test reads them from disk and never makes one:

    PYTHONPATH=plugin/lib python3 -m tests.states_fixture [<name>...]
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "plugin", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

TOP = os.path.join(ROOT, "tests", "fixtures", "requirements", "states")
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
KEY = "bakery"
LOGS = ("intake.jsonl", "allocation.jsonl", "proposals.jsonl")
DATE = "2026-12-01"

R12 = "When an order is paid, the shop shall print a ticket for the bakers."
R12_NEW = "When an order is paid, the shop shall print a ticket for the bakers within 5 seconds."


def text(revision, r12=R12, priority="must", removed=(), questions=()):
    """A revision of the key's requirements file."""
    sentences = [("R1.1", "When a customer orders a cake, the shop shall record the flavour "
                          "and the day of collection."),
                 ("R1.2", r12),
                 ("R1.3", "When an order is cancelled, the shop shall tell the bakers.")]
    second = [("R2.1", "The shop shall show the orders of the day on its first screen."),
              ("R2.2", "The shop shall show each order's flavour beside its name.")]
    gone = dict(removed)

    def block(items):
        return "".join("- %s: %s\n" % (i, s) for i, s in items if i not in gone)
    parts = ["---\nformat: requirements/1\nkey: %s\ntitle: The cake orders\nrevision: %d\n"
             "status: ready\n---\n\n" % (KEY, revision),
             "## Problem\n\nA bakery takes cake orders on paper slips, and a slip lost before "
             "the day of collection is a cake not baked.\n\n",
             "## Goals\n\n- G1: Every paid order reaches the bakers on the day it is paid.\n\n",
             "## Non-goals\n\n- N1: Taking payment online.\n\n",
             "## Requirements\n\n### R1: Orders\nPriority: %s\n\n%s\n" % (priority,
                                                                         block(sentences)),
             "### R2: Screens\nPriority: should\n\n%s\n" % block(second),
             "## Qualities\n\n- Q1: Ticket time. Scale: seconds from payment to the printed "
             "ticket. Meter: the shop's own timing over one week. Must: 10 or less.\n"]
    if questions:
        parts.append("\n## Open questions\n\n" + "".join(
            "- ?%d (%s): %s\n" % (n, ids, q) for n, (ids, q) in enumerate(questions, 1)))
    if removed:
        parts.append("\n## Removed\n\n" + "".join("- %s: %s\n" % pair for pair in removed))
    return "".join(parts)


def proof(state, expected=True, tests=()):
    return {"state": state, "expected": expected,
            "tests": [{"path": "features/%s" % p, "line": n, "failed": f} for p, n, f in tests]}


def stmt(repo, ident, text_, record=1, with_proof=None):
    s = {"repo": repo, "id": ident, "text": text_, "record": record, "area": "Orders",
         "adr": None, "rewords": [], "replaces": []}
    if with_proof is not None:
        s["proof"] = with_proof
    return s


def oven(with_proof=True):
    """The list of `oven-app`: 1.1 proven, 1.2 cited, 1.3 contradicted, 1.4 expects no proof,
    and 2.1 retired by spec record 3."""
    p = (lambda *a, **k: proof(*a, **k)) if with_proof else (lambda *a, **k: None)
    obj = {"schema": "agentik.spec.statements/1", "ok": True, "tool": "spec",
           "repo": "oven-app", "statements": [
               stmt("oven-app", "1.1", "The till MUST print a ticket for each paid order.",
                    with_proof=p("proven", tests=[("ticket.feature", 4, False)])),
               stmt("oven-app", "1.2", "The till MUST list the orders of the day.",
                    with_proof=p("cited", tests=[("orders.feature", 3, False)])),
               stmt("oven-app", "1.3", "The till MUST tell the bakers of a cancelled order.",
                    with_proof=p("contradicted", tests=[("cancel.feature", 6, True)])),
               stmt("oven-app", "1.4", "The ticket MAY carry the shop's name.",
                    with_proof=p("uncited", expected=False))],
           "removed": [dict(stmt("oven-app", "2.1", "The till MUST mail each order."),
                            record=2, by={"record": 3, "kind": "retires",
                                          "statement": None})]}
    if with_proof:
        obj["results"] = 1
    return obj


ALL = ("R1.1", "R1.2", "R1.3", "R2.1", "R2.2", "Q1")


def to(ids, *values):
    return [("allocation", KEY) + tuple(ids) + tuple(w for v in values for w in ("--to", v))]


def raise_(kind, against, proposed=None):
    argv = ("raise", KEY, "--kind", kind) + tuple(w for i in against for w in ("--against", i))
    argv += ("--from", "a row", "--reason", "The %s reads two ways." % kind)
    return [argv + (("--proposed", proposed) if proposed else ())]


def but(*ids):
    return [i for i in ALL if i not in ids]


def kind_case(kind):
    against = ["R1.3"] if kind == "uncovered" else ["R1.2", "R1.3"]
    return [("intake", text(1))] + raise_(kind, against, R12_NEW if kind == "uncovered"
                                          else None) \
        + to(but("R1.3"), "oven-app/1.1") + [("allocation", KEY, "R1.3", "--proposal", "P1")]


CASES = {
    "removed": [("intake", text(1))] + to(but("R2.1"), "oven-app/1.1")
    + [("allocation", KEY, "R2.1", "--defer", "Waits for the new screen.")]
    + [("intake", text(2, removed=[("R1.3", "Cancelled orders are rung through."),
                                   ("R2.1", "The first screen is the till's.")]))],
    "held": [("intake", text(1, questions=[("R1.2", "Does a ticket go to each baker?")]))]
    + to(but("R1.2"), "oven-app/1.1"),
    "question": [("intake", text(1))] + raise_("question", ["R1.2"])
    + to(ALL, "oven-app/1.1"),
    "diverged": [("intake", text(1))] + raise_("diverged", ["R1.2"])
    + to(ALL, "oven-app/1.1"),
    "owed": [("intake", text(1))] + to(ALL, "oven-app/1.1")
    + [("intake", text(2, r12=R12_NEW))],
    "deferred": [("intake", text(1))] + to(but("R1.2"), "oven-app/1.1")
    + [("allocation", KEY, "R1.2", "--defer", "Waits for the new printer.")],
    "suspect": [("intake", text(1))] + to(but("R1.2"), "oven-app/1.1")
    + to(["R1.2"], "oven-app/2.1"),
    "contradicted": [("intake", text(1))] + to(but("R1.2"), "oven-app/1.1")
    + to(["R1.2"], "oven-app/1.3"),
    "specified": [("intake", text(1))] + to(but("R1.2"), "oven-app/1.1")
    + to(["R1.2"], "oven-app/1.2"),
    "proven": [("intake", text(1))] + to(but("R1.2", "R1.3"), "oven-app/1.1")
    + to(["R1.2"], "oven-app/1.1", "oven-app/1.4") + to(["R1.3"], "oven-app/1.4"),
    "order": [("intake", text(1))] + raise_("question", ["R1.1", "R1.3"])
    + raise_("diverged", ["R2.1"]) + to(["R1.1"], "oven-app/1.1")
    + [("intake", text(2, r12=R12_NEW, removed=[("R1.1", "Flavours are on the slip.")],
                       questions=[("R1.2", "Within 5 seconds of what?")]))]
    + to(["R1.3"], "oven-app/2.1") + [("allocation", KEY, "R2.1", "--defer", "Waits.")]
    + to(["Q1"], "oven-app/2.1", "oven-app/1.3") + to(["R2.2"], "oven-app/1.3", "oven-app/1.2"),
    "choices": [("intake", text(1))] + to(but("R1.2", "R1.3"), "oven-app/1.1")
    + [("allocation", KEY, "R1.2", "--choice", "oven-app/4"),
       ("allocation", KEY, "R1.3", "--to", "oven-app/1.1", "--choice", "oven-app/4")],
    "unread": [("intake", text(1))] + to(but("R1.2"), "oven-app/1.1")
    + to(["R1.2"], "till-app/1.1"),
    "no-proof": [("intake", text(1))] + to(ALL, "oven-app/1.1"),
    "stale": [("intake", text(1))] + raise_("question", ["R1.2"]) + raise_("question", ["R1.3"])
    + raise_("question", ["R2.1"]) + to(ALL, "oven-app/1.1")
    + [("intake", text(2, r12=R12_NEW, priority="should"))]
    + to(["R1.1", "R1.3", "R2.1"], "oven-app/1.1"),
}
for _kind in ("question", "cannot-meet", "diverged", "uncovered", "remark"):
    CASES["kind-" + _kind] = kind_case(_kind)
# the lists each folder holds
LISTS = dict((name, {"oven-app": oven(name != "no-proof")}) for name in CASES)


def make(name, dest):
    """The folder `name` built at `dest` by the tool's verbs."""
    tmp = tempfile.mkdtemp(prefix="spec-states-")
    try:
        env = {"HOME": os.path.join(tmp, "home"), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull, "AGENTIK_SPEC_DATE": DATE,
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        os.makedirs(env["HOME"])
        repo = os.path.join(tmp, "shop")
        os.makedirs(os.path.join(repo, "requirements"))
        subprocess.run(["git", "-C", repo, "init", "-q"], env=env, check=True)
        live = os.path.join(repo, "requirements", KEY + ".md")
        for step in CASES[name]:
            if step[0] == "intake":
                with open(live, "w", encoding="utf-8") as fh:
                    fh.write(step[1])
                step = ("intake", "requirements/%s.md" % KEY)
            p = subprocess.run([LAUNCHER] + list(step), cwd=repo, env=env,
                               capture_output=True, timeout=scaled(60))
            if p.returncode != 0:
                raise SystemExit("%s: %s: %s" % (name, " ".join(step), p.stderr.decode()))
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(os.path.join(repo, "requirements", KEY), dest)
        for f in LOGS:
            if not os.path.exists(os.path.join(dest, f)):
                open(os.path.join(dest, f), "wb").close()
        for repo_name, obj in LISTS[name].items():
            with open(os.path.join(dest, "statements-%s.json" % repo_name), "w",
                      encoding="utf-8") as fh:
                fh.write(json.dumps(obj, indent=2) + "\n")
        argv = ["status", KEY, "--json"] + [w for f in lists_of(dest) for w in ("--statements", f)]
        p = subprocess.run([LAUNCHER] + argv, cwd=repo, env=env, capture_output=True,
                           timeout=scaled(60))
        if p.returncode != 0:
            raise SystemExit("%s: status: %s" % (name, p.stderr.decode()))
        with open(os.path.join(dest, "status.json"), "wb") as fh:
            fh.write(p.stdout)
        p = subprocess.run([LAUNCHER] + [w for w in argv if w != "--json"], cwd=repo, env=env,
                           capture_output=True, timeout=scaled(60))
        if p.returncode != 0:
            raise SystemExit("%s: status: %s" % (name, p.stderr.decode()))
        with open(os.path.join(dest, "STATUS.md"), "wb") as fh:
            fh.write(p.stdout)
    finally:
        shutil.rmtree(tmp, True)


def lists_of(folder):
    """The statements lists a folder holds, in name order."""
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder))
            if n.startswith("statements-") and n.endswith(".json")]


def read(name):
    """(history, lines, known, lists) of the folder `name`, read by the tool's readers."""
    folder = os.path.join(TOP, name)
    return read_at(folder, lists_of(folder))


def read_at(folder, lists):
    """(history, lines, known, lists) of the key folder `folder` and the list files `lists`."""
    from spec import allocation, intake, proposals
    history = intake.read_log(os.path.join(folder, "intake.jsonl"), KEY)
    lines = allocation.read_log(os.path.join(folder, "allocation.jsonl"), KEY)
    known = proposals.proposals_of(proposals.read_log(os.path.join(folder, "proposals.jsonl"),
                                                      KEY))
    return history, lines, known, allocation.read_lists(lists, None)


def copy_into(keydir, name):
    """The folder `name`'s key files copied to `keydir`, the key's folder in a checkout; the
    paths of its lists, in the fixture folder."""
    folder = os.path.join(TOP, name)
    os.makedirs(keydir)
    for n in sorted(os.listdir(folder)):
        if n in LOGS or (n.endswith(".md") and n[:-3].isdigit()):
            shutil.copy(os.path.join(folder, n), os.path.join(keydir, n))
    return lists_of(folder)


if __name__ == "__main__":
    for case in sys.argv[1:] or sorted(CASES):
        make(case, os.path.join(TOP, case))
        print(case)
