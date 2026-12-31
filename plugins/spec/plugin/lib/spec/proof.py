"""The command line of the proof's verbs: `trace`, `milestone` and `log`.

Each reads the store the bounded lookup finds from the working folder (docs/spec-store.md),
or the one at the top of the git working tree the folder `--repo DIR` names, not looked up,
and refuses a checkout with no store, naming `agentik spec propose`. The flags are the source's, read by argparse; a usage error is one stderr line and
exit 2, as the store's other verbs give it. Standard library, Python 3.9.
"""

import argparse

import reqlint

from . import environment

from . import eventlog, milestone, store, trace


class _Usage(Exception):
    """The error of argparse, raised instead of its exit."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _parser(verb):
    parser = _Parser(prog="agentik spec " + verb, add_help=False, allow_abbrev=False)
    parser.add_argument("--repo", default=None, metavar="DIR")
    if verb == "trace":
        traced = parser.add_mutually_exclusive_group()
        traced.add_argument("--milestone", type=trace.milestone_number, default=None,
                            metavar="M")
        traced.add_argument("--lint", nargs="?", const="", default=None, metavar="PATH")
        parser.add_argument("--results", nargs="+", action="extend", default=None,
                            metavar="FILE")
    elif verb == "milestone":
        parser.add_argument("action", choices=("open", "accept"), metavar="open | accept")
        parser.add_argument("number", type=milestone.number, metavar="M")
        opening = parser.add_mutually_exclusive_group()
        opening.add_argument("--title", default=None, metavar="T")
        opening.add_argument("--skeleton", action="store_true")
        parser.add_argument("--source", default=None, metavar="S")
        proof = parser.add_mutually_exclusive_group()
        proof.add_argument("--results", nargs="+", action="extend", default=None,
                           metavar="FILE")
        proof.add_argument("--no-results", action="store_true")
        parser.add_argument("--manual", default=None, metavar="WHO")
    else:
        parser.add_argument("target", nargs="?", default=None, metavar="N | N.K")
        parser.add_argument("--area", default=None, metavar="A")
        parser.add_argument("--milestone", type=milestone.number, default=None, metavar="M")
    return parser


VERBS = {"trace": trace.cmd_trace, "milestone": milestone.cmd_milestone,
         "log": eventlog.cmd_log}


def main(verb, argv, out, err, env=None):
    """Run `verb` with `argv`; the exit code."""
    with environment.using(env):
        return _dispatch(verb, argv, out, err)


def _dispatch(verb, argv, out, err):
    try:
        try:
            args = _parser(verb).parse_args(list(argv))
        except _Usage as exc:
            raise store.Refusal("%s: %s; agentik spec %s --help" % (verb, exc, verb))
        spec = store.place(args.repo)
        spec.needed(verb)
        return VERBS[verb](args, spec.view, _Writer(out), _Writer(err))
    except store.Refusal as exc:
        message = exc.message
        if not message.startswith(verb + ":") and not message.startswith(verb + " "):
            message = "%s: %s" % (verb, message)
        reqlint.write(err, message + "\n")
        return exc.exit


class _Writer:
    """`write` and `writelines` through reqlint's `write`, as the store's verbs write."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, text):
        reqlint.write(self.stream, text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)
