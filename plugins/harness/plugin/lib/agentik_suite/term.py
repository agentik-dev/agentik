"""Re-export canonical `agentik_term.term`."""
import sys
from agentik_term import term as _term

sys.modules[__name__] = _term
