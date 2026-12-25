"""Which provider each shard of a job runs on, and what chose it (design/64 3.3 and 4.8).

The first that names one, of: the job's `provider`; `agents.types[<the shard's type>]` of the
repository's `.claude/agentik/config.yaml`; its `agents.provider`; else `anthropic`, the key-billed
path. The repository is the job's `repo`, or for a reading job the checkout that holds the caller's
folder; a folder of `dirs` is never asked, and the file is read only where the job names none.

A repository's file may be a stranger's: it picks among the names the user's own file declares and
does nothing else here. No path, url or variable name of it is opened or read, and each text of it
that is shown has its control characters escaped. `AGENTROUTE_BACKENDS`, the harness's variable,
declares nothing for a job, and the router's `local_default` is not read.

A choice that no worker can be started on is a `ChoiceError`, a code with its fields, handed to the
caller's `refuse`; none holds a secret's or a variable's value.
"""
import collections
import os
import sys

ANTHROPIC = "anthropic"
JOB, DEFAULT = "job", "default"     # `by`, beside `<the repository file>:<line>`
KINDS = {"anthropic": "anthropic, key-billed", "endpoint": "endpoint"}      # each in words
SECRET_MIN = 8      # a shorter string would end nearly every turn as a leak (R13)
SHOWN_MAX = 80

# `kind` is `anthropic`, `endpoint`, or None where the choice was refused; `endpoint` is the value
# `provider.make` gives for the shard's type, None for every other kind; `places`, how many turns
# the endpoint's server takes at a time; `idle`, the keys of an `anthropic` entry that move nothing.
Choice = collections.namedtuple("Choice", "name by kind endpoint places idle", defaults=(1, ()))


class ChoiceError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code, self.fields = code, fields

    def __str__(self):
        return self.code


def plain(text):
    """`text` with each character that does not print written as Python escapes it."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(text))


def _table(roots, env=None):
    """The user's provider table, the harness's variable left out."""
    import agents_providers as providers
    env = os.environ if env is None else env
    return providers.load({k: v for k, v in env.items() if k != providers.HARNESS}, roots=roots)


def endpoints(roots):
    """True where the user's file declares a provider of kind `endpoint`, misdeclared or not."""
    return any(p.kind == "endpoint" for p in _table(roots).providers.values())


def checkout(folder=None):
    """The top of the checkout that holds `folder` (the caller's own where None), or None."""
    try:
        here = os.path.realpath(os.getcwd() if folder is None else folder)
    except OSError:
        return None
    while not os.path.lexists(os.path.join(here, ".git")):
        up = os.path.dirname(here)
        if up == here:
            return None
        here = up
    return here


def _reader():
    """`agentik_core.repo_config`, from the committed bundle beside this package, which joins the
    import path right after the folder that holds the package. Imported here alone, so a verb that
    reads no repository file pays for none of it."""
    lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    vendor = os.path.join(lib, "_vendor")
    path = [os.path.abspath(p or os.curdir) for p in sys.path]
    if os.path.isdir(vendor) and vendor not in path:
        sys.path.insert(path.index(lib) + 1 if lib in path else len(path), vendor)
    from agentik_core import repo_config
    return repo_config


def _section(top):
    """(the `agents` section, the file's path, each key's line) of a checkout, the section empty
    where there is none. Raises `provider.file` where the file cannot be read."""
    try:
        os.lstat(os.path.join(top, ".claude"))
    except (FileNotFoundError, NotADirectoryError):
        return {}, None, {}
    except OSError:
        pass                        # the reader says why
    reader = _reader()
    try:
        config, lines = reader.read_lines(top)
    except reader.RepoConfigError as e:
        raise ChoiceError("provider.file", path=plain(e.path), line=e.line,
                          why=plain(e.reason)) from None
    return config.sections.get("agents") or {}, config.path, lines


def _asked(job, refuse):
    """(name, by) a shard, as the job or the repository's file asks it."""
    from . import types
    own = getattr(job, "provider", None)
    if own is not None:
        return [(own, JOB)] * len(job.shards)
    repo = getattr(job, "repo", None)
    top = repo if repo else checkout()
    section, path, lines = _section(top) if top else ({}, None, {})
    by = lambda *key: "%s:%s" % (plain(path), lines.get(("agents",) + key))
    named = section.get("types") or {}
    for kind in named:
        if kind not in types.TYPES:
            refuse(ChoiceError("provider.type", path=plain(path), type=kind[:SHOWN_MAX],
                               line=lines.get(("agents", "types", kind))))
    out = []
    for shard in job.shards:
        if shard.type in named:
            out.append((named[shard.type], by("types", shard.type)))
        elif "provider" in section:
            out.append((section["provider"], by("provider")))
        else:
            out.append((ANTHROPIC, DEFAULT))
    return out


