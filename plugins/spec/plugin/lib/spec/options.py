"""One pass over option boundaries, shared by help, routing and verb validation."""

from typing import NamedTuple, Optional

import reqlint


# The options a verb takes any number of times, each value kept in order in a list.
REPEATED = {"propose": {"--statement": "statements", "--retires": "retires"},
            "accept": {"--except": "excepted"}, "statements": {"--results": "results"}}
OPTIONS = {
    "propose": ({"--title": "title", "--area": "area", "--adr": "adr",
                 "--renumber": "renumber", "--repo": "repo"}, {}, False),
    "accept": ({"--source": "source", "--repo": "repo"}, {"--preview": "preview"}, True),
    "reject": ({"--reason": "reason", "--repo": "repo"}, {}, True),
    "render": ({"--repo": "repo"}, {"--check": "check"}, False),
    "statements": ({"--repo": "repo"}, {"--json": "json", "--all": "all", "--proof": "proof"},
                   False),
    "adopt": ({"--repo": "repo"}, {"--preview": "preview"}, "file"),
}


RAISE = ("--kind", "--against", "--from", "--reason", "--proposed")
VALUES = {
    "raise": RAISE,
    "allocation": ("--to", "--choice", "--defer", "--proposal", "--statements", "--rows"),
    "status": ("--statements", "--repo", "--send"),
    "install-cli": ("--prefix",),
    "trace": ("--repo", "--milestone", "--results"),
    "log": ("--repo", "--area", "--milestone"),
    "milestone": ("--repo", "--title", "--source", "--manual", "--results"),
}


class Argument(NamedTuple):
    word: str
    name: Optional[str] = None  # None for a positional word, including after --
    value: Optional[str] = None
    following: Optional[str] = None

    def require(self, verb, refusal, prefix="") -> str:
        if self.value is not None:
            return self.value
        why = "%s%s needs a value" % (prefix, self.name)
        if self.following is not None:
            why += (" and the next word is `%s`; write %s=VALUE for a value "
                    "that starts with `--`" % (reqlint.shown(self.following), self.name))
        raise refusal("%s; agentik spec %s --help" % (why, verb))


class Arguments(NamedTuple):
    items: list[Argument]
    help: bool
    check: bool
    json: bool


def parse(verb, argv) -> Arguments:
    if isinstance(argv, Arguments):
        return argv
    valued = VALUES.get(verb, ())
    if verb in OPTIONS:
        valued = OPTIONS[verb][0].keys() | REPEATED.get(verb, {}).keys()
    items = []
    help_requested = check = as_json = positional = False
    words = iter(argv)
    for word in words:
        if positional or not word.startswith("-"):
            items.append(Argument(word))
        elif word == "--":
            positional = True
        elif word.partition("=")[0] in valued:
            name, equals, value = word.partition("=")
            if not equals:
                value = next(words, None)
                if value is not None and value.startswith("--"):
                    # A second long option is a missing value. Keep the explicit
                    # JSON error format, but never dispatch to help or another mode.
                    items.append(Argument(word, name, following=value))
                    as_json |= value == "--json"
                    continue
            items.append(Argument(word, name, value))
        else:
            items.append(Argument(word, word))
            help_requested |= word in ("-h", "--help")
            check |= word == "--check"
            as_json |= word == "--json"
    return Arguments(items, help_requested, check, as_json)
