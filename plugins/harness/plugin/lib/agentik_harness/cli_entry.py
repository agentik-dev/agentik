"""Module runner (`python3 -m agentik_harness.cli_entry`)."""

import sys
from .cli import main

if __name__ == "__main__":
    sys.exit(main())
