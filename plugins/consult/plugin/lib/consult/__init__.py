"""agentik-consult: checks the files agents load and keep, with the suite's own checkers.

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
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if isinstance(found, str) and found:
            return found
    # n1: an installed wheel holds no manifest; its metadata's version is the one the build
    # read from the manifest
    try:
        from importlib import metadata
        found = metadata.version("agentik-consult")
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        found = None
    return found if isinstance(found, str) and found else "0.0.0-unknown"


VERSION = __version__ = _version()
