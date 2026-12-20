"""What a worker takes from a provider of the table (design/64 step 2).

`make(provider, kind)` is the one reader of a `Provider`'s entry on the job runner's side: it
gives the small value `run.run_shard(provider=)` takes for a job type, None for a provider of
kind `anthropic` (today's path, its key and its money), and raises `ProviderError`, its text
the provider's own words, for a misdeclared one. A limit the entry does not declare is None,
and is not applied. The value's text never holds the credential or a header's value.
"""
import ipaddress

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


def loopback_port(url):
    """The port of a url whose host is written as loopback, else None. A name that resolves to
    loopback by a hosts file, and this machine's own address, are another host. The sandbox's
    one-port rule names 127.0.0.1 and ::1 alone, so any other loopback address is refused."""
    u = _table.split(url)
    host = u.hostname or ""
    if host != "localhost":
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            return None
        if not address.is_loopback:
            return None
        if str(address) not in ("127.0.0.1", "::1"):
            raise ProviderError("url: a worker reaches an endpoint on this machine at localhost, "
                                "127.0.0.1 or [::1], not at %s" % host)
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
