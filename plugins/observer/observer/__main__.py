"""`python3 -m observer`: the command line, run from a checkout."""
import sys

# A run from a checkout leaves no compiled copies beside the source: the guard's
# grep reads the package folder.
sys.dont_write_bytecode = True

from observer.cli import main  # noqa: E402

sys.exit(main())
