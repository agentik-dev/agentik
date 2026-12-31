#!/usr/bin/python3
"""The fixture of the worked example in docs/spec-merge.md: a git checkout on the branch `main`
that is its own records holder, with the key `seeds` taken in at revision 1 (three sentences in
two groups) and two open proposals written by `raise`: P1, a `question` against R1.2 with a
proposed sentence, and P2, an `uncovered` that names no id. No allocation line is written.

    /usr/bin/python3 tests/merge_fixture.py /path/to/an/empty/folder

The tool run is this repo's launcher, `plugin/bin/agentik-spec`. Run as a script, its children
run with the user's git configuration switched off (`GIT_CONFIG_GLOBAL=/dev/null`,
`GIT_CONFIG_NOSYSTEM=1`), so no template or setting of the user's reaches the checkout; the
launcher still keeps its bytecode cache under HOME. Exit 0 with the folder made, 2 when the
folder exists and is not empty, 1 when a step of the tool fails.
"""

import os
import subprocess
import sys
try:
    from tests._timing import scaled
except ImportError:  # run as a script: tests/ is the path's first entry
    from _timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
KEY = "seeds"

REVISION_1 = """---
format: requirements/1
key: seeds
title: The seed library
revision: 1
status: ready
---

## Problem

A community garden lends packets of seed to its members. Volunteers count the packets on a paper sheet, so nobody can tell which seeds are left.

## Requirements

### R1: Packets are lent
Priority: must

- R1.1: When a member takes a packet, the app shall lower that seed's count by one.
- R1.2: When a seed's count reaches zero, the app shall mark the seed as out.

### R2: Volunteers know the stock
Priority: should

- R2.1: When a volunteer opens the stock page, the app shall list each seed with its count.
"""

# each proposal: (kind, the ids it names, its reason, its proposed sentence)
PROPOSALS = (
    ("question", ["R1.2"],
     "R1.2 does not say whether a seed marked as out stays in the list members see.",
     "When a seed's count reaches zero, the app shall mark the seed as out and keep it in the "
     "list members see."),
    ("uncovered", [],
     "The app already sends the volunteers the seeds that are out at the end of each week, and "
     "no requirement names it.",
     "When a week ends, the app shall send the volunteers the list of seeds that are out."),
)


def run(argv, cwd, env):
    p = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(60))
    if p.returncode != 0:
        raise RuntimeError("%s: exit %d: %s%s" % (" ".join(argv[:3]), p.returncode,
                                                  p.stdout.decode("utf-8", "replace"),
                                                  p.stderr.decode("utf-8", "replace")))
    return p


def make(target, env=None):
    """Make the fixture's checkout at `target`, a folder absent or empty; `env` is the
    environment of every child process, this process's by default."""
    env = dict(os.environ if env is None else env)
    target = os.path.abspath(target)
    os.makedirs(target, exist_ok=True)
    if os.listdir(target):
        raise FileExistsError("%s is not empty" % target)
    run(["git", "init", "-q", target], target, env)
    run(["git", "-C", target, "symbolic-ref", "HEAD", "refs/heads/main"], target, env)
    live = os.path.join(target, "requirements", KEY + ".md")
    os.makedirs(os.path.dirname(live))
    with open(live, "wb") as fh:
        fh.write(REVISION_1.encode("utf-8"))
    run([LAUNCHER, "intake", "requirements/%s.md" % KEY], target, env)
    for kind, against, reason, proposed in PROPOSALS:
        argv = [LAUNCHER, "raise", KEY, "--kind", kind]
        for one in against:
            argv += ["--against", one]
        run(argv + ["--from", "conversion", "--reason", reason, "--proposed", proposed],
            target, env)
    return target


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: merge_fixture.py <folder>\n")
        return 2
    try:
        target = make(argv[0], env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null",
                                        GIT_CONFIG_NOSYSTEM="1"))
    except FileExistsError as e:
        sys.stderr.write("merge_fixture: %s\n" % e)
        return 2
    except (OSError, RuntimeError) as e:
        sys.stderr.write("merge_fixture: %s\n" % e)
        return 1
    sys.stdout.write("merge_fixture: made %s\n" % target)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
