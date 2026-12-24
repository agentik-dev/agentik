"""What a worker takes from a provider of the table (design/64 step 2).

`make(provider, kind)` is the one reader of a `Provider`'s entry on the job runner's side: it
gives the small value `run.run_shard(provider=)` takes for a job type, None for a provider of
kind `anthropic` (today's path, its key and its money), and raises `ProviderError`, its text
the provider's own words, for a misdeclared one. A limit the entry does not declare is None,
and is not applied. The value's text never holds the credential or a header's value.
"""
import ipaddress
import re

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


# labels joined by single dots, one last dot allowed, the last label no number (`0x` is one too)
_NAME = re.compile(r"([A-Za-z0-9_-]+\.)*(?!([0-9]+|0[xX][0-9A-Fa-f]*)\.?\Z)[A-Za-z0-9_-]+\.?")


def _address(host):
    """The address a plainly written host is, or None for a name. ValueError for every other way
    to write one: a url's client may read it as another host than the one shown here."""
    if _NAME.fullmatch(host):
        return None
    six, text = host.startswith("["), host[:-1] if host.endswith((".", "]")) else host
    address = ipaddress.IPv6Address(text[1:]) if six else ipaddress.IPv4Address(text)
    if "%" in text or not six and str(address) != text:     # a zone; a leading zero
        raise ValueError("not written plainly")
    return address


def _this_machine(host, address):
    """True when a plainly written host is this machine: a name under `localhost`, or a loopback
    or unspecified address, an IPv4 one inside an IPv6 one too. No name is resolved."""
    if address is None:
        return host.lower().rstrip(".").rpartition(".")[2] == "localhost"
    if address.version == 6 and int(address) >> 32 in (0, 0xffff) and int(address) > 1:
        address = ipaddress.IPv4Address(int(address) & 0xffffffff)
    return address.is_loopback or address.is_unspecified


def _plain(host):
    """`_address` of a url's host as written, refused with the words that say how to write one."""
    try:
        return _address(host)
    except ValueError:
        raise ProviderError(
            "url: the host must be written plainly: a name of ASCII letters, digits, - and _ "
            "(one in another script in its xn-- form), an IPv4 address of four decimal parts "
            "with no leading zero, or an IPv6 address in brackets with no zone, not %s"
            % ascii(host)) from None


def _host(netloc):
    """The host as written, brackets kept: urlsplit's own .hostname changes letters."""
    return netloc.partition("]")[0] + "]" if netloc.startswith("[") and "]" in netloc \
        else netloc.partition(":")[0]


def loopback_port(url):
    """The port of a url whose host is `localhost`, `127.0.0.1` or `[::1]`, else None. The
    sandbox's one-port rule holds those three alone, so any other host that is this machine is
    refused, and so is a host that is not written plainly: neither is read as another host. A
    name that resolves here by a hosts file or a name server, and this machine's own outside
    address, are another host."""
    u = _table.split(url)
    host = _host(u.netloc)
    address = _plain(host)
    if host.lower() not in ("localhost", "127.0.0.1", "[::1]"):
        if _this_machine(host, address):
            raise ProviderError("url: a worker reaches an endpoint on this machine at localhost, "
                                "127.0.0.1 or [::1], not at %s" % host)
        return None
    return _table.port_of(u) or (443 if u.scheme == "https" else 80)


def make(provider, kind):
    """The `Endpoint` of `provider` (an `agents_providers.Provider`, or None) for a job type."""
    if provider is None:
        return None
    if provider.faults:
        # which hosts urlsplit itself refuses differs by the Python: each is told how to write one
        netloc = re.split(r"[/?#]", provider.url.partition("://")[2], maxsplit=1)[0]
        if provider.kind != "anthropic" and "@" not in netloc and netloc and \
                _table.split(provider.url) is None:
            _plain(_host(netloc))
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
