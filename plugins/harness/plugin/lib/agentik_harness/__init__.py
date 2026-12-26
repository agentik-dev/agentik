"""agentik_harness: declarative multi-host driver for Antigravity, Claude Code, and Auggie."""

import os
import sys

VERSION = "0.5.57"

__all__ = ["VERSION"]


def _vendor():
    """Put the committed `_vendor` bundle beside this package on `sys.path` when present."""
    try:
        lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        vendor = os.path.join(lib, "_vendor")
        if not os.path.isdir(vendor) or any(
            os.path.abspath(p or os.curdir) == vendor for p in sys.path
        ):
            return
        at = next(
            (i + 1 for i, p in enumerate(sys.path) if os.path.abspath(p or os.curdir) == lib),
            len(sys.path),
        )
        sys.path.insert(at, vendor)
    except Exception:
        pass


_vendor()
