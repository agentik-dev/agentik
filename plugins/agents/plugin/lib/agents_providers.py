"""agents_providers: the one reader of the provider table (design/64 step 1).

The user file is `config.yaml` in the account's own home, found by the job runner's
`apilane/paths.py` `account` and by nothing else (R15): no `XDG_*` variable and no `HOME` moves
it. Where that function refuses (`home.none`, `home.differs`) there is no table: the fault is a
`HomeFault`, which the router and `describe config` treat as a fault of the file. A caller may
hand the places in as `roots`, as the job runner's own functions take them. Of the file this
module reads two keys, `providers` and `local_default`, with the job runner's own parser
(`apilane/config.py` `parse`), and holds the checks of an entry; keys outside those two are not
this reader's. The router imports it, and `describe config` reads it; no other parser and no
other copy of the checks exists.

A fault of the file's form (a tab, a key given twice, a list where a mapping belongs) is a
`FileFault` naming the file and the line: the router refuses to serve on it. A fault of one
entry's values marks that entry misdeclared: it is never served, and every other is.

`AGENTROUTE_BACKENDS` is the test harness's override: where it is set, no file is read and no
place is resolved, the variable holds the `providers` mapping as JSON, the entry named `default`
is the local default, and the four limit variables are the defaults under it.

Stdlib only; it imports no module of the job runner but its parser and its paths.
"""
import json
import os
import re
import stat
import urllib.parse

from apilane import config as _parser
from apilane import paths as _paths

EFFORT_RANK = {"low": 0, "medium": 1, "high": 2, "xhigh": 3, "max": 4}
KINDS = ("endpoint", "anthropic")
ENDPOINT_KEYS = ("kind", "url", "model", "credential_env", "headers_env", "max_concurrency",
                 "context_tokens", "max_output_tokens", "default_effort", "max_effort",
                 "fold_system", "models_url", "max_turns", "max_total_tokens", "stream_idle_sec",
                 "compat_proxy", "models")
ANTHROPIC_KEYS = ("kind", "models")
COUNT_KEYS = ("max_concurrency", "context_tokens", "max_output_tokens", "max_turns",
              "max_total_tokens")
LIMIT_KEYS = ("context_tokens", "max_output_tokens", "default_effort", "max_effort",
              "max_concurrency")
COUNT_ALLOWED = "an integer of 1 or more"
EFFORT_ALLOWED = "one of " + ", ".join(EFFORT_RANK)
VAR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
HEADER_NAME_RE = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+\Z")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailer", "transfer-encoding", "upgrade", "host", "content-length",
              "accept-encoding"}
# The inputs the router no longer reads (R7): said once by `route --check`, never read.
RETIRED_ENV = ("AGENTROUTE_BACKENDS_FILE", "AGENTROUTE_LOCAL_URL", "AGENTROUTE_LOCAL_MODEL",
               "AGENTROUTE_LOCAL_AUTH")
HARNESS = "AGENTROUTE_BACKENDS"


class FileFault(Exception):
    """A fault of the user file's form: (path, line, why)."""
    code = "file.form"

    def __init__(self, path, line, why):
        Exception.__init__(self, "%s:%s: %s" % (path, line, why))
        self.path, self.line, self.why = path, line, why

    def place(self):
        """Where the fault is: the file and the line."""
        return "%s:%s" % (self.path, self.line)


class HomeFault(FileFault):
    """No user file can be found (R15): `home.none` or `home.differs`, with the two homes."""

    def __init__(self, code, home, account):
        if code == "home.differs":
            why = ("HOME is %s and the account's home is %s; the user file is read in the "
                   "account's own home alone, so no provider is read" % (home, account))
        else:
            why = ("HOME is %s and the password database gives this account no absolute home; "
                   "the user file is read in the account's own home alone, so no provider is "
                   "read" % (home or "not set"))
        Exception.__init__(self, "%s: %s" % (code, why))
        self.code, self.home, self.account = code, home, account
        self.path, self.line, self.why = None, None, why

    def place(self):
        return self.code


# Where the user file is, in words, for a sentence that must resolve no place.
USER_FILE_WORDS = "the user file, ~/.config/agentik/agents/config.yaml in the account's own home"


def config_home(env):
    """The base's config folder, where the retired files of R7 are still looked for."""
    xdg = env.get("XDG_CONFIG_HOME") or ""
    if os.path.isabs(xdg):
        return xdg
    return os.path.join(os.path.expanduser("~"), ".config")


def user_file(env=None, roots=None):
    """The user file's path: `roots.config` where the caller hands the places in, else the job
    runner's `apilane.paths.account(env).config`. Raises HomeFault where that refuses."""
    if roots is not None:
        return roots.config
    env = os.environ if env is None else env
    try:
        return _paths.account(env).config
    except _paths.HomeError as h:
        raise HomeFault(h.code, h.fields.get("home") or env.get("HOME") or "",
                        h.fields.get("account") or "")


