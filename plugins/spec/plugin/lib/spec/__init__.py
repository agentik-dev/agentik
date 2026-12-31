"""agentik-spec: takes product requirements in and follows each one to the tests that prove it.

The version has one place, the plugin's manifest; `pyproject.toml` reads it from here."""

import json
import os

__all__ = ["VERSION", "__version__"]


def _version():
    """`version` of the manifest: the plugin's own, else the copy beside the code in a tree
    install-cli froze, else an installed wheel's metadata; never raises, as
    agentik_install.version() reads it."""
    lib = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for path in (os.path.join(os.path.dirname(lib), ".claude-plugin", "plugin.json"),
                 os.path.join(lib, "plugin.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                found = json.load(fh)["version"]
        except (OSError, ValueError, RecursionError, KeyError, TypeError):
            continue
        if isinstance(found, str) and found:
            return found
    # an installed wheel holds no manifest; its metadata's version is the one the build read
    # from the manifest
    try:
        from importlib import metadata
        found = metadata.version("agentik-spec")
    except (ImportError, OSError, ValueError):
        # PackageNotFoundError inherits ImportError. Broken metadata may also
        # fail to open or decode.
        found = None
    return found if isinstance(found, str) and found else "0.0.0-unknown"


VERSION = __version__ = _version()
