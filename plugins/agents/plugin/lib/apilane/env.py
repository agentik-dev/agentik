"""The shard's environment: an allow-list, and nothing else passes (design/21 item 28).

Billing follows the credential: under --bare the CLI reads only ANTHROPIC_API_KEY, and
since nothing of the caller's environment is copied, no OAuth token, auth token, caller's
base URL or Node variable can arrive. ANTHROPIC_BASE_URL appears only when the caller hands
one in, which only the probe does (its loopback stub).

The CLI makes a temp folder of its own under CLAUDE_CODE_TMPDIR, else under /tmp, which the
wall denies: it stops there with EEXIST before any request. So CLAUDE_CODE_TMPDIR is the run
folder itself: the shard makes `tmp` in it, but the probe makes none, and this builder serves
both.
"""
import os

LANG = "en_US.UTF-8"
NO_TRAFFIC = "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"
TERM = "dumb"


def build(*, key, run_dir, home, path, proxy=None, ca_file=None, base_url=None):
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
    return env