def retired(env=None):
    """The retired inputs present here, each by its name or path, in a fixed order."""
    env = os.environ if env is None else env
    out = [name for name in RETIRED_ENV if env.get(name)]
    home = config_home(env)
    for path in (os.path.join(home, "agentik", "agents", "route", "backends.json"),
                 os.path.join(home, "agentroute", "backends.json")):
        if os.path.exists(path):
            out.append(path)
    return out


# -------------------------------------------------------------------------- a value's form
def int_in(v, low, high=None):
    """An integer from `low` to `high` (no bound where None), else None: the one check of every
    integer key. A float or a boolean is no integer, whatever its value."""
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v if v >= low and (high is None or v <= high) else None


def count_of(v):
    """An integer of 1 or more, else None."""
    return int_in(v, 1)


def split(url):
    """urlsplit's parts, or None where it refuses the string (an open bracket, a host that NFKC
    changes)."""
    try:
        return urllib.parse.urlsplit(url)
    except ValueError:
        return None


def unprintable(url):
    """Whitespace or a control character anywhere in a url (urlsplit drops some unseen)."""
    return any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)


def port_text(u):
    """What follows the first colon of a split url's host part (outside any brackets): the port
    as written, "" where the colon ends it, or None where the host part has no colon. A bracketed
    host is followed by nothing or by a colon: anything else after its first "]" is returned with
    that bracket, a text that is never digits, so port_of refuses it."""
    raw = u.netloc.rpartition("@")[2]
    if raw.startswith("["):
        rest = raw.partition("]")[2]
        if not rest:
            return None
        return rest[1:] if rest.startswith(":") else "]" + rest
    if ":" not in raw:
        return None
    return raw.partition(":")[2]


def port_of(u):
    """The one reader of a url's port, the router's included: an int, None where the url names
    none (the scheme's own then), or False where the port is empty, no number (a second colon
    included) or outside 1 to 65535. urlsplit's own .port is never asked."""
    digits = port_text(u)
    if digits is None:
        return None
    if not (digits.isascii() and digits.isdigit()):
        return False
    return int_in(int(digits), 1, 65535) or False


def url_extra(url):
    """A query or a fragment on a server's url: refused, never dropped without a word."""
    u = split(url)
    return u is None or bool(u.query or u.fragment or url.endswith(("?", "#")))


def http_url(v):
    """An http or https url with a host, a port from 1 to 65535 where it names one, no user
    information, no fragment, and no whitespace or control character."""
    if not isinstance(v, str) or unprintable(v):
        return False
    u = split(v)
    if u is None or port_of(u) is False:
        return False
    return (u.scheme in ("http", "https") and bool(u.hostname) and not u.fragment
            and not v.endswith("#") and "@" not in u.netloc)


def credential_form(v):
    """A value the router can send and name exactly: a string that is not empty, on one line,
    encodable as latin-1, with no whitespace at either end."""
    if not isinstance(v, str) or not v or v != v.strip() or any(c in v for c in "\r\n\0"):
        return False
    try:
        v.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def shown_url(url):
    """A url as printed: any user information left out."""
    u = split(url)
    if u is None:                                   # urlsplit refuses it: cut the user information by hand
        scheme, sep, rest = url.partition("://")
        head, slash, tail = rest.partition("/")
        return scheme + sep + head.rpartition("@")[2] + slash + tail if sep else url
    return u._replace(netloc=u.netloc.rpartition("@")[2]).geturl() if "@" in u.netloc else url


# -------------------------------------------------------------------------- an entry's checks
def _variable(key, name, env, out):
    """A variable an entry names: its name's form, set, and its value's form, never the value."""
    if not isinstance(name, str) or not VAR_RE.match(name):
        out.append("%s must be the name of an environment variable" % key)
    elif not env.get(name):
        out.append("%s names %s, which is not set" % (key, name))
    elif not credential_form(env[name]):
        out.append("the value of %s (%s) must be on one line, encode as latin-1 and have no "
                   "whitespace at either end" % (name, key))


