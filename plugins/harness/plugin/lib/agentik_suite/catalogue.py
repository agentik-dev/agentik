"""Re-export canonical `agentik_term.catalogue`."""
import sys
from agentik_term import catalogue as _catalogue

sys.modules[__name__] = _catalogue
