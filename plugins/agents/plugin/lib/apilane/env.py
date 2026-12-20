"""The shard's environment: an allow-list, and nothing else passes (design/21 item 28).

Billing follows the credential: under --bare the CLI reads only ANTHROPIC_API_KEY, and
since nothing of the caller's environment is copied, no OAuth token, auth token, caller's
base URL or Node variable can arrive. ANTHROPIC_BASE_URL appears only when the caller hands
one in, which only the probe does (its loopback stub), or for a worker whose model is a declared
endpoint (`provider.Endpoint`): then the key is the endpoint's own credential or a placeholder,
the limits are the declared ones alone, and a loopback endpoint gets no proxy variable, since the
CLI would send a plain loopback request through the proxy.

The CLI makes a temp folder of its own under CLAUDE_CODE_TMPDIR, else under /tmp, which the
wall denies: it stops there with EEXIST before any request. So CLAUDE_CODE_TMPDIR is the run
folder itself: the shard makes `tmp` in it, but the probe makes none, and this builder serves
both.
"""
import os

LANG = "en_US.UTF-8"
NO_TRAFFIC = "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"
TERM = "dumb"


def _endpoint(provider):
    """The variables a declared endpoint adds, or puts in place of the lane's own."""
    out = {"ANTHROPIC_BASE_URL": provider.url, "ANTHROPIC_DEFAULT_HAIKU_MODEL": provider.model}
    for name, value in (("CLAUDE_CODE_MAX_CONTEXT_TOKENS", provider.context_tokens),
                        ("CLAUDE_CODE_MAX_OUTPUT_TOKENS", provider.max_output_tokens),
                        ("CLAUDE_STREAM_IDLE_TIMEOUT_MS", None if provider.stream_idle_sec is None
                         else provider.stream_idle_sec * 1000)):
        if value is not None:
            out[name] = str(value)
    if provider.headers:
        out["ANTHROPIC_CUSTOM_HEADERS"] = "\n".join(
            "%s: %s" % item for item in provider.headers.items())
    return out


def build(*, key=None, run_dir, home, path, proxy=None, ca_file=None, base_url=None,
          provider=None):
    if provider is not None:
        if key is not None or base_url is not None:
            raise ValueError("a worker with a provider takes its key and its url from it")
        key, proxy = provider.key, proxy if provider.port is None else None
    if not isinstance(key, str) or not key:
        raise ValueError("key: empty")
    env = {
        "PATH": path,
        "HOME": home,
        "LANG": LANG,
        "TERM": TERM,
        "TMPDIR": os.path.join(run_dir, "tmp"),
        "CLAUDE_CODE_TMPDIR": run_dir,
        "CLAUDE_CONFIG_DIR": os.path.join(run_dir, "config"),
        "ANTHROPIC_API_KEY": key,
        # al24, carried: the CLI's own usage events stay on this machine
        NO_TRAFFIC: "1",
    }
    if proxy:
        env["HTTPS_PROXY"] = proxy
        env["https_proxy"] = proxy
    if ca_file:
        env["NODE_EXTRA_CA_CERTS"] = ca_file
    if base_url:
        env["ANTHROPIC_BASE_URL"] = base_url
    if provider is not None:
        env.update(_endpoint(provider))
    return env