def entry_faults(entry, env):
    """What is wrong with an entry: each fault names the key and what it allows, never a value
    the entry's variables hold."""
    out = []
    kind = entry.get("kind")
    if kind not in KINDS:
        out.append("kind must be endpoint or anthropic")
    known = ANTHROPIC_KEYS if kind == "anthropic" else ENDPOINT_KEYS
    if "auth" in entry:
        out.append("auth is not read: name the variable that holds the key in credential_env")
    if "headers" in entry:
        out.append("headers is not read: name each header's variable in headers_env")
    unknown = [k for k in entry if k not in known and k not in ("auth", "headers")]
    if unknown:
        out.append(", ".join(repr(str(k)[:40]) for k in unknown)
                   + (" is" if len(unknown) == 1 else " are") + " not a key of %s provider; "
                   "the keys are %s" % ("an anthropic" if kind == "anthropic" else "an endpoint",
                                        ", ".join(known)))
    if "models" in entry:
        m = entry["models"]
        if not (isinstance(m, dict) and all(isinstance(v, str) and v for v in m.values())):
            out.append("models must be a mapping of job type to model id")
    if kind == "anthropic":
        return out
    url = entry.get("url")
    if url is None:
        out.append("url is required: an http or https url, which may carry a path")
    elif not isinstance(url, str) or url.partition(":")[0].lower() not in ("http", "https"):
        out.append("url must be an http or https url, which may carry a path")
    elif re.match(r"[^/?#]*//[^/?#]*@", url):     # a login, whatever else is wrong (R37)
        out.append("url must carry no user information (the key belongs in credential_env)")
    elif unprintable(url):
        out.append("url must hold no whitespace and no control character")
    elif split(url) is None:
        out.append("url must be an http or https url with a host and a numeric port")
    elif port_of(split(url)) is False:
        p = port_text(split(url))
        out.append("url's port must be from 1 to 65535" if p.isascii() and p.isdigit() else
                   "url must be an http or https url with a host and a numeric port")
    else:
        u = split(url)
        if url_extra(url):
            out.append("url must carry no query and no fragment (its path is kept)")
        if not u.path.isascii():
            out.append("url's path must be ASCII (percent-encode any other character)")
        if not http_url(url.split("?")[0].split("#")[0]):
            out.append("url must be an http or https url with a host and a numeric port")
    if not (isinstance(entry.get("model"), str) and entry.get("model")):
        out.append("model is required: the model id the server serves")
    for k in COUNT_KEYS:
        if k in entry and count_of(entry[k]) is None:
            out.append("%s must be %s" % (k, COUNT_ALLOWED))
    has_c, has_m = "context_tokens" in entry, "max_output_tokens" in entry
    if has_c != has_m:
        out.append("context_tokens and max_output_tokens are named together: %s is named alone"
                   % ("context_tokens" if has_c else "max_output_tokens"))
    elif has_c:
        c, m = count_of(entry["context_tokens"]), count_of(entry["max_output_tokens"])
        if c is not None and m is not None and not m < c:
            out.append("max_output_tokens must be below context_tokens")
    for k in ("default_effort", "max_effort"):
        if k in entry and not (isinstance(entry[k], str) and entry[k] in EFFORT_RANK):
            out.append("%s must be %s" % (k, EFFORT_ALLOWED))
    for k in ("fold_system", "compat_proxy"):
        if k in entry and not isinstance(entry[k], bool):
            out.append("%s must be true or false" % k)
    if "stream_idle_sec" in entry:
        if int_in(entry["stream_idle_sec"], 300, 1800) is None:
            out.append("stream_idle_sec must be an integer from 300 to 1800")
    if "models_url" in entry and not http_url(entry["models_url"]):
        out.append("models_url must be an http or https url with a host, no user information "
                   "and no fragment")
    if "credential_env" in entry:
        _variable("credential_env", entry["credential_env"], env, out)
    if "headers_env" in entry:
        h = entry["headers_env"]
        if not isinstance(h, dict):
            out.append("headers_env must be a mapping of header name to variable name")
        else:
            for name, var in h.items():
                if name.lower() in HOP_BY_HOP or not HEADER_NAME_RE.match(name):
                    out.append("headers_env: %r is not allowed (host, content-length, hop-by-hop "
                               "names and names that are not an HTTP token are refused)" % name[:40])
                else:
                    _variable("headers_env.%s" % name, var, env, out)
    return out


# -------------------------------------------------------------------------- the table
class Provider:
    """One entry: its name, its keys as written, its faults, and what it sends."""

    def __init__(self, name, entry, env, faults=None):
        self.name, self.entry = name, entry
        self.kind = entry.get("kind")
        self.faults = entry_faults(entry, env) if faults is None else faults
        self.url = str(entry.get("url") or "").rstrip("/")
        self.model = entry.get("model")
        self.fold_system = entry.get("fold_system") is True
        cred = entry.get("credential_env")
        self.credential = env.get(cred) if isinstance(cred, str) and not self.faults else None
        hdrs = entry.get("headers_env")
        self.headers = ({n: env[v] for n, v in hdrs.items() if isinstance(v, str) and env.get(v)}
                        if isinstance(hdrs, dict) and not self.faults else {})

    def words(self):
        return "provider %r is misdeclared: %s" % (self.name, "; ".join(self.faults))

    def secrets(self):
        """The values of its credential and headers, each as written and as JSON writes it, and
        the credential after a scheme word (`Bearer x`: `x` too); longest first."""
        out = set()
        for v in [self.credential] + list(self.headers.values()):
            if not isinstance(v, str) or not v:
                continue
            m = re.match(r"^[A-Za-z][A-Za-z0-9_.-]*\s+(\S.*)$", v)
            for x in (v, m.group(1) if m else ""):
                if x:
                    out.update({x, json.dumps(x)[1:-1], json.dumps(x, ensure_ascii=False)[1:-1]})
        return sorted(out, key=len, reverse=True)


