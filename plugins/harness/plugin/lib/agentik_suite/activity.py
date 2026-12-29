"""Temporary activity display shared by the two standalone plugin distributions."""

import os
import threading
import time
from contextlib import contextmanager

from agentik_term import term


# The head and its two trailing dots travel around a steady centre.
RING = (0, 1, 2, 5, 8, 7, 6, 3)
TICK = 0.125


def frame(mode, tick, title, detail, seconds, width):
    """Keep a spare column to avoid autowrap, even with a narrow terminal."""
    g = term.glyphs_for(mode)
    glyphs = (g.light_on, g.light_off, g.progress, g.note)
    colors = (term.TokenAccent, term.TokenInfo, term.TokenMuted, term.TokenRule)
    dots = [term.paint_token(glyph, color, mode) for glyph, color in zip(glyphs, colors)]
    grid = [dots[3]] * 9
    grid[4] = dots[2]
    for offset in range(3):
        grid[RING[(tick - offset) % 8]] = dots[offset]
    lines = []
    for index, (text, token) in enumerate((
            (title, term.TokenTitle), (detail, term.TokenInfo),
            ("%d:%02d" % divmod(seconds, 60), term.TokenMuted))):
        text = term.clean(text)
        if term.columns(text) > width - 8:
            text = term.fit(text, width - 8, g.ellipsis)
        row = " ".join(grid[index * 3:index * 3 + 3])
        lines.append(row + "  " + term.paint_token(text, token, mode))
    return lines


def dimensions(stream):
    width = stream.width()
    try:
        size = os.get_terminal_size(stream.raw.fileno())
    except (AttributeError, OSError, ValueError):
        return width, 4
    return min(width, size.columns or width), size.lines or 4


@contextmanager
def activity(t, title, initial, as_json):
    """Only the painter touches the region. Keep probes and signal handling on the caller."""
    if as_json or t.quiet or not (t.out.mode.redraw and t.err.mode.redraw):
        yield lambda *args, **values: None
        return
    heading = t.text(title)
    detail = t.text(initial)
    region = term.LiveRegion(stream=t.err, cursor=False)
    done = threading.Event()
    start = time.monotonic()

    def phase(message, **values):
        nonlocal detail
        detail = t.text(message, **values)

    def paint():
        # Skip short reads entirely. No extra delay on completion.
        while not done.wait(TICK) and not t.err.gone:
            width, height = dimensions(t.err)
            if width < 18 or height < 4:
                region.clear()
                continue
            region.draw(frame(t.err.mode, region.frame, heading, detail,
                              int(time.monotonic() - start), width))

    worker = threading.Thread(target=paint, name="agentik-activity", daemon=True)
    try:
        worker.start()
    except RuntimeError:  # no spare thread, still run the command
        yield phase
        return
    try:
        yield phase
    finally:
        done.set()
        worker.join()
        region.clear()
