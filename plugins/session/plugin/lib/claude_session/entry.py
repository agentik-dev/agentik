"""Keep the read-only JSON inspection independent of the hook and CLI imports."""

import json
import os
import sys


def main():
    if sys.argv[1:] != ["resume", "--inspect", "--json"]:
        from .cli import main as cli
        return cli()
    from . import gate, install, resume
    install.restore_parent_env()
    try:
        doc = resume.inspect(os.environ, os.getcwd())
    except (gate.GateError, OSError, ValueError, RuntimeError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, indent=2))
        return 1
    print(json.dumps({"ok": True, **doc}, indent=2))
    return 0