class Table:
    """providers (name -> Provider), local_default (a name or None), where it was read from
    (`path`, or `AGENTROUTE_BACKENDS`), each key's line, and a file fault where there is one."""

    def __init__(self, providers, local_default, source, path, lines, fault=None, harness=False):
        self.providers, self.local_default = providers, local_default
        self.source, self.path, self.lines = source, path, lines
        self.fault, self.harness = fault, harness

    def default(self):
        """The endpoint provider local_default names, or None."""
        p = self.providers.get(self.local_default) if isinstance(self.local_default, str) else None
        return p if p is not None and p.kind == "endpoint" else None


def read_file(path):
    """(providers mapping, local_default, lines) of the user file; nothing where there is none.
    Raises FileFault on a file that cannot be read or a fault of its form."""
    # the job runner's steps (apilane/config.py lane()): stat, a regular file alone, opened
    # without blocking, and the open file a regular file still; a FIFO is never waited on
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return {}, None, {}
    except OSError:
        raise FileFault(path, 0, "a file that cannot be read")
    if not stat.S_ISREG(st.st_mode):
        raise FileFault(path, 0, "not a regular file")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0))
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise FileFault(path, 0, "not a regular file")
            text = fh.read().decode("utf-8")
    except FileNotFoundError:
        return {}, None, {}
    except (OSError, UnicodeDecodeError):
        raise FileFault(path, 0, "a file that cannot be read")
    try:
        tree, lines = _parser.parse(text)
    except _parser.Fault as f:
        raise FileFault(path, f.line, f.why)
    providers = tree.get("providers")
    if providers is None:
        providers = {}
    elif not isinstance(providers, dict):
        raise FileFault(path, lines.get("providers", 0),
                        "providers is not a mapping of provider names to entries")
    for name, entry in providers.items():
        if not isinstance(entry, dict):
            raise FileFault(path, lines.get("providers." + name, 0),
                            "providers.%s is not a mapping (kind: endpoint or anthropic)" % name)
    ld = tree.get("local_default")
    if ld is not None and not isinstance(ld, str):
        raise FileFault(path, lines.get("local_default", 0),
                        "local_default is the name of a provider")
    return providers, ld, lines


def load(env=None, roots=None):
    """The table, never raising: a file fault or a home fault is kept in `fault` with no
    provider. `roots` hands the places in, as the job runner's functions take them."""
    env = os.environ if env is None else env
    raw = env.get(HARNESS) or ""
    if raw:
        try:
            found = json.loads(raw)
            if not isinstance(found, dict):
                raise ValueError("not an object")
        except (ValueError, RecursionError):
            return Table({}, None, HARNESS, None, {},
                         FileFault(HARNESS, 0, "not a JSON object of provider names to entries"),
                         harness=True)
        provs = {}
        for name, entry in found.items():
            if isinstance(entry, dict):
                provs[name] = Provider(name, entry, env)
            else:
                provs[name] = Provider(name, {}, env, ["the entry must be an object"])
        return Table(provs, "default" if "default" in provs else None, HARNESS, None, {},
                     harness=True)
    try:
        path = user_file(env, roots)
    except HomeFault as f:
        return Table({}, None, f.code, None, {}, f)
    try:
        found, ld, lines = read_file(path)
    except FileFault as f:
        return Table({}, None, path, path, {}, f)
    return Table({n: Provider(n, e, env) for n, e in found.items()}, ld, path, path, lines)


def limits_words(entry):
    """Each limit an entry declares, `none declared` where it declares none (R6)."""
    return "; ".join("%s=%s" % (k, entry[k] if k in entry else "none declared")
                     for k in LIMIT_KEYS)


def two_lines(table):
    """The two lines that declare a provider and name it as the local default."""
    return ("under providers: `example: {kind: endpoint, url: http://127.0.0.1:PORT, "
            "model: MODEL-ID}`, and at the top: `local_default: example`, in %s"
            % (table.path or USER_FILE_WORDS))
