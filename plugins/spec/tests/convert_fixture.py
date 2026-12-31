#!/usr/bin/python3
"""The fixture of the worked example in docs/spec-convert.md: a git checkout on the branch
`main` that is its own records holder, with the key `orders` taken in at revision 1 (four ids
in groups of the three priorities) and spec record 1 in force, whose statement 1.1 already
does what R1.1 asks. No allocation line is written: the conversion writes them.

The repo's name in a statement's `<repo>/<N.K>` is the checkout folder's base name, so the
page's outputs are those of a folder named `kettle-app`:

    /usr/bin/python3 tests/convert_fixture.py /path/to/an/empty/folder/kettle-app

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
KEY = "orders"
NAME = "kettle-app"

REVISION_1 = """---
format: requirements/1
key: orders
title: The tea orders
revision: 1
status: ready
---

## Problem

A tea kiosk takes orders at its counter. A customer who has paid waits without knowing when the order is ready.

## Requirements

### R1: Paid orders get a receipt
Priority: must

- R1.1: When a customer pays, the kiosk shall print a receipt that names the order's number.

### R2: The screen shows ready orders
Priority: should

- R2.1: When an order is ready, the kiosk shall show the order's number on the screen.

### R3: Regular customers are rewarded
Priority: could

- R3.1: When a customer pays, the kiosk shall add a stamp to the customer's loyalty card.
- R3.2: When an order is late, the kiosk shall offer the customer a discount.
"""

STATEMENT_1 = "`kettle-app` MUST print a receipt that names the order's number when an order is paid."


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
    run([LAUNCHER, "propose", "--title", "Paid orders get a receipt", "--area", "Orders",
         "--statement", STATEMENT_1], target, env)
    run([LAUNCHER, "accept", "1", "--source", "the product side"], target, env)
    return target


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: convert_fixture.py <folder>\n")
        return 2
    try:
        target = make(argv[0], env=dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null",
                                        GIT_CONFIG_NOSYSTEM="1"))
    except FileExistsError as e:
        sys.stderr.write("convert_fixture: %s\n" % e)
        return 2
    except (OSError, RuntimeError) as e:
        sys.stderr.write("convert_fixture: %s\n" % e)
        return 1
    sys.stdout.write("convert_fixture: made %s\n" % target)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
