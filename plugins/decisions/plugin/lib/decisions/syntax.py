"""Ledger grammar shared by parsers, stores and writers."""

import re
import sys
from typing import Optional

FOLDER = "decisions"
# s4c R6: the most digits a number of the ledger holds, so that the number after it still
# converts to text; a number's length is compared before it is converted. A Python older
# than 3.11 has no limit, and takes the one 3.11 sets by default
MAX_DIGITS = (getattr(sys, "get_int_max_str_digits", lambda: 0)() or 4300) - 1


PLACEHOLDER = ("Replace this line with one line a statement, `- %d.1 sentence` holding one "
               "RFC 2119 keyword, or `- retires A.B`.")
# s4f6 R1: propose's placeholder; c3 R1: a draft that still holds either one is refused
PROSE_PLACEHOLDER = ("Replace this line with the decision in prose, one paragraph that "
                     "holds no statement.")
DRAFT_HINT = re.compile(re.escape(PLACEHOLDER).replace("%d", "[1-9][0-9]*"))


def final_parenthetical(text: str) -> Optional[str]:
    """The inside of the parenthetical `text` ends in, or None."""
    text = text.rstrip()
    if not text.endswith(")"):
        return None
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            depth -= 1
            if depth == 0:
                return text[i + 1:-1]
    return None
