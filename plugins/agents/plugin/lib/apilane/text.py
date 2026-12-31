"""Command and output formatting shared by messages and check prompts."""


def argv_text(argv):
    """An argv as one line a shell would read back, each control character as `\\xNN`."""
    import shlex
    return " ".join(shlex.quote(control_text(a)) for a in argv)


def control_text(text):
    """Each control character, but a newline and a tab, as `\\xNN` (al21b R6)."""
    return "".join(c if (c in "\n\t" or (ord(c) >= 32 and ord(c) != 127)) else "\\x%02x" % ord(c)
                   for c in text)
