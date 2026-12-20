"""What a worker takes from a provider of the table (design/64 step 2).

`make(provider, kind)` is the one reader of a `Provider`'s entry on the job runner's side: it
gives the small value `run.run_shard(provider=)` takes for a job type, None for a provider of
kind `anthropic` (today's path, its key and its money), and raises `ProviderError`, its text
the provider's own words, for a misdeclared one. A limit the entry does not declare is None,
and is not applied. The value's text never holds the credential or a header's value.
"""
import ipaddress
import socket
import urllib.parse

import agents_providers as _table

from . import types as _types

# The key a worker sends an endpoint that names no credential: the CLI starts only with one. It
# is no secret, so the scan for a leaked one never looks for it.
PLACEHOLDER = "agentik-no-credential"


class ProviderError(ValueError):
    """A provider no worker can be started on; the text says why."""


class Endpoint:
    """One endpoint as one job type's worker uses it. `port` is the loopback port of its url, or
    None where the url names another host."""

    __slots__ = ("name", "kind", "url", "model", "effort", "max_turns", "max_total_tokens",
                 "context_tokens", "max_output_tokens", "stream_idle_sec", "credential",
                 "headers", "secrets", "port")
    HELD = ("credential", "headers", "secrets")

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values[name])

    @property
    def key(self):
        """What the worker sends as its key."""
        return self.credential or PLACEHOLDER

    def __repr__(self):
        shown = ["%s=%r" % (n, getattr(self, n)) for n in self.__slots__ if n not in self.HELD]
        return "Endpoint(%s, credential=%s, headers=%s)" % (
            ", ".join(shown), "set" if self.credential else "none",
            ",".join(sorted(self.headers)) or "none")


def _this_machine(host):
    """True when a url's host means this machine by its own text: read as a url's client reads
    it (its percent escapes and its other Unicode forms undone), then by the system's own number
    parser, which takes the short, octal, hex and one-number forms. No name is resolved."""
    host = urllib.parse.unquote(host)
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass                            # no name a server has: read as it stands
    host = host.lower().rstrip(".")
    if host.rpartition(".")[2] == "localhost":
        return True
    try:
        address = ipaddress.IPv4Address(socket.inet_aton(host))
    except (OSError, ValueError):
        try:
            address = ipaddress.IPv6Address(host.partition("%")[0])
        except ValueError:
            return False
        if int(address) >> 32 in (0, 0xffff) and int(address) > 1:     # an IPv4 address inside
            address = ipaddress.IPv4Address(int(address) & 0xffffffff)
    return address.is_loopback or address.is_unspecified


def loopback_port(url):
    """The port of a url whose host is written `localhost`, `127.0.0.1` or `[::1]`, else None. The
    sandbox's one-port rule holds those three alone, so any other way to write this machine is
    refused and never read as another host. A name that resolves here by a hosts file or a name
    server, and this machine's own outside address, are another host."""
    u = _table.split(url)
    host = u.hostname or ""
    if u.netloc.startswith("["):
        host = "[%s]" % host
    if host not in ("localhost", "127.0.0.1", "[::1]"):
        if _this_machine(host.strip("[]")):
            raise ProviderError("url: a worker reaches an endpoint on this machine at localhost, "
                                "127.0.0.1 or [::1], not at %s" % host)
        return None
    return _table.port_of(u) or (443 if u.scheme == "https" else 80)


def make(provider, kind):
    """The `Endpoint` of `provider` (an `agents_providers.Provider`, or None) for a job type."""
    if provider is None:
        return None
    if provider.faults:
        raise ProviderError(provider.words())
    if provider.kind == "anthropic":
        return None
    if kind not in _types.TYPES:
        raise ProviderError("type: not one of %s" % ", ".join(sorted(_types.TYPES)))
    entry, rank = provider.entry, _table.EFFORT_RANK
    effort, top = _types.effort(kind), entry.get("max_effort")
    if top is not None and rank[top] < rank[effort]:
        effort = top
    return Endpoint(
        name=provider.name, kind=kind, url=provider.url,
        model=(entry.get("models") or {}).get(kind) or provider.model, effort=effort,
        credential=provider.credential, headers=dict(provider.headers),
        secrets=tuple(provider.secrets()), port=loopback_port(provider.url),
        **{k: entry.get(k) for k in ("max_turns", "max_total_tokens", "context_tokens",
                                     "max_output_tokens", "stream_idle_sec")})
