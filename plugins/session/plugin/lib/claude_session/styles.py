"""Explicit collaboration guidance, project-local approval and stable launch snapshots."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import stat
import sys
import unicodedata
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple

from . import resolver

NAMES = ("design", "execution")
LIMIT = 8192
_SHIPPED = Path(__file__).parent
_FOLDERS = (".agentik", "styles")
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_GUIDANCE = ("Collaboration guidance only. Preserve the assignment, charter, handoff, "
             "permissions and required approvals. A style grants no authority. "
             "Keep notes in conversation unless another surface is authorized.\n\n")


class StyleError(ValueError):
    """A refusal safe to display without disclosing the focus text."""


class Style(NamedTuple):
    name: str
    version: str
    sources: tuple[str, ...]
    text: str


def _project(name, cwd):
    if name not in NAMES:
        raise StyleError("Choose a session style from " + ", ".join(NAMES))
    try:
        here = Path(cwd).resolve(strict=True)
        if not here.is_dir():
            raise StyleError("The project must be a directory")
        # A linked checkout has its own focus and approval. Never follow its gitfile.
        for directory in (here, *here.parents):
            try:
                (directory / ".git").lstat()
            except FileNotFoundError:
                continue
            return directory
        return here
    except (RuntimeError, OSError) as exc:
        raise StyleError("Cannot locate the session project") from exc


def _digest(*items):
    return hashlib.sha256(b"\0".join(items)).hexdigest()


def _location(project, env):
    try:
        st = project.stat()
    except OSError as exc:
        raise StyleError("The project is unavailable") from exc
    key = _digest(os.fsencode(project), str(st.st_dev).encode(), str(st.st_ino).encode())
    state = resolver.state_dir(env)
    if not state.is_absolute():
        raise StyleError("Session styles require an absolute state directory")
    return state, ("styles", key)


@contextmanager
def _folder(root, parts, *, private=False, create=False):
    """Walk below an established root by descriptor, including during creation."""
    with ExitStack() as stack:
        if private and create:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        stack.callback(os.close, parent)
        for part in parts:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
            parent = os.open(part, _DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
            if private:
                _private(os.fstat(parent))
        yield parent


def _private(st):
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise StyleError("Session style state must be private to the current user")


def _read(location, file, *, private=False, limit=LIMIT):
    try:
        with _folder(*location, private=private) as folder:
            fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    raise StyleError(f"{file} must be a regular file with a single link")
                if private:
                    _private(st)
                data = stream.read(limit + 1)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StyleError(f"Cannot read {file}. Check permissions and remove symbolic links") from exc
    if len(data) > limit:
        raise StyleError(f"{file} exceeds {limit} bytes")
    return data


def _write(location, file, data, *, private=False):
    """A project file is create-only. Replace private records atomically."""
    try:
        with _folder(*location, private=private, create=True) as folder:
            temp = "." + secrets.token_hex(16) if private else file
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(temp, flags, 0o600, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                if private:
                    os.replace(temp, file, src_dir_fd=folder, dst_dir_fd=folder)
            except BaseException:
                if private:
                    os.unlink(temp, dir_fd=folder)
                raise
    except FileExistsError as exc:
        raise StyleError(f"{file} already exists. Review it with session style init") from exc
    except OSError as exc:
        raise StyleError(f"Cannot write {file}. Check permissions and symbolic links") from exc


def _text(raw):
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise StyleError("Style files must be UTF-8") from exc
    if not text.strip() or any(c not in "\n\t" and unicodedata.category(c).startswith("C")
                               for c in text.replace("\r\n", "\n")):
        raise StyleError("Use nonempty Markdown without control characters for session styles")
    return text


def _default(name):
    data = _read((_SHIPPED, ("styles",)), name + ".md")
    if data is None:
        raise StyleError("Missing shipped style. Check the session installation")
    return _GUIDANCE + _text(data)


def _compose(default, focus):
    return default if focus is None else default + "\n## Project focus\n\n" + _text(focus)


def _approval(name, focus):
    return _digest(name.encode(), focus).encode()


def eligible(env, profile=None):
    """Only a fresh driver can answer setup questions, even on a terminal."""
    from . import codex_chain, hooks, state
    if not state.main_sitting(env) or codex_chain.marks(env):
        return False
    mode = (env.get("AGENTIK_SESSION_MODE") or "").strip().lower()
    profile = profile or hooks.launch_profile(env)
    return (mode in ("", "interactive") and env.get("AGENTIK_ROLE") in (None, "", "driver")
            and profile not in ("builder", "worker", "service")
            and not any(env.get(k) for k in (
                "AGENTIK_CHAIN", "AGENTIK_CHAIN_GEN", "AGENTIK_HANDOFF", "AGENTIK_LAUNCH_ID",
                "AGENTIK_SUPERVISOR_PID", "AGENTIK_SESSION_ID", "AGENTIK_INTERACTIVE_WRAPPER",
                "AGENTIK_AUGGIE_LAUNCH", "ANTIGRAVITY_CONVERSATION_ID", "AUGGIE_SESSION_ID",
                "AUGMENT_SESSION_ID")))


def _interactive(env):
    return sys.stdin.isatty() and sys.stdout.isatty() and eligible(env)


def _ask(question):
    print(question, end="", flush=True)
    line = sys.stdin.readline(LIMIT + 1)
    if not line or len(line) > LIMIT or not line.endswith("\n"):
        raise StyleError("Style setup canceled. Enter a short answer at a terminal")
    if any(unicodedata.category(c).startswith("C") for c in line[:-1]):
        raise StyleError("Use plain text for the draft")
    return line.strip()


def _draft(name):
    attention = _ask("What should this partner pay particular attention to here? ")
    noise = _ask("What would make it interrupt too often? ")
    if not attention and not noise:
        return None
    lines = [f"# {name.title()} in this project", ""]
    if attention:
        lines.append("Pay attention to " + attention)
    if noise:
        lines.append("Avoid interrupting for " + noise)
    data = ("\n".join(lines) + "\n").encode()
    if len(data) > LIMIT:
        raise StyleError(f"Keep the draft within {LIMIT} bytes")
    return data


def _setup(project, location, name, default, existing):
    file = name + ".md"
    target = project.joinpath(*_FOLDERS, file)
    while True:
        focus = _draft(name) if existing is None else existing
        if focus is None:
            return None
        print(f"Destination {str(target)!r}\nEffective guidance\n\n{_compose(default, focus)}")
        question = ("Create and trust this focus? [y]es, [e]dit, [N]o "
                    if existing is None else "Trust this existing focus here? [y/N] ")
        choice = _ask(question).lower()
        if existing is None and choice in ("e", "edit"):
            continue
        if choice not in ("y", "yes"):
            return None
        if existing is None:
            _write((project, _FOLDERS), file, focus)
        if _read((project, _FOLDERS), file) != focus:
            raise StyleError("Focus changed during preview. Review it again")
        _write(location, name + ".approved", _approval(name, focus), private=True)
        return focus


def init(name, cwd, env):
    """Preview a new draft or explicitly approve the existing file without replacing it."""
    project = _project(name, cwd)
    if not _interactive(env):
        raise StyleError("Run session style init from a fresh interactive driver terminal")
    focus = _read((project, _FOLDERS), name + ".md")
    _setup(project, _location(project, env), name, _default(name), focus)


def _offer(project, location, name, default):
    dismissed = name + ".defaults"
    if _read(location, dismissed, private=True) == b"yes":
        return None
    print(f"{name.title()} is ready. Would you like to tailor it to this project?")
    choice = _ask("[U]se defaults, [d]raft a focus file, [k]eep using defaults here ").lower()
    if choice in ("d", "draft"):
        return _setup(project, location, name, default, None)
    if choice in ("k", "keep"):
        _write(location, dismissed, b"yes", private=True)
    return None


def _style(name, location, content):
    source, _, text = content.partition(b"\n")
    if source not in (b"project", b"shipped"):
        raise StyleError("Invalid session style snapshot")
    sources = ("shipped", "project") if source == b"project" else ("shipped",)
    version = _digest(location[1][-1].encode(), name.encode(), content)
    return Style(name, version, sources, _text(text))


def resolve(name, cwd, env, *, offer=False, pin=False):
    """Resolve at launch only, with no state or project writes by default."""
    project = _project(name, cwd)
    location = _location(project, env)
    default = _default(name)
    focus = _read((project, _FOLDERS), name + ".md")
    if focus is not None:
        _text(focus)
        approval = _read(location, name + ".approved", private=True)
        if approval != _approval(name, focus):
            raise StyleError(f"Untrusted project focus. Review with agentik session style init {name}")
    elif offer and _interactive(env):
        focus = _offer(project, location, name, default)
    content = (b"shipped\n" if focus is None else b"project\n") + _compose(default, focus).encode()
    result = _style(name, location, content)
    if pin:
        _write(location, result.version + ".md", content, private=True)
    return result


def pinned(name, version, cwd, env):
    """Read the launch bytes alone, including after a project or default changes."""
    if not isinstance(version, str) or not re.fullmatch("[0-9a-f]{64}", version):
        raise StyleError("Invalid session style version")
    location = _location(_project(name, cwd), env)
    data = _read(location, version + ".md", private=True, limit=3 * LIMIT)
    if data is None or _digest(location[1][-1].encode(), name.encode(), data) != version:
        raise StyleError("Pinned session style missing or changed. Start a fresh session")
    return _style(name, location, data)