def _endpoint(provider, shard, refuse):
    """The shard's `Endpoint`, or None with every reason it cannot have one refused, in order."""
    from . import provider as worker, wall
    name, refused = provider.name, []

    def no(code, **fields):
        refused.append(code)
        refuse(ChoiceError(code, provider=name, **fields))
    if provider.faults:
        no("provider.misdeclared", why=plain("; ".join(provider.faults)))
        return None
    try:
        made = worker.make(provider, shard.type)
    except worker.ProviderError as e:       # a host no worker's sandbox can be given
        no("provider.misdeclared", why=plain(e))
        return None
    if made.port is not None and wall.backend() == "bwrap":
        no("provider.linux")
    if provider.entry.get("compat_proxy") is True:
        no("provider.compat")
    if any(len(s) < SECRET_MIN for s in provider.secrets()):
        no("provider.short", least=SECRET_MIN)
    if getattr(shard, "fable", False) is True:
        no("provider.fable", label=shard.label)
    return None if refused else made


def _kind(name, table):
    """The kind of a provider a worker could be started on, or None: its refusal says why."""
    provider = table.providers.get(name)
    if provider is None:
        return "anthropic" if name == ANTHROPIC and table.fault is None else None
    return None if provider.faults or provider.kind not in KINDS else provider.kind


def _moved(job, asked, table):
    """The refusal of a job whose shard would run on another provider than the one it was shown
    on (`job.providers`, or the record a resume read), or on one of that name whose kind is
    another now (`job.kinds`), for the first such shard, else None."""
    names = getattr(job, "providers", None) or ()
    kinds = getattr(job, "kinds", None) or (None,) * len(names)
    for shard, was, kind, (name, by) in zip(job.shards, names, kinds, asked):
        shown, now = plain(name[:SHOWN_MAX]), kind and by != DEFAULT and _kind(name, table)
        if shown != was:
            return ChoiceError("provider.moved", label=shard.label, was=was, now=shown, by=by)
        if now and now != kind:
            return ChoiceError("provider.moved", label=shard.label, by=by, **{
                k: "%s (kind %s)" % (was, KINDS[v]) for k, v in (("was", kind), ("now", now))})
    return None


def choices(job, *, roots, refuse):
    """A `Choice` a shard, in the job's order. `refuse` is called with each `ChoiceError`: it
    raises it, or keeps it, and then the shard's choice has the kind None. A job that was shown
    on other providers is refused whole, with that one refusal (`provider.moved`)."""
    try:
        asked = _asked(job, refuse)
    except ChoiceError as e:
        refuse(e)
        return [Choice(None, None, None, None)] * len(job.shards)
    table = None if all(by == DEFAULT for _name, by in asked) else _table(roots)
    moved = _moved(job, asked, table)
    if moved is not None:
        refuse(moved)
        return [Choice(None, None, None, None)] * len(job.shards)
    out = []
    for shard, (name, by) in zip(job.shards, asked):
        if by == DEFAULT:
            out.append(Choice(ANTHROPIC, DEFAULT, "anthropic", None))
            continue
        provider, kind, made, more = table.providers.get(name), None, None, {}
        if table.fault is not None:
            refuse(ChoiceError("config.fault", path=table.fault.path, line=table.fault.line,
                               why=table.fault.why))
        elif provider is None and name == ANTHROPIC:
            kind = "anthropic"          # today's path needs no entry
        elif provider is None:
            refuse(ChoiceError("provider.undeclared", name=ascii(name[:SHOWN_MAX]), by=by,
                               config=roots.config))
        elif provider.kind == "anthropic" and not provider.faults:
            kind = "anthropic"
            more = {"idle": tuple(sorted(k for k in provider.entry if k != "kind"))}
        elif name == ANTHROPIC and not provider.faults:
            # a record that says `anthropic` means the key-billed path, so a move from one to the
            # other would not be seen (R30)
            refuse(ChoiceError("provider.misdeclared", provider=name,
                               why="this name is the key-billed path's; give the endpoint "
                                   "another name"))
        else:
            made = _endpoint(provider, shard, refuse)
            kind = None if made is None else "endpoint"
            more = {"places": provider.entry.get("max_concurrency") or 1} if made else {}
        out.append(Choice(plain(name[:SHOWN_MAX]), by, kind, made, **more))
    return out


def on_endpoint(job, roots):
    """True where every shard of the job runs on an endpoint; False too where a choice fails, which
    the job's own plan then says, but for `provider.moved`, which is raised."""
    def refuse(e):
        raise e
    try:
        return all(c.kind == "endpoint" for c in choices(job, roots=roots, refuse=refuse))
    except ChoiceError as e:
        if e.code == "provider.moved":
            raise
        return False
