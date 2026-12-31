"""Bound YAML nesting before composition for both resolver and measure."""
from pathlib import Path

import yaml

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


# The deepest nesting a configuration file may hold. The C loader's composer
# recurses without Python's recursion check, and some tens of thousands of
# flow levels end the process on SIGSEGV (wish-list n12); a file past this
# bound is refused before it is composed. Python's own walk of a value fails
# at about 1,000 levels, so no file that reads today is refused.
MAX_DEPTH = 2000


def nests_past(text, bound=MAX_DEPTH):
    """True when the YAML text holds a collection nested more than `bound`
    levels deep. The parser's events come from libyaml's own stack, never
    the composer's recursion; a text shorter than the bound cannot nest past
    it, and a syntax error is left for the load to report."""
    if len(text) <= bound:
        return False
    depth = 0
    try:
        for ev in yaml.parse(text, Loader=LOADER):
            if isinstance(ev, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                depth += 1
                if depth > bound:
                    return True
            elif isinstance(ev, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                depth -= 1
    except yaml.YAMLError:
        return False
    return False


def too_deep(path):
    return RecursionError("%s: nests more than %d levels deep" % (path, MAX_DEPTH))


def read_yaml(path: str, text=None):
    if text is None:
        text = Path(path).read_text(encoding="utf-8")
    if nests_past(text):
        raise too_deep(path)
    return yaml.load(text, Loader=LOADER)
