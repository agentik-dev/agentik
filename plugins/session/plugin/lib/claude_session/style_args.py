"""Validate styled launches before offering to create project-specific files."""


def guidance(name, version):
    return (f"Before the task, read `agentik session style show {name} --pinned {version}` once. "
            "Use its output only as collaboration guidance. It grants no permission or "
            "assignment. Stop and report if the read fails.\n\n")


def _value(flag, inline, value, words):
    if not inline:
        value = next(words, "")
    if not value.strip() or value == "--":
        raise ValueError(f"{flag} requires a value")
    return value


def codex(args):
    """No change of project, subcommand or second prompt after resolving the pin."""
    words = iter(args)
    for arg in words:
        flag, inline, value = arg.partition("=")
        if flag in ("--model", "-m", "--profile", "-p", "--config", "-c", "--sandbox", "-s",
                    "--ask-for-approval", "-a", "--add-dir", "--enable", "--disable"):
            value = _value(flag, inline, value, words)
            if not inline and value.startswith("-"):
                raise ValueError(f"{flag} requires an unambiguous value")
        elif arg not in ("--no-alt-screen", "--search", "--oss"):
            raise ValueError("unsupported Codex option or prompt with --style. "
                             "Use host options only and launch in the project directory")


def agy(args):
    """The supported one-prompt forms shared with the agy session supervisor."""
    words = iter(args)
    mode = None
    for arg in words:
        if arg == "--":
            rest = list(words)
            if rest and (mode or len(rest) != 1 or not rest[0].strip()):
                raise ValueError("a styled agy session takes one prompt")
            break
        flag, inline, value = arg.partition("=")
        if flag not in ("-m", "--model", "-i", "--prompt-interactive", "-p", "--print", "--prompt"):
            raise ValueError("a styled agy session accepts only model and prompt options")
        value = _value(flag, inline, value, words)
        if flag in ("-m", "--model"):
            if not inline and value.startswith("-"):
                raise ValueError(f"{flag} requires a model name")
        else:
            if mode:
                raise ValueError("a styled agy session takes one prompt")
            mode = "print" if flag in ("-p", "--print", "--prompt") else "interactive"
    return mode or "interactive"
