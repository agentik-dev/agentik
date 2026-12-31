"""Session sleep prevention and terminal recovery after a Codex exit."""
import os
import subprocess
import sys
from contextlib import contextmanager

from agentik_term import term

_MOUSE_OFF = "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l"
_EXIT_ALT_SCREEN = "\x1b[?1049l"
_POP_KEYBOARD = "\x1b[<1u"
_INPUT_OFF = "\x1b[>4;0m\x1b[?1004l\x1b[?2004l"  # modifyOtherKeys, focus, bracketed paste


@contextmanager
def awake(enabled=True):
    proc = None
    if enabled and sys.platform == "darwin":
        # -w also releases the assertion if this process is killed.
        proc = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        yield
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def left_raw(before, after):
    """Codex restores keyboard reporting before it restores cooked input.

    A signal alone does not prove it skipped cleanup. Avoid popping a parent
    keyboard mode when Codex already restored the terminal or never started.
    """
    if before is None or after is None:
        return False
    import termios
    flags = termios.ICANON | termios.ISIG
    return bool(before[3] & flags) and not (after[3] & flags)


def restore_screen(*, raw=False, alternate=True):
    if os.isatty(1):
        try:
            # Codex pushes a separate keyboard mode on each screen. Unwind
            # the alternate screen first, then the main screen's own mode.
            seq = _MOUSE_OFF
            if alternate:
                seq += (_POP_KEYBOARD if raw else "") + _EXIT_ALT_SCREEN
            if raw:
                seq += _POP_KEYBOARD + _INPUT_OFF
            os.write(1, (seq + term.SHOW_CURSOR + term.RESET).encode("ascii"))
        except OSError:
            pass
