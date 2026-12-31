"""term: the one writer. Every byte a person reads leaves through here, by message id or surface helper.

Each stream is judged alone, by isatty: on a terminal a status is a glyph, colour may be on across
four tiers (ColorTrue, Color256, Color16, ColorNone), and a table, reading or refusal card is laid
out to the width (`COLUMNS`, else the terminal's own, else 80): a long cell wraps inside its column
and a path or a command that does not fit goes whole under its row, so neither is cut; off one a
status uses the same marks with no redraw. Plain output has no colour unless forced.
NO_COLOR set to a value, TERM=dumb or --no-color turns colour off; the glyphs stay. CI or
--accessible / *_ACCESSIBLE stops live redraws while keeping static layout. Columns are
left-aligned, two spaces apart; a name is bold, a path or a hint dim; nothing is told by colour
alone (`visible(screen) == no_color`).

A stream that is closed, or whose reader has gone, takes nothing more and raises nothing, at a
write or at the interpreter's exit; a character a stream cannot encode is replaced; a value has
its control characters (C0, DEL, C1) removed, so no file or variable puts an escape byte out; a
tab or a line break in it is one space, and the line and direction controls (U+2028, U+2029,
U+202A to U+202E, U+2066 to U+2069) and the zero-width characters (U+200B to U+200F, U+FEFF) are
removed. `put` is the one write with no line break, and the one that need not wait (row
sc12-picker R1): the picker draws through it.
"""
import json
import os
import re
import select
import signal
import sys
import threading
import time
import unicodedata

from . import catalogue

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_UNKNOWN = 3

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
RED = "\x1b[31m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
MAGENTA = "\x1b[35m"
CYAN = "\x1b[36m"

SURFACE_SCREEN = "screen"
SURFACE_PLAIN = "plain"
SURFACE_JSON = "json"

ColorNone = "none"
Color16 = "16"
Color256 = "256"
ColorTrue = "truecolor"


class ColorTier:
    ColorNone = ColorNone
    Color16 = Color16
    Color256 = Color256
    ColorTrue = ColorTrue
    ALL = (ColorNone, Color16, Color256, ColorTrue)


TokenAccent = "accent"
TokenOK = "ok"
TokenWarn = "warn"
TokenBroken = "broken"
TokenUnknown = "unknown"
TokenInfo = "info"
TokenMuted = "muted"
TokenRule = "rule"
TokenTitle = "title"

TOKENS = (
    TokenAccent,
    TokenOK,
    TokenWarn,
    TokenBroken,
    TokenUnknown,
    TokenInfo,
    TokenMuted,
    TokenRule,
    TokenTitle,
)


def rgb_sgr(r, g, b):
    """24-bit foreground SGR escape sequence."""
    return "\x1b[38;2;%d;%d;%dm" % (int(r), int(g), int(b))


def ansi256_sgr(code):
    """256-color foreground SGR escape sequence."""
    return "\x1b[38;5;%dm" % int(code)


PALETTES = {
    ColorNone: {tok: "" for tok in TOKENS},
    Color16: {
        TokenAccent: CYAN,
        TokenOK: GREEN,
        TokenWarn: YELLOW,
        TokenBroken: RED,
        TokenUnknown: MAGENTA,
        TokenInfo: CYAN,
        TokenMuted: DIM,
        TokenRule: DIM,
        TokenTitle: BOLD,
    },
    Color256: {
        TokenAccent: ansi256_sgr(81),
        TokenOK: ansi256_sgr(78),
        TokenWarn: ansi256_sgr(214),
        TokenBroken: ansi256_sgr(203),
        TokenUnknown: ansi256_sgr(177),
        TokenInfo: ansi256_sgr(117),
        TokenMuted: ansi256_sgr(245),
        TokenRule: ansi256_sgr(240),
        TokenTitle: BOLD + ansi256_sgr(255),
    },
    ColorTrue: {
        TokenAccent: rgb_sgr(56, 189, 248),
        TokenOK: rgb_sgr(52, 211, 153),
        TokenWarn: rgb_sgr(251, 191, 36),
        TokenBroken: rgb_sgr(248, 113, 113),
        TokenUnknown: rgb_sgr(192, 132, 252),
        TokenInfo: rgb_sgr(125, 211, 252),
        TokenMuted: rgb_sgr(148, 163, 184),
        TokenRule: rgb_sgr(71, 85, 105),
        TokenTitle: BOLD + rgb_sgr(241, 245, 249),
    },
}

STATE_TOKEN = {
    "ok": TokenOK,
    "done": TokenOK,
    "warn": TokenWarn,
    "attention": TokenWarn,
    "drift": TokenWarn,
    "held": TokenWarn,
    "fail": TokenBroken,
    "broken": TokenBroken,
    "refused": TokenBroken,
    "failed": TokenBroken,
    "unknown": TokenUnknown,
    "waiting": TokenInfo,
    "note": TokenInfo,
    "skipped": TokenMuted,
    "transition": TokenAccent,
}

GLYPH = {
    "ok": "\u2713",
    "warn": "!",
    "fail": "\u2717",
    "note": "\u00b7",
    "unknown": "?",
    "transition": "\u2192",
}
STYLE_SGR = {"name": "1", "path": "2", "hint": "2"}

SPINNER_UTF8 = ("\u280b", "\u2819", "\u2839", "\u2838", "\u283c", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f")
SPINNER_ASCII = ("|", "/", "-", "\\")


class GlyphSet:
    """Sealed glyph and structural chrome set for either UTF-8 or 1-column ASCII mode."""

    def __init__(self, data):
        self._data = dict(data)
        for key, val in self._data.items():
            setattr(self, key, val)

    def __getitem__(self, key):
        return self._data[key]

    def get(self, key, default=None):
        return self._data.get(key, default)

    def mark(self, state):
        st = str(state or "").lower()
        if st in ("ok", "done"):
            return self.done
        if st in ("fail", "broken", "failed", "refused"):
            return self.broken
        if st in ("warn", "attention", "drift", "held"):
            return self.attention
        if st in ("note", "progress", "waiting", "skipped"):
            return self.progress
        if st == "transition":
            return self.transition
        return self.unknown

    def light(self, grade, mode=None):
        pal = palette_for(mode if mode is not None else Color16)
        g = str(grade or "").lower()
        if g == "healthy":
            return self.light_on, pal[TokenOK]
        if g == "degraded":
            return self.light_on, pal[TokenWarn]
        if g == "unhealthy":
            return self.light_on, pal[TokenBroken]
        if g == "needs you":
            return self.attention, pal[TokenWarn]
        return self.light_off, pal[TokenMuted]


GLYPHS_UTF8 = GlyphSet({
    "ok": "\u2713",
    "done": "\u2713",
    "fail": "\u2717",
    "broken": "\u2717",
    "warn": "!",
    "attention": "!",
    "unknown": "?",
    "question": "?",
    "note": "\u00b7",
    "progress": "\u00b7",
    "transition": "\u2192",
    "light_on": "\u25cf",
    "light_off": "\u25cb",
    "cursor": "\u276f",
    "spinner": SPINNER_UTF8,
    "bar_done": "\u2501",
    "bar_left": "\u2500",
    "rule": "\u2500",
    "accent": "\u2502",
    "tree_branch": "\u251c\u2500",
    "tree_last": "\u2514\u2500",
    "tree_stem": "\u2502 ",
    "ellipsis": "\u2026",
})

GLYPHS_ASCII = GlyphSet({
    "ok": "+",
    "done": "+",
    "fail": "x",
    "broken": "x",
    "warn": "!",
    "attention": "!",
    "unknown": "?",
    "question": "?",
    "note": ".",
    "progress": ".",
    "transition": ">",
    "light_on": "*",
    "light_off": "o",
    "cursor": ">",
    "spinner": SPINNER_ASCII,
    "bar_done": "#",
    "bar_left": "-",
    "rule": "-",
    "accent": "|",
    "tree_branch": "|-",
    "tree_last": "`-",
    "tree_stem": "| ",
    "ellipsis": "...",
})


class Mode:
    """Resolved output surface, color tier, redraw, prompt, and ASCII policy for one run."""

    def __init__(self, surface=SURFACE_SCREEN, redraw=True, prompt=False, color=True,
                 tier=Color16, ascii=False):
        self.surface = surface
        self.redraw = bool(redraw)
        self.prompt = bool(prompt)
        self.tier = tier if color and tier in PALETTES and tier != ColorNone else (Color16 if color else ColorNone)
        self.color = self.tier != ColorNone
        self.ascii = bool(ascii)

    def effective_tier(self):
        if not self.color:
            return ColorNone
        return self.tier if self.tier != ColorNone else Color16

    def as_dict(self):
        return {
            "surface": self.surface,
            "redraw": self.redraw,
            "prompt": self.prompt,
            "color": self.color,
            "tier": self.effective_tier(),
            "ascii": self.ascii,
        }


TRUECOLOR_TERMS = ("kitty", "ghostty", "wezterm", "alacritty", "iterm", "rio")


def detect_color_tier(colorterm="", term=""):
    """Detect ColorTrue, Color256, or Color16 when color is enabled."""
    ct = str(colorterm or "").lower()
    if "truecolor" in ct or "24bit" in ct:
        return ColorTrue
    t = str(term or "").lower()
    for kw in TRUECOLOR_TERMS:
        if kw in t:
            return ColorTrue
    if "256color" in t:
        return Color256
    return Color16


def utf8_locale(env=None):
    """Whether the effective character locale (LC_ALL, else LC_CTYPE, else LANG) names UTF-8."""
    env = {} if env is None else env
    for key in ("LC_ALL", "LC_CTYPE", "LANG"):
        val = env.get(key)
        if val:
            low = str(val).lower()
            return "utf-8" in low or "utf8" in low
    return True


def _is_accessible_env(env, accessible_env=None):
    if env.get("CLI_ACCESSIBLE"):
        return True
    if accessible_env:
        return bool(env.get(accessible_env))
    for key, val in env.items():
        if isinstance(key, str) and key.endswith("_ACCESSIBLE") and val:
            return True
    return False


accessible_env_set = _is_accessible_env


def choose_mode(plain=False, json_mode=False, no_color=False, force_color=False,
                ascii_mode=False, accessible=False, no_input=False,
                stdout_tty=False, stdin_tty=False, env=None, accessible_env=None):
    """Resolve Mode from flags, stream ends, and injected environment."""
    if json_mode and plain:
        raise ValueError("refused: --json and --plain cannot be used together. Choose one")
    env = {} if env is None else env
    if json_mode:
        surface = SURFACE_JSON
    elif plain or not stdout_tty:
        surface = SURFACE_PLAIN
    else:
        surface = SURFACE_SCREEN

    is_acc = bool(accessible) or _is_accessible_env(env, accessible_env=accessible_env)
    is_ci = bool(env.get("CI"))
    term_val = str(env.get("TERM") or "")

    redraw = (surface == SURFACE_SCREEN) and (not is_acc) and (not is_ci) and (term_val != "dumb")
    color_on = (bool(force_color) and not plain and not json_mode) or (
        surface == SURFACE_SCREEN and not no_color and not env.get("NO_COLOR") and term_val != "dumb"
    )
    tier = detect_color_tier(env.get("COLORTERM", ""), term_val) if color_on else ColorNone
    prompt = bool(stdout_tty and stdin_tty and not no_input and not json_mode)
    use_ascii = bool(ascii_mode or term_val == "dumb" or not utf8_locale(env))
    return Mode(
        surface=surface,
        redraw=redraw,
        prompt=prompt,
        color=(tier != ColorNone),
        tier=tier,
        ascii=use_ascii,
    )


def glyphs_for(mode_or_ascii=False):
    """Return GLYPHS_ASCII when mode_or_ascii requests ASCII, else GLYPHS_UTF8."""
    if isinstance(mode_or_ascii, Mode):
        return GLYPHS_ASCII if mode_or_ascii.ascii else GLYPHS_UTF8
    return GLYPHS_ASCII if bool(mode_or_ascii) else GLYPHS_UTF8


def _tier_of(mode_or_tier):
    if isinstance(mode_or_tier, Mode):
        return mode_or_tier.effective_tier()
    if mode_or_tier in PALETTES:
        return mode_or_tier
    return ColorNone


def palette_for(mode_or_tier):
    """Semantic SGR dictionary for a Mode or ColorTier."""
    return PALETTES[_tier_of(mode_or_tier)]


def fg_escape(mode_or_tier, token):
    """Foreground SGR escape sequence for token at mode_or_tier, or empty string."""
    return palette_for(mode_or_tier).get(token, "")


def bold_fg_escape(mode_or_tier, token):
    """Bold foreground SGR escape sequence for token at mode_or_tier, or empty string."""
    fg = fg_escape(mode_or_tier, token)
    if not fg:
        return ""
    if BOLD in fg:
        return fg
    return fg + BOLD


def paint_token(text, token, mode_or_tier):
    """Wrap text in token's SGR and RESET when color is active; else return text untouched."""
    if not text:
        return ""
    attr = fg_escape(mode_or_tier, token)
    if not attr:
        return text
    return attr + text + RESET


def state_color_escape(state, mode_or_tier):
    """Tiered SGR escape sequence for a semantic state."""
    tok = STATE_TOKEN.get(str(state or "").lower(), TokenWarn)
    return fg_escape(mode_or_tier, tok)


def grade_exit(outcomes):
    """Map check outcomes to 0 (ok/warn), 1 (fail), or 3 (unknown).

    Fail (1) strictly outranks Unknown (3), which outranks OK/Warn (0).
    """
    if outcomes is None:
        return EXIT_OK
    if isinstance(outcomes, (str, dict)):
        items = (outcomes,)
    else:
        items = outcomes
    has_fail = False
    has_unknown = False
    for item in items:
        if isinstance(item, dict):
            st = item.get("state", item.get("outcome", item.get("status", "")))
        elif isinstance(item, (tuple, list)):
            st = item[0] if item else ""
        else:
            st = item
        if isinstance(st, int) and not isinstance(st, bool):
            if st == EXIT_FAIL:
                has_fail = True
            elif st == EXIT_UNKNOWN:
                has_unknown = True
            continue
        s = str(st or "").strip().lower()
        if s in ("fail", "broken", "failed", "refused", "error"):
            has_fail = True
        elif s in ("unknown", "unread", "unchecked"):
            has_unknown = True
    if has_fail:
        return EXIT_FAIL
    if has_unknown:
        return EXIT_UNKNOWN
    return EXIT_OK


_GLOBAL_BOOL_FLAGS = {
    "--plain": "plain",
    "--json": "json_mode",
    "--no-color": "no_color",
    "--color": "force_color",
    "--ascii": "ascii_mode",
    "--accessible": "accessible",
    "--no-input": "no_input",
}


def _parse_bool_flag(name: str, raw: str) -> bool:
    val = str(raw).strip().lower()
    if val in ("1", "true", "t", "yes", "y", "on"):
        return True
    if val in ("0", "false", "f", "no", "n", "off"):
        return False
    raise ValueError("refused: %s expects a boolean value, got %r" % (name, raw))


def parse_global_flags(argv, env=None):
    """Extract global CLI flags from argv and return (flags, rest).

    Handles --plain, --color, --no-color, --ascii, --accessible, --no-input,
    and --json (including --flag=true|false). Refuses --plain and --json
    together with ValueError for exit 2. Stops scanning at `--`.
    """
    env = {} if env is None else env
    flags = {
        "plain": False,
        "json_mode": False,
        "no_color": bool(env.get("NO_COLOR")),
        "force_color": False,
        "ascii_mode": False,
        "accessible": _is_accessible_env(env),
        "no_input": False,
    }
    rest = []
    args = list(argv or ())
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            rest.extend(args[i:])
            break
        if "=" in arg and arg.startswith("--"):
            name, val = arg.split("=", 1)
            key = _GLOBAL_BOOL_FLAGS.get(name)
            if key is not None:
                b = _parse_bool_flag(name, val)
                flags[key] = b
                if name == "--color" and b:
                    flags["no_color"] = False
                elif name == "--no-color" and b:
                    flags["force_color"] = False
                i += 1
                continue
        key = _GLOBAL_BOOL_FLAGS.get(arg)
        if key is not None:
            flags[key] = True
            if arg == "--color":
                flags["no_color"] = False
            elif arg == "--no-color":
                flags["force_color"] = False
            i += 1
            continue
        rest.append(arg)
        i += 1
    if flags["plain"] and flags["json_mode"]:
        raise ValueError("refused: --json and --plain cannot be used together. Choose one")
    return flags, rest


GAP = "  "
LEAD = 6  # a value not ours to break stands whole at this column under its line (design/23 V11)
FALLBACK_WIDTH = 80
LEAST_WIDTH = 40
MAX_WIDTH = 65535
LAST_ROOM = 24  # a last column with less room puts a long last cell under its row (R5)
ROW_LABEL = 11
ROW_COL = 2 + ROW_LABEL + 1
FINDING_WIDTH = 60
WIRE_WIDTH = 120
ZERO_WIDTH = ("Mn", "Me", "Cf")
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")
JSON_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")  # \t and \n survive as valid JSON escapes


LINE_CONTROL = re.compile("[\u2028\u2029\u202a-\u202e\u2066-\u2069]")  # line and direction controls
ZERO_CONTROL = re.compile("[\u200b-\u200f\ufeff]")  # zero-width (row sc12-picker R1)
BREAK = re.compile("\r\n|[\t\n\x0b\x0c\r\x1c-\x1e\x85]")  # a tab or a line break
# a whole escape sequence (row sc17-narrow-screens R9; review 1 L1 and L2), in its 7-bit or its
# 8-bit form: a CSI (colour, a cursor move) to its final byte; an OSC (a title, a link), or
# another string (DCS, SOS, PM, APC), to its BEL or its ST, or to the ESC or the line break that
# cuts it short; an escape with intermediate bytes (`ESC ( B`, what `tput sgr0` sends); a
# two-byte one (`ESC 7`, `ESC =`, `ESC M`). A sequence the text ends inside goes as far as it
# goes, so a live line read between two chunks shows no half of one. A lone ESC before anything
# else, a lower-case letter included, is a control byte as before (R9).
ESCAPE = re.compile(
    "(?:\x1b\\[|\x9b)[0-?]*[ -/]*(?:[@-~]|\\Z)"
    "|(?:\x1b[\\]PX^_]|[\x90\x98\x9d\x9e\x9f])[^\x07\x1b\x9c\r\n]*(?:\x07|\x1b\\\\|\x9c|(?=[\x1b\r\n])|\\Z)"
    "|\x1b[ -/]+(?:[0-~]|\\Z)"
    "|\x1b[0-_]")

DEFAULT_COMMAND_OPENINGS = ("sudo ", "ssh ", "make ", "go ", "python3 ", "agentik ", "/")


def visible(text):
    """Return text with all ANSI escape sequences stripped."""
    return ESCAPE.sub("", str(text))


def clean(value: object) -> str:
    """The value as text, with its control characters removed: a whole escape sequence first, so
    a command's colour or title leaves none of its letters behind (row sc17-narrow-screens R9),
    then each control byte left; a tab or a line break becomes one space, so no value splits a
    row or glues two words, and the line and direction controls go, so no value reorders a row
    or starts another, and the zero-width characters go, so two values that look alike are alike
    (row sc12-picker R1)."""
    text = ESCAPE.sub("", str(value))
    return ZERO_CONTROL.sub("", LINE_CONTROL.sub("", CONTROL.sub("", BREAK.sub(" ", text))))


def columns(text: str) -> int:
    """The screen columns a text takes: a wide or fullwidth character two, a combining mark or a
    zero-width character none (row sc3-table R2), any other one."""
    return sum(0 if unicodedata.combining(c) or unicodedata.category(c) in ZERO_WIDTH and c != "\xad"
               else 2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def measure(text: str) -> int:
    """Visible screen columns of text, ignoring ANSI escape sequences."""
    return columns(visible(text))


def resolve_width(columns_env="", tty_columns=None) -> int:
    """Width ladder: Use COLUMNS then tty_columns within 40..65535, else 80."""
    given = str(columns_env or "").strip().lstrip("0")
    if re.fullmatch(r"[0-9]{1,5}", given):
        n = int(given)
        if LEAST_WIDTH <= n <= MAX_WIDTH:
            return n
    if tty_columns is not None:
        try:
            n = int(tty_columns)
            if LEAST_WIDTH <= n <= MAX_WIDTH:
                return n
        except (TypeError, ValueError, OverflowError):
            pass
    return FALLBACK_WIDTH


def starts_command(text, command_openings=None):
    """Whether text begins with a runnable shell command prefix."""
    s = str(text or "")
    openings = tuple(command_openings) if command_openings is not None else DEFAULT_COMMAND_OPENINGS
    for prefix in openings:
        if prefix and s.startswith(prefix):
            return True
    return False


def opens_command(line, command_openings=None):
    """Whether line (ignoring ANSI escapes) starts with or labels a runnable command."""
    vis = visible(line)
    if starts_command(vis, command_openings):
        return True
    if ": " in vis:
        _, after = vis.split(": ", 1)
        if starts_command(after, command_openings):
            return True
    stripped = vis.lstrip(" ")
    if "  " in stripped:
        lbl, rest = stripped.split("  ", 1)
        if lbl and " " not in lbl and ":" not in lbl and starts_command(rest.lstrip(" "), command_openings):
            return True
    return False


def _wrap(text, room):
    """The text in lines of at most `room` columns, broken at spaces; a word longer than the room
    stands whole on a line of its own (row sc3-table R4)."""
    if not text:
        return [""]
    lines, now = [], ""
    for word in text.split():
        if now and columns(now) + 1 + columns(word) <= room:
            now += " " + word
        else:
            if now:
                lines.append(now)
            now = word
    return lines + [now] if now or not lines else lines


def _hang(first_head, cont_head, text, width):
    """Wrap text after first_head with continuations prefixed by cont_head."""
    room = width - measure(first_head)
    if room < 10:
        return [first_head.rstrip(" "), (cont_head + text).rstrip(" ")]
    parts = _wrap(text, room)
    out = [(first_head + parts[0]).rstrip(" ")]
    for part in parts[1:]:
        out.append((cont_head + part).rstrip(" "))
    return out


def _cut_to(text, room, ellipsis="\u2026"):
    """The text whole where it fits the room, else cut to it with ellipsis (row sc7 F1)."""
    return text if columns(text) <= room else fit(text, room, ellipsis)


def fit(text, room, mark):
    """The text cut so that it and its mark take at most `room` columns; a combining mark stays
    with the character it follows."""
    room -= columns(mark)
    kept, used = [], 0
    for c in text:
        used += columns(c)
        if used > room:
            break
        kept.append(c)
    return "".join(kept) + mark


def _cleaned(obj):
    """For --json: ANSI escape sequences and C0/C1 control bytes removed outside \\n and \\t."""
    if isinstance(obj, str):
        return JSON_CONTROL.sub("", ESCAPE.sub("", obj))
    if isinstance(obj, dict):
        return {clean(k): _cleaned(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_cleaned(v) for v in obj]
    return obj


clean_json = _cleaned


def name(text):
    return (text, "name")


def path(text):
    return (text, "path")


def cut(text):
    """A cell that, on a terminal, ends at its room with `…` where it does not fit (row sc7 R2):
    a summary, never a key, a value, a path or a command. Off a terminal it prints whole."""
    return (text, "cut")


def colour_off(env, no_color):
    return bool(no_color or env.get("NO_COLOR") or env.get("TERM") == "dumb")


def format_rule(mode, width=FALLBACK_WIDTH, label=""):
    """Width-aware horizontal rule on Screen; bare or unornamented title on Plain."""
    w = resolve_width(tty_columns=width)
    if mode.surface != SURFACE_SCREEN:
        if not label:
            return ""
        return paint_token(label, TokenTitle, mode)
    g = glyphs_for(mode)
    if not label:
        return paint_token(g.rule * w, TokenRule, mode)
    lw = measure(label)
    lead_cols = 2
    if w >= lead_cols + 1 + lw + 1 + 1:
        lead = paint_token(g.rule * lead_cols, TokenRule, mode)
        trail = paint_token(g.rule * (w - lead_cols - 1 - lw - 1), TokenRule, mode)
        return lead + " " + paint_token(label, TokenTitle, mode) + " " + trail
    if w >= lead_cols + 1 + lw:
        return paint_token(g.rule * lead_cols, TokenRule, mode) + " " + paint_token(label, TokenTitle, mode)
    return paint_token(_cut_to(label, w, g.ellipsis), TokenTitle, mode)


def format_empty_section(title, start_cmd="", guide_url="", count_note="", mode=None):
    """Render empty-section capability scaffolding (`none yet` + `start` + `guide`)."""
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    g = glyphs_for(m)
    mark = paint_token(g.progress, TokenMuted, m) if m.color else g.progress
    tail = "none yet"
    if count_note:
        tail += "   " + clean(count_note)
    pad = " " * max(2, 12 - columns(clean(title)))
    head_text = "%s %s%s%s" % (mark, clean(title), pad, paint_token(tail, TokenMuted, m))
    out = [head_text.rstrip(" ")]
    if start_cmd:
        out.append(("    %s%s" % (paint_token("start", TokenMuted, m) + "     ", clean(start_cmd))).rstrip(" "))
    if guide_url:
        out.append(("    %s%s" % (paint_token("guide", TokenMuted, m) + "     ", clean(guide_url))).rstrip(" "))
    return out


def _reading_counts_words(separator: str, need=None, unknown=None, passed=None) -> str:
    parts = []
    has_need = need is not None and need > 0
    if has_need:
        parts.append("1 check needs you" if need == 1 else "%d checks need you" % need)
    if unknown is not None and unknown > 0:
        if has_need:
            parts.append("%d unknown" % unknown)
        else:
            parts.append("1 check could not be read" if unknown == 1 else "%d checks could not be read" % unknown)
    if passed is not None:
        parts.append("%d pass" % passed)
    if not parts:
        return "nothing needs you"
    return (" " + separator + " ").join(parts)


def _normalize_reading_row(row):
    if isinstance(row, dict):
        return {
            "state": str(row.get("state", "unknown")),
            "label": clean(row.get("label", "")),
            "finding": clean(row.get("finding", "")),
            "fix": clean(row.get("fix", "")),
            "at_remote": bool(row.get("at_remote", False)),
        }
    items = list(row)
    return {
        "state": str(items[0]) if len(items) > 0 else "unknown",
        "label": clean(items[1]) if len(items) > 1 else "",
        "finding": clean(items[2]) if len(items) > 2 else "",
        "fix": clean(items[3]) if len(items) > 3 else "",
        "at_remote": bool(items[4]) if len(items) > 4 else False,
    }


def format_reading(header="", grade="healthy", rows=(), need=None, unknown=None, passed=None,
                   say="", under=(), tail=(), more="", at="", all_rows=False, elapsed="",
                   bare=False, mode=None, width=FALLBACK_WIDTH, command_openings=None):
    """Format a quiet-by-default Reading screen as a list of lines."""
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    w = resolve_width(tty_columns=width)
    g = glyphs_for(m)
    out = []

    if header:
        out.append(paint_token(clean(header), TokenTitle, m).rstrip(" "))
        if m.surface == SURFACE_SCREEN:
            out.append(format_rule(m, w, ""))
        else:
            out.append("")

    light_glyph, light_sgr = g.light(grade, m)
    painted_light = (light_sgr + light_glyph + RESET) if (m.color and light_sgr) else light_glyph
    words = clean(say) if say else _reading_counts_words(g.progress, need, unknown, passed)
    if bare:
        left = "%s %s" % (painted_light, clean(grade))
    else:
        left = "%s %s   %s" % (painted_light, clean(grade), words)
    if elapsed:
        dur = clean(elapsed)
        dur_painted = paint_token(dur, TokenMuted, m)
        gap = 2
        if m.surface == SURFACE_SCREEN and measure(left) + 2 + measure(dur) <= w:
            gap = w - measure(left) - measure(dur)
        out.append((left + (" " * gap) + dur_painted).rstrip(" "))
    else:
        out.append(left.rstrip(" "))

    for line in under:
        out.append(clean(line).rstrip(" "))

    norm_rows = [_normalize_reading_row(r) for r in rows]
    shown_rows = [
        r for r in norm_rows
        if all_rows or r["state"].lower() not in ("ok", "done")
    ]
    lw = max([columns(r["label"]) for r in shown_rows] or [0])
    col = 2 + 2 + lw + len(GAP)
    fw = FINDING_WIDTH
    if m.surface == SURFACE_SCREEN and (w - col) < fw:
        fw = max(w - col, 20)
    at_pad = " " * col

    if shown_rows:
        out.append("")
    for r in shown_rows:
        finding = r["finding"]
        under_cmd = bool(
            finding
            and opens_command(finding, command_openings)
            and (col + columns(finding) > min(w, WIRE_WIDTH))
        )
        flines = [""]
        if finding and not under_cmd:
            flines = _wrap(finding, fw)
        st_sgr = state_color_escape(r["state"], m)
        raw_mark = g.mark(r["state"])
        mark = (st_sgr + raw_mark + RESET) if (m.color and st_sgr) else raw_mark
        head = "  %s %s%s%s" % (
            mark,
            r["label"],
            " " * (lw - columns(r["label"]) + len(GAP)),
            flines[0],
        )
        out.append(head.rstrip(" "))
        if under_cmd:
            out.append(("    " + finding).rstrip(" "))
        for extra in flines[1:]:
            out.append((at_pad + extra.lstrip(" ")).rstrip(" "))
        if r["fix"]:
            out.append((at_pad + "fix: " + r["fix"]).rstrip(" "))
            if r["at_remote"] and at:
                out.append((at_pad + "at   " + clean(at)).rstrip(" "))

    for line in tail:
        out.append(clean(line).rstrip(" "))
    if more:
        out.append("")
        out.append(("  " + paint_token("more: " + clean(more), TokenMuted, m)).rstrip(" "))
    return out


def _label_cell(label):
    return label + (" " * max(1, ROW_LABEL + 1 - columns(label)))


def _painted_label_cell(mode, label):
    pad = " " * max(1, ROW_LABEL + 1 - columns(label))
    return paint_token(label, TokenMuted, mode) + pad


def _holds_copied(text, command_openings=None):
    s = str(text or "")
    for idx in range(len(s)):
        if idx > 0 and s[idx - 1] not in (" ", "`"):
            continue
        rest = s[idx:]
        if rest.startswith("'"):
            rest = rest[1:]
        if starts_command(rest, command_openings) or rest.startswith("/") or rest.startswith("~/"):
            return True
    return False


def format_refusal_card(label="server", state="", thing="", chosen=False, state_wraps=False,
                        why="", rows=(), fix="", next_="", next_command=False, then=(),
                        ways=(), at="", log="", mode=None, width=FALLBACK_WIDTH,
                        command_openings=None):
    """Format a refusal as a copy-safe left-rail Card on Screen, or clean unbordered Lines on Plain."""
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    g = glyphs_for(m)
    lbl = clean(label) or "server"
    th = clean(thing)
    st = clean(state)
    if chosen and th and st:
        th = '"%s"' % th
    value = (" ".join(p for p in (th, st) if p)).strip()

    norm_rows = [(clean(k), clean(v)) for k, v in (rows.items() if isinstance(rows, dict) else rows)]
    norm_ways = [(clean(k), clean(v)) for k, v in (ways.items() if isinstance(ways, dict) else ways)]
    norm_then = [clean(t) for t in then if clean(t)]

    use_fix = clean(fix)
    use_then = norm_then
    is_cmd = bool(next_command)
    if use_fix:
        use_then = []
        is_cmd = True
    elif next_:
        use_fix = clean(next_)
        if use_fix.startswith("report it: "):
            use_fix = use_fix[len("report it: "):]

    if m.surface != SURFACE_SCREEN or (width is not None and width < LEAST_WIDTH):
        wrap = width is not None and width >= LEAST_WIDTH
        at_width = width if wrap else FALLBACK_WIDTH
        head0 = "%s %s%s" % (g.broken, _label_cell(lbl), value)
        if wrap and state_wraps and columns(head0) > at_width:
            lead0 = "%s %s" % (g.broken, _label_cell(lbl))
            out = _hang(lead0, " " * columns(lead0), value, at_width)
        else:
            out = [head0.rstrip(" ")]

        if why:
            wlines = _wrap(clean(why), max(at_width - ROW_COL, 20)) if wrap else [clean(ln) for ln in str(why).splitlines()]
            for wl in wlines:
                out.append(((" " * ROW_COL) + wl).rstrip(" "))

        for rk, rv in norm_rows:
            out.append(("  " + _label_cell(rk) + rv).rstrip(" "))

        if use_fix:
            fhead = "  " + _label_cell("fix")
            cmd_like = is_cmd or starts_command(use_fix, command_openings)
            if columns(fhead + use_fix) <= at_width or (not wrap and (cmd_like or _holds_copied(use_fix, command_openings))):
                out.append((fhead + use_fix).rstrip(" "))
            elif cmd_like:
                out.extend(["  fix", "    " + use_fix])
            else:
                out.extend(_hang(fhead, " " * columns(fhead), use_fix, at_width))

        for tl in use_then:
            if columns((" " * ROW_COL) + tl) > at_width:
                out.append("    " + tl)
            else:
                out.append((" " * ROW_COL) + tl)

        if at:
            out.append(("  " + _label_cell("at") + clean(at)).rstrip(" "))

        for wk, wv in norm_ways:
            wrow = "  " + _label_cell(wk) + wv
            if columns(wrow) <= at_width or not wrap:
                out.append(wrow.rstrip(" "))
            else:
                out.extend(["  " + wk, "    " + wv])

        if log:
            lclean = clean(log)
            lrow = "  " + _label_cell("log") + lclean
            if columns(lrow) <= at_width:
                out.append(lrow.rstrip(" "))
            else:
                out.extend(["  log", "    " + lclean])
        return out

    w = resolve_width(tty_columns=width)
    rail = paint_token(g.accent, TokenBroken, m) + " "
    cont_pad = rail + (" " * (ROW_LABEL + 1))
    bmark_sgr = bold_fg_escape(m, TokenBroken)
    mark0 = (bmark_sgr + g.broken + RESET) if (m.color and bmark_sgr) else g.broken
    row0_head = mark0 + " " + _painted_label_cell(m, lbl)

    if state_wraps and measure(row0_head + value) > w:
        out = _hang(row0_head, cont_pad, value, w)
    else:
        out = [(row0_head + value).rstrip(" ")]

    if why:
        room = max(w - ROW_COL, 20)
        for wl in _wrap(clean(why), room):
            out.append((cont_pad + wl).rstrip(" "))

    for rk, rv in norm_rows:
        out.append((rail + _painted_label_cell(m, rk) + rv).rstrip(" "))

    if use_fix:
        if is_cmd or starts_command(use_fix, command_openings):
            out.append((rail + paint_token("fix", TokenMuted, m)).rstrip(" "))
            out.append("    " + use_fix)
        else:
            fhead = rail + _painted_label_cell(m, "fix")
            if measure(fhead + use_fix) <= w:
                out.append((fhead + use_fix).rstrip(" "))
            else:
                out.extend(_hang(fhead, cont_pad, use_fix, w))

    for tl in use_then:
        out.append("    " + tl)

    if at:
        out.append((rail + _painted_label_cell(m, "at") + clean(at)).rstrip(" "))

    for wk, wv in norm_ways:
        out.append((rail + paint_token(wk, TokenMuted, m)).rstrip(" "))
        out.append("    " + wv)

    if log:
        lclean = clean(log)
        lrow = rail + _painted_label_cell(m, "log") + lclean
        if measure(lrow) <= w:
            out.append(lrow.rstrip(" "))
        else:
            out.append((rail + paint_token("log", TokenMuted, m)).rstrip(" "))
            out.append("    " + lclean)

    return out


HIDE_CURSOR = "\033[?25l"
SHOW_CURSOR = "\033[?25h"
SYNC_BEGIN = "\033[?2026h"
SYNC_END = "\033[?2026l"
ERASE_LINE = "\033[2K"
ERASE_DOWN = "\033[J"


def _cursor_up(n):
    return "\033[%dA" % n if n > 0 else ""


def _rows_at(text, width):
    if not width or width <= 0:
        return 1
    cols = measure(text)
    if cols <= 0:
        return 1
    return (cols + width - 1) // width


def format_progress_bar(done, total, width=20, mode=None, nums=""):
    """Render a bounded progress bar strictly when total > 0; return nums (or '') otherwise."""
    nums_str = clean(nums) if nums else ""
    if total is None or total <= 0:
        return nums_str
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_SCREEN, color=False)
    g = glyphs_for(m)
    w = min(MAX_WIDTH, max(int(width), 0))
    if nums_str:
        room = w - measure(nums_str) - 1
        if room < 3:
            return nums_str
    else:
        room = w
        if room < 1:
            return ""
    clamped = min(max(int(done or 0), 0), int(total))
    filled = (room * clamped) // int(total)
    if clamped > 0 and filled == 0 and room >= 2:
        filled = 1
    left = room - filled
    done_part = paint_token(g.bar_done * filled, TokenAccent, m) if filled > 0 else ""
    left_part = paint_token(g.bar_left * left, TokenRule, m) if left > 0 else ""
    track = done_part + left_part
    if nums_str:
        return track + " " + nums_str
    return track


END_WAIT = 0.05     # cw5: the most a default end inside a write waits for its terminal bytes


def _write_ready(fd: int, data: bytes, timeout: float = 0) -> bytes:
    """Return the unwritten suffix. Never change flags on a shared file description.

    A tty can stop even after polling writable. Open it separately with O_NONBLOCK.
    For a pipe, poll for each single-writer chunk no larger than POSIX PIPE_BUF.
    """
    deadline = time.monotonic() + timeout
    private = None
    try:
        if os.isatty(fd) and os.get_blocking(fd):
            try:
                private = os.open(os.ttyname(fd), os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
                if not os.path.samestat(os.fstat(private), os.fstat(fd)):
                    return data
            except OSError:
                return data
            fd = private
        poll = select.poll() if hasattr(select, "poll") else None
        if poll is not None:
            poll.register(fd, select.POLLOUT)
        pending = memoryview(data)
        while pending:
            left = deadline - time.monotonic() if timeout else 0
            if left < 0:
                break
            try:
                if poll is not None:
                    if not poll.poll(left * 1000):
                        break
                elif not select.select([], [fd], [], left)[1]:
                    break
                written = os.write(fd, pending[:512])
            except (InterruptedError, BlockingIOError):
                if not timeout:
                    break
                continue
            if not written:
                break
            pending = pending[written:]
        return data[len(data) - len(pending):]
    finally:
        if private is not None:
            os.close(private)


class LiveRegion:
    """Atomic DEC Mode 2026 live terminal region with cursor hide/restore and static fallback."""

    def __init__(self, stream=None, mode=None, width=None, cursor=True, install_signals=False):
        if isinstance(stream, Term):
            self._stream = stream.err
        elif isinstance(stream, _Stream):
            self._stream = stream
        elif stream is None:
            self._stream = _Stream(sys.stderr, False)
        else:
            self._stream = _Stream(stream, False)
        self.mode = mode if isinstance(mode, Mode) else self._stream.mode
        self._width_src = width
        self.cursor = bool(cursor)
        self._install_signals = bool(install_signals)
        self._hidden = False
        self._show_owed = False
        self._drawn = 0
        self._closed = False
        self._last_static = None
        self._saved_handlers = {}
        self._writing = False
        self._stop_owed = None
        self._in_flight = ""
        self._ending = False
        self._stopping = False
        self.frame = 0

    def _is_redrawing(self):
        return self.mode.surface == SURFACE_SCREEN and self.mode.redraw

    def _current_width(self):
        w = None
        if callable(self._width_src):
            try:
                w = self._width_src()
            except Exception:
                w = None
        elif isinstance(self._width_src, int):
            w = self._width_src
        elif self._stream is not None:
            w = self._stream.width()
        return resolve_width(tty_columns=w)

    def _write_raw(self, data, *, rows=None, hidden=None):
        if not data or self._stream is None or self._stream.gone:
            return False
        self._writing = True    # cw5: no signal handler writes inside this write
        self._in_flight = data
        try:
            self._stream.put(data, wait=True)
            self._stream.flush()
            if self._stream.gone:
                return False
            # Commit before servicing any deferred stop. A failed draw owns no new rows.
            if rows is not None:
                self._drawn = rows
            if hidden is not None:
                self._hidden = hidden
                self._show_owed = False
            return True
        except BaseException:
            # A partial write may already have sent the hide before an interrupt.
            if hidden:
                self._show_owed = True
            raise
        finally:
            self._writing = False
            self._in_flight = ""
            owed, self._stop_owed = self._stop_owed, None
            if owed is not None:    # a ^Z that came inside the write: show the cursor, then stop
                self._stop_now(*owed)

    def _ensure_signals(self):
        if not self._install_signals or self._saved_handlers or not self._is_redrawing():
            return
        if threading.current_thread() is not threading.main_thread():
            return
        sigs = [signal.SIGINT, signal.SIGTERM]
        for name in ("SIGTSTP", "SIGCONT"):
            sig = getattr(signal, name, None)
            if sig is not None:
                sigs.append(sig)
        for sig in sigs:
            try:
                prev = signal.getsignal(sig)
                self._saved_handlers[sig] = prev
                if name_for_sig(sig) == "SIGTSTP":
                    signal.signal(sig, self._on_sigtstp)
                elif name_for_sig(sig) == "SIGCONT":
                    signal.signal(sig, self._on_sigcont)
                else:
                    signal.signal(sig, self._on_term_signal)
            except (ValueError, OSError):
                pass

    def _uninstall_signals(self):
        if not self._saved_handlers:
            return
        if threading.current_thread() is threading.main_thread():
            for sig, prev in list(self._saved_handlers.items()):
                try:
                    signal.signal(sig, prev)
                except (ValueError, OSError):
                    pass
        self._saved_handlers.clear()

    def _restore_cursor_now(self):
        if self._hidden or self._show_owed:
            self._write_raw(SHOW_CURSOR, hidden=False)

    def _end_on_descriptor(self):
        """cw5: what a default end inside the region's write owes the terminal, the end of the
        frame's synchronized update and the cursor's show, written straight to the stream's
        descriptor and never through the buffered stream, whose write is in flight. It waits
        at most END_WAIT seconds in all for the descriptor to take them, so a slow reader still
        gets the show; a descriptor still full at the bound, a closed pipe or a stream with no
        descriptor is skipped, so the process ends soon even when nobody reads its output.
        The show is owed even if only part of a cursor change reached the screen."""
        owe_show = self._hidden or self._show_owed or HIDE_CURSOR in self._in_flight
        data = ((SYNC_END if SYNC_BEGIN in self._in_flight else "") + (
            SHOW_CURSOR if owe_show else "")).encode("ascii")
        if not data:
            return
        try:
            _write_ready(self._stream.raw.fileno(), data, END_WAIT)
        except Exception:   # every failure is skipped: the process is ending
            pass

    def _on_term_signal(self, signum, _frame):
        if self._ending:    # cw5: any second end signal inside the bounded wait: the first ends
            return
        prev = self._saved_handlers.get(signum)
        if self._writing and prev == signal.SIG_DFL and hasattr(signal, "raise_signal"):
            # cw5: a default end inside the write ends at once, never waiting on the stream; the
            # handlers stay until the bytes are out, so a second end signal has no window.
            # Whatever the wait raises, the end is still raised, and the mark never outlives
            # this handler in a process that goes on living.
            self._ending = True
            try:
                self._end_on_descriptor()
            finally:
                try:
                    self._uninstall_signals()
                finally:
                    try:
                        signal.raise_signal(signum)
                    finally:
                        self._ending = False
            return
        if not self._writing:   # cw5: in a write the cursor stays owed, and `close` shows it
            self._restore_cursor_now()
        self._uninstall_signals()
        if prev is signal.default_int_handler:
            raise KeyboardInterrupt
        if callable(prev):
            prev(signum, _frame)
            return
        if prev == signal.SIG_DFL and hasattr(signal, "raise_signal"):
            signal.raise_signal(signum)

    def _on_sigtstp(self, signum, _frame):
        if self._stopping:  # cw5: a ^Z while a stop is under way joins it, as pending ones do
            return
        prev = self._saved_handlers.get(signum)
        if self._writing:   # cw5: the stop waits for the write; `_write_raw` then shows and stops
            if self._stop_owed is None:     # the handler it goes to is kept now: a SIGINT in
                self._stop_owed = (signum, prev)    # the same write clears the saved ones
            return
        if self._stop_owed is not None:     # the write has ended and its owed stop is not yet
            (signum, prev), self._stop_owed = self._stop_owed, None     # taken: one stop
        self._stop_now(signum, prev)

    def _stop_now(self, signum, prev):
        self._stopping = True
        try:
            self._restore_cursor_now()
            if threading.current_thread() is threading.main_thread():
                try:
                    signal.signal(signum, signal.SIG_DFL if prev is None else prev)
                except (ValueError, OSError):
                    pass
        finally:
            self._stopping = False
        if hasattr(signal, "raise_signal"):
            signal.raise_signal(signum)

    def _on_sigcont(self, signum, _frame):
        prev = self._saved_handlers.get(signum)
        stop = getattr(signal, "SIGTSTP", None)
        if (stop is not None and stop in self._saved_handlers
                and not self._closed and not self._stopping
                and threading.current_thread() is threading.main_thread()):
            try:
                signal.signal(stop, self._on_sigtstp)
            except (ValueError, OSError):
                pass
        # cw5: in a write the hide stays owed; `_hidden` stays false, so the next draw hides
        if (not self._writing and self._is_redrawing() and self.cursor and not self._closed
                and self._drawn > 0 and not self._hidden):
            self._write_raw(HIDE_CURSOR, hidden=True)
        if callable(prev):
            prev(signum, _frame)

    def _norm_lines(self, lines):
        if lines is None:
            return []
        if isinstance(lines, str):
            return lines.splitlines()
        return [str(ln) for ln in lines]

    def _build_replace(self, lines, region_len, width):
        parts = []
        if self._drawn > 0:
            parts.append(_cursor_up(self._drawn))
        total_rows = 0
        keep_rows = 0
        start_region = len(lines) - region_len
        for idx, line in enumerate(lines):
            n = _rows_at(line, width)
            parts.append(ERASE_DOWN if n > 1 else ERASE_LINE)
            parts.append(line + "\n")
            total_rows += n
            if idx >= start_region:
                keep_rows += n
        extra = self._drawn - total_rows
        if extra > 0:
            if lines:
                parts.append(ERASE_DOWN)
            else:
                parts.append((ERASE_LINE + "\n") * extra)
                parts.append(_cursor_up(extra))
        return "".join(parts), keep_rows

    def draw(self, lines, log=None):
        """Render lines into the live region (DEC 2026 atomic redraw, or static lines off-TTY)."""
        self._closed = False
        log_lines = self._norm_lines(log)
        region_lines = self._norm_lines(lines)
        if not self._is_redrawing():
            out = []
            for ln in log_lines:
                out.append(ln)
            if region_lines and region_lines != self._last_static:
                out.extend(region_lines)
            if out and self._write_raw("\n".join(out) + "\n") and region_lines:
                self._last_static = list(region_lines)
            self.frame += 1
            return
        self._ensure_signals()
        width = self._current_width()
        combined = log_lines + region_lines
        hide = self.cursor and not self._hidden and bool(region_lines)
        body, rows = self._build_replace(combined, len(region_lines), width)
        if not hide and not body:
            return
        buf = []
        if hide:
            buf.append(HIDE_CURSOR)
        if body:
            buf.append(SYNC_BEGIN)
            buf.append(body)
            buf.append(SYNC_END)
        if self._write_raw("".join(buf), rows=rows, hidden=True if hide else None):
            self.frame += 1

    def update(self, label, state="active", done=None, total=None, elapsed="", detail="", log=None):
        """Draw one status/progress line using spinner or static transition fallback."""
        g = glyphs_for(self.mode)
        lbl = clean(label)
        det = clean(detail) if detail else ""
        el = clean(elapsed) if elapsed else ""
        st = str(state or "active").lower()
        width = self._current_width()
        if self._is_redrawing():
            if st == "unknown":
                mark = paint_token(g.unknown, TokenUnknown, self.mode)
            elif st in STATE_TOKEN:
                mark = paint_token(g.mark(st), STATE_TOKEN[st], self.mode)
            else:
                spin_char = g.spinner[self.frame % len(g.spinner)]
                mark = paint_token(spin_char, TokenAccent, self.mode)
            parts = [p for p in (lbl, det) if p]
            if total is not None and total > 0 and st != "unknown":
                clamped = min(max(int(done or 0), 0), int(total))
                nums = "%d/%d" % (clamped, int(total))
                used = measure(lbl) + measure(det) + measure(el) + 8
                bar_w = max(12, min(28, width - used))
                parts.append(format_progress_bar(clamped, total, width=bar_w, mode=self.mode, nums=nums))
            left = ("%s %s" % (mark, "  ".join(parts))).rstrip(" ")
            if el:
                el_painted = paint_token(el, TokenMuted, self.mode)
                gap = max(2, width - measure(left) - measure(el))
                line = left + (" " * gap) + el_painted
            else:
                line = left
            self.draw([line], log=log)
            return
        if st in STATE_TOKEN:
            mark = paint_token(g.mark(st), STATE_TOKEN[st], self.mode)
        else:
            mark = paint_token(g.transition, TokenAccent, self.mode)
        parts = [p for p in (lbl, det) if p]
        if total is not None and total > 0 and st != "unknown":
            clamped = min(max(int(done or 0), 0), int(total))
            parts.append("%d/%d" % (clamped, int(total)))
        if el:
            parts.append(paint_token(el, TokenMuted, self.mode))
        line = ("%s %s" % (mark, "  ".join(parts))).rstrip(" ")
        self.draw([line], log=log)

    def clear(self):
        """Erase the live region and restore cursor visibility."""
        self.close([])

    def close(self, final_lines=None):
        """Finalize the region with optional replacement lines and restore cursor visibility."""
        lines = self._norm_lines(final_lines) if final_lines is not None else None
        self._closed = True     # cw5: a continue that lands during close's own writes hides nothing
        try:
            if lines is None:
                self._restore_cursor_now()
                self._drawn = 0
            elif self._is_redrawing():
                body, rows = self._build_replace(lines, 0, self._current_width())
                frame = SYNC_BEGIN + body + SYNC_END if body else ""
                if self._hidden or self._show_owed:
                    frame += SHOW_CURSOR
                self._write_raw(frame, rows=rows, hidden=False)
            elif lines:
                self._write_raw("\n".join(lines) + "\n")
        finally:
            self._uninstall_signals()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


def name_for_sig(sig):
    for name in ("SIGTSTP", "SIGCONT", "SIGINT", "SIGTERM"):
        if getattr(signal, name, None) == sig:
            return name
    return ""


def _bold_fg_paint(text, token, mode):
    if not text:
        return ""
    attr = bold_fg_escape(mode, token)
    if not attr:
        return text
    return attr + text + RESET


def _split_welcome_cmd(item):
    if isinstance(item, dict):
        step = clean(item.get("step", ""))
        cmd = clean(item.get("command", ""))
        gloss = clean(item.get("gloss", ""))
    elif isinstance(item, (tuple, list)):
        if len(item) >= 3:
            step, cmd, gloss = clean(item[0]), clean(item[1]), clean(item[2])
        elif len(item) == 2:
            step, cmd, gloss = "", clean(item[0]), clean(item[1])
        elif len(item) == 1:
            step, cmd, gloss = "", clean(item[0]), ""
        else:
            return "", "", ""
    else:
        step, cmd, gloss = "", clean(item), ""
    if not step:
        m = re.match(r"^([0-9]+\.\s+)(.+)$", cmd)
        if m:
            step, cmd = m.group(1), m.group(2)
    return step, cmd, gloss


def _split_footer(item):
    if isinstance(item, dict):
        return clean(item.get("label", "")), clean(item.get("command", ""))
    if isinstance(item, (tuple, list)):
        lbl = clean(item[0]) if len(item) > 0 else ""
        cmd = clean(item[1]) if len(item) > 1 else ""
        return lbl, cmd
    return "", clean(item)


def _paint_walk_tokens(text, mode):
    if not mode.color or not text:
        return text
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == " ":
            j = i
            while j < n and text[j] == " ":
                j += 1
            out.append(text[i:j])
            i = j
            continue
        if text[i] == "<":
            end = text.find(">", i)
            if end > i:
                out.append(paint_token(text[i:end + 1], TokenWarn, mode))
                i = end + 1
                continue
        if text[i] == "[":
            end = _matching_bracket(text[i:])
            if end >= 0:
                out.append(_style_bracket_span(text[i:i + end + 1], mode))
                i += end + 1
                continue
        j = i
        while j < n and text[j] != " ":
            j += 1
        out.append(paint_token(text[i:j], TokenAccent, mode))
        i = j
    return "".join(out)


def _matching_bracket(s):
    depth = 0
    for i, ch in enumerate(s):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _style_bracket_span(span, mode):
    if not mode.color:
        return span
    out = []
    i = 0
    n = len(span)
    while i < n:
        ch = span[i]
        if ch in ("[", "]", "|"):
            out.append(paint_token(ch, TokenMuted, mode))
            i += 1
        elif ch == " ":
            j = i
            while j < n and span[j] == " ":
                j += 1
            out.append(span[i:j])
            i = j
        elif ch == "<":
            end = span.find(">", i)
            if end > i:
                out.append(paint_token(span[i:end + 1], TokenMuted, mode))
                i = end + 1
            else:
                out.append(paint_token("<", TokenMuted, mode))
                i += 1
        else:
            j = i
            while j < n and span[j] not in (" ", "[", "]", "|", "<"):
                j += 1
            tok = span[i:j]
            if tok.startswith("-"):
                if "=" in tok:
                    fp, vp = tok.split("=", 1)
                    out.append(paint_token(fp, TokenInfo, mode) + paint_token("=" + vp, TokenMuted, mode))
                else:
                    out.append(paint_token(tok, TokenInfo, mode))
            else:
                out.append(paint_token(tok, TokenMuted, mode))
            i = j
    return "".join(out)


def _style_syntax_tokens(text, mode, tool_name=""):
    if not mode.color or not text:
        return text
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == " ":
            j = i
            while j < n and text[j] == " ":
                j += 1
            out.append(text[i:j])
            i = j
        elif ch == "[":
            end = _matching_bracket(text[i:])
            if end >= 0:
                out.append(_style_bracket_span(text[i:i + end + 1], mode))
                i += end + 1
                continue
            out.append(paint_token("[", TokenMuted, mode))
            i += 1
        elif ch == "<":
            end = text.find(">", i)
            if end > i:
                out.append(paint_token(text[i:end + 1], TokenWarn, mode))
                i = end + 1
                continue
            out.append(paint_token("<", TokenMuted, mode))
            i += 1
        else:
            j = i
            while j < n and text[j] not in (" ", "[", "<"):
                j += 1
            tok = text[i:j]
            if tool_name and tok == tool_name:
                out.append(_bold_fg_paint(tok, TokenAccent, mode))
            elif tok.startswith("-"):
                out.append(paint_token(tok, TokenInfo, mode))
            else:
                out.append(paint_token(tok, TokenMuted, mode))
            i = j
    return "".join(out)


def _style_prose_tokens(text, mode):
    if not mode.color or not text:
        return text
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "`":
            end = text.find("`", i + 1)
            if end > i:
                out.append(paint_token(text[i:end + 1], TokenAccent, mode))
                i = end + 1
                continue
        if ch == "<":
            end = text.find(">", i)
            if end > i + 1 and re.fullmatch(r"[A-Za-z0-9_:/-]{1,32}", text[i + 1:end]):
                out.append(paint_token(text[i:end + 1], TokenMuted, mode))
                i = end + 1
                continue
        if ch in ("-", "$") and (i == 0 or text[i - 1] in (" ", "(", "[")):
            if ch == "$":
                m = re.match(r"^\$[A-Z0-9_]{2,}", text[i:])
                if m:
                    out.append(paint_token(m.group(0), TokenInfo, mode))
                    i += len(m.group(0))
                    continue
            elif text[i:].startswith("--"):
                m = re.match(r"^--[a-z0-9]+(?:-[a-z0-9]+)*", text[i:])
                if m:
                    out.append(paint_token(m.group(0), TokenInfo, mode))
                    i += len(m.group(0))
                    continue
            elif len(text) - i >= 2 and text[i + 1].isalpha() and (i + 2 == n or not text[i + 2].isalnum()):
                out.append(paint_token(text[i:i + 2], TokenInfo, mode))
                i += 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _paint_exit_code(code_str, mode, bold=True):
    tok_map = {"0": TokenOK, "1": TokenBroken, "2": TokenWarn, "3": TokenUnknown}
    tok = tok_map.get(code_str, TokenMuted)
    return _bold_fg_paint(code_str, tok, mode) if bold else paint_token(code_str, tok, mode)


def _header_banner(name, tagline, version, mode, width):
    if tagline:
        left_plain = "%s: %s" % (name, tagline)
        left_styled = paint_token(name, TokenTitle, mode) + paint_token(": " + tagline, TokenMuted, mode)
    else:
        left_plain = name
        left_styled = paint_token(name, TokenTitle, mode)
    lines = []
    if version and measure(left_plain) + 2 + measure(version) <= width:
        gap = width - measure(left_plain) - measure(version)
        lines.append(left_styled + (" " * gap) + paint_token(version, TokenMuted, mode))
    elif measure(left_plain) <= width or not tagline:
        lines.append(left_styled)
    else:
        if version and measure(name) + 3 + measure(version) <= width:
            gap = width - measure(name) - 1 - measure(version)
            lines.append(paint_token(name + ":", TokenTitle, mode) + (" " * gap) + paint_token(version, TokenMuted, mode))
        else:
            lines.append(paint_token(name + ":", TokenTitle, mode))
        for wl in _hang("  ", "  ", tagline, width):
            lead = len(wl) - len(wl.lstrip(" "))
            lines.append((" " * lead) + paint_token(wl.lstrip(" "), TokenMuted, mode))
    lines.append(format_rule(mode, width, ""))
    return lines


def format_welcome(name="", version="", state="waiting", summary="", targets=(),
                   target_suffix="", commands=(), footers=None, mode=None,
                   width=FALLBACK_WIDTH):
    """Format a compact (<=12 line) local-state-aware front-door welcome screen."""
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    w = resolve_width(tty_columns=width)
    g = glyphs_for(m)
    nm = clean(name)
    ver = clean(version)
    summ = clean(summary)
    tgts = [clean(t) for t in (targets or ()) if clean(t)]
    suf = clean(target_suffix)
    cmds = [_split_welcome_cmd(c) for c in (commands or ())]
    if footers is None:
        foot_list = [("Every command", "%s help" % nm)] if nm else []
    else:
        foot_list = [_split_footer(f) for f in footers]

    if m.surface != SURFACE_SCREEN:
        out = []
        head = (" ".join(p for p in (nm, ver) if p)).strip()
        if head:
            out.append(head)
        plain_sum = summ + ", ".join(tgts) + suf
        if plain_sum:
            out.extend(_wrap(plain_sum, w))
        max_col = max([columns(s + c) for s, c, _ in cmds] or [0])
        fits = all((not gl) or (2 + max_col + 3 + columns(gl) <= w) for _, _, gl in cmds)
        for stp, cmd, gl in cmds:
            left = "  " + stp + cmd
            if fits and gl:
                pad = " " * (max_col - columns(stp + cmd) + 3)
                out.append((left + pad + gl).rstrip(" "))
            else:
                out.append(left.rstrip(" "))
        for lbl, cmd in foot_list:
            prefix = (lbl + ": ") if lbl and not lbl.endswith((":", ": ")) else (lbl + " " if lbl.endswith(":") else lbl)
            out.append(((prefix + cmd) if cmd else lbl.rstrip(": ")).rstrip(" "))
        return out

    out = []
    if nm or ver:
        out.extend(_header_banner(nm, "", ver, m, w))

    if summ or tgts:
        st_low = str(state or "waiting").lower()
        if st_low in ("ok", "done", "healthy"):
            mg, mtok = g.light_on, TokenOK
        elif st_low == "unknown":
            mg, mtok = g.unknown, TokenUnknown
        elif st_low in ("fail", "broken", "failed", "refused", "unhealthy"):
            mg, mtok = g.broken, TokenBroken
        elif st_low in ("warn", "degraded", "attention", "drift", "held"):
            mg, mtok = g.attention, TokenWarn
        else:
            mg, mtok = g.progress, TokenMuted
        tokens = []
        for word in summ.split():
            tokens.append((word, word))
        for idx, tgt in enumerate(tgts):
            bt = _bold_fg_paint(tgt, TokenTitle, m)
            if idx < len(tgts) - 1:
                tokens.append((tgt + ",", bt + paint_token(",", TokenMuted, m)))
            else:
                tokens.append((tgt, bt))
        for word in suf.split():
            tokens.append((word, paint_token(word, TokenMuted, m)))
        head_p = paint_token(mg, mtok, m) + " "
        head_cols = columns(mg) + 1
        pad = " " * head_cols
        if not tokens:
            out.append(paint_token(mg, mtok, m))
        else:
            cur_p = head_p + tokens[0][1]
            cur_c = head_cols + columns(tokens[0][0])
            for vis_w, painted_w in tokens[1:]:
                wn = columns(vis_w)
                if cur_c + 1 + wn > w:
                    out.append(cur_p.rstrip(" "))
                    cur_p = pad + painted_w
                    cur_c = head_cols + wn
                else:
                    cur_p += " " + painted_w
                    cur_c += 1 + wn
            out.append(cur_p.rstrip(" "))

    max_col = max([columns(s + c) for s, c, _ in cmds] or [0])
    fits = all((not gl) or (2 + max_col + 3 + columns(gl) <= w) for _, _, gl in cmds)
    for stp, cmd, gl in cmds:
        left = "  " + paint_token(stp, TokenMuted, m) + _paint_walk_tokens(cmd, m)
        if fits and gl:
            pad = " " * (max_col - columns(stp + cmd) + 3)
            out.append((left + pad + paint_token(gl, TokenMuted, m)).rstrip(" "))
        else:
            out.append(left.rstrip(" "))

    foot_lines = []
    for lbl, cmd in foot_list:
        label_str = (lbl + ": ") if lbl and not lbl.endswith((":", ": ")) else (lbl + " " if lbl.endswith(":") else lbl)
        if not cmd:
            foot_lines.append(paint_token(label_str.rstrip(": "), TokenMuted, m))
        elif columns(label_str) + columns(cmd) <= w:
            foot_lines.append(paint_token(label_str, TokenMuted, m) + paint_token(cmd, TokenAccent, m))
        else:
            foot_lines.append(paint_token(label_str.rstrip(" "), TokenMuted, m))
            foot_lines.append("  " + paint_token(cmd, TokenAccent, m))
    if foot_lines:
        if out and len(out) + 1 + len(foot_lines) <= 12:
            out.append("")
        out.extend(foot_lines)
    return out


def _wrap_at_col(lead, words, col, width):
    if not words:
        return [lead.rstrip(" ")]
    lines = []
    cur = lead
    fresh = True
    for word in words.split():
        if fresh:
            cur += word
            fresh = False
        elif measure(cur) + 1 + columns(word) <= width:
            cur += " " + word
        else:
            lines.append(cur.rstrip(" "))
            cur = (" " * col) + word
    lines.append(cur.rstrip(" "))
    return lines


def format_help_index(name="", tagline="", version="", start_title="start here:",
                      start_walk=(), groups_title="groups:", groups=(),
                      command_usage=None, pointers=(), mode=None,
                      width=FALLBACK_WIDTH):
    """Format a scannable Level-1 help index (`<tool> help`)."""
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    w = resolve_width(tty_columns=width)
    nm = clean(name)
    tag = clean(tagline)
    ver = clean(version)
    lines = []
    if nm and tag:
        lines.extend(["%s: %s" % (nm, tag), ""])
    elif nm:
        lines.extend([nm, ""])

    walk = [_split_welcome_cmd(c) for c in (start_walk or ())]
    if start_title or walk:
        if start_title:
            lines.append(clean(start_title))
        walk_col = max([columns(s + c) for s, c, _ in walk] or [0])
        for stp, cmd, gl in walk:
            left = stp + cmd
            if not gl:
                lines.append("  " + left)
            else:
                lead = "  " + left + (" " * (walk_col - columns(left) + 2))
                lines.extend(_wrap_at_col(lead, gl, 2 + walk_col + 2, w))
        lines.append("")

    norm_groups = []
    for item in (groups or ()):
        if isinstance(item, dict):
            norm_groups.append((clean(item.get("name", "")), clean(item.get("summary", ""))))
        else:
            norm_groups.append((clean(item[0]), clean(item[1]) if len(item) > 1 else ""))

    prefix = ("  %s help " % nm) if nm else "  help "
    max_g = max([len("flags")] + [columns(gname) for gname, _ in norm_groups])
    topic_col = columns(prefix) + max_g + 4

    if norm_groups:
        gt = clean(groups_title) or "more, by group:"
        if not gt.endswith(":"):
            gt += ":"
        lines.append(gt)
        name_w = max_g + 4
        for gname, gsum in norm_groups:
            lead = prefix + gname + " " * (name_w - columns(gname))
            lines.extend(_wrap_at_col(lead, gsum, topic_col, w))

    ptr_rows = []
    if command_usage is not None:
        _, ucmd, ugl = _split_welcome_cmd(command_usage)
        if ucmd:
            ptr_rows.append((ucmd, ugl))
    for p in (pointers or ()):
        _, pcmd, pgl = _split_welcome_cmd(p)
        if pcmd:
            ptr_rows.append((pcmd, pgl))
    if ptr_rows:
        if norm_groups:
            lines.append("")
        for pcmd, pgl in ptr_rows:
            ctext = "  " + pcmd
            pad_w = max(topic_col, columns(ctext) + 2)
            lead = ctext + (" " * (pad_w - columns(ctext)))
            if not pgl:
                lines.append(ctext)
            else:
                lines.extend(_wrap_at_col(lead, pgl, pad_w, w))

    if m.surface != SURFACE_SCREEN:
        if m.ascii:
            g = glyphs_for(m)
            return [ln.replace("\u00b7", g.progress) for ln in lines]
        return lines
    return format_help_page(lines, version=ver, tool_name=nm, mode=m, width=w)


def _infer_help_tool_name(raw_lines):
    if len(raw_lines) > 1 and raw_lines[1] == "" and raw_lines[0] and not raw_lines[0].startswith(" "):
        if ": " in raw_lines[0] and not raw_lines[0].startswith("usage: "):
            nm, _ = raw_lines[0].split(": ", 1)
            if re.fullmatch(r"[a-z][a-z0-9-]*", nm):
                return nm
    for ln in raw_lines:
        if ln.startswith("usage: "):
            first = ln[len("usage: "):].split(" ", 1)[0]
            if re.fullmatch(r"[a-z][a-z0-9-]*", first):
                return first
        if ln.startswith("  ") and len(ln) > 2 and ln[2] != " ":
            parts = ln.split()
            if len(parts) >= 3 and parts[1] == "help" and re.fullmatch(r"[a-z][a-z0-9-]*", parts[0]):
                return parts[0]
    return ""


def _split_col_gap(s):
    in_q = False
    i = 0
    while i + 1 < len(s):
        if s[i] == '"':
            in_q = not in_q
        if not in_q and s[i] == " " and s[i + 1] == " ":
            j = i
            while j < len(s) and s[j] == " ":
                j += 1
            if j < len(s):
                return s[:i], s[i:j], s[j:], True
            return "", "", "", False
        i += 1
    return "", "", "", False


def _style_topic_summary(summary, mode):
    if not mode.color:
        return summary
    parts = summary.split(",")
    if len(parts) >= 2 or summary.strip().endswith(","):
        if all((not p.strip()) or re.fullmatch(r"[a-z][a-z0-9-]*", p.strip()) for p in parts):
            out = []
            for idx, p in enumerate(parts):
                out.append(p)
                if idx < len(parts) - 1:
                    out.append(paint_token(",", TokenMuted, mode))
            return "".join(out)
    return paint_token(summary, TokenMuted, mode)


def _stanza_parts(line: str) -> tuple[str, str]:
    """A description starts after a space at display column 20 in unstyled help."""
    width = 0
    for index, char in enumerate(line):
        if width == 20 and line[index - 1] == " " and char not in " [<-(":
            return line[:index], line[index:]
        width += columns(char)
        if width > 20:
            break
    return line, ""


def _style_stanza_head(line, mode, has_verb=True):
    if not mode.color:
        return line
    indent_n = len(line) - len(line.lstrip(" "))
    indent = line[:indent_n]
    rest = line[indent_n:]
    if not rest:
        return line
    parts = [indent]
    if has_verb:
        verb, _, after = rest.partition(" ")
        parts.append(_bold_fg_paint(verb, TokenAccent, mode))
        rest = (" " + after) if after or " " in rest else ""
    pos = 0
    n = len(rest)
    while pos < n:
        ch = rest[pos]
        if ch == " ":
            j = pos
            while j < n and rest[j] == " ":
                j += 1
            parts.append(rest[pos:j])
            pos = j
        elif ch == "[":
            end = _matching_bracket(rest[pos:])
            if end >= 0:
                parts.append(_style_bracket_span(rest[pos:pos + end + 1], mode))
                pos += end + 1
                continue
            parts.append(paint_token("[", TokenMuted, mode))
            pos += 1
        elif ch == "<":
            end = rest.find(">", pos)
            if end > pos:
                parts.append(paint_token(rest[pos:end + 1], TokenMuted, mode))
                pos = end + 1
                continue
            parts.append(paint_token("<", TokenMuted, mode))
            pos += 1
        else:
            j = pos
            while j < n and rest[j] not in (" ", "[", "<"):
                j += 1
            tok = rest[pos:j]
            if tok.startswith("-"):
                parts.append(paint_token(tok, TokenInfo, mode))
            else:
                parts.append(paint_token(tok, TokenMuted, mode))
            pos = j
    return "".join(parts)


def format_help_page(text, version="", tool_name="", mode=None, width=FALLBACK_WIDTH,
                     command_openings=None):
    """Format Level-2/3 help text (`help <group>`, `help flags`, `<verb> --help`, `help all`).

    Returns Plain text untouched (except ASCII middle-dot fallback) on Plain, and tiered
    styled lines on Screen obeying `Visible(Screen) == NO_COLOR` byte-for-byte.
    """
    m = mode if isinstance(mode, Mode) else Mode(surface=SURFACE_PLAIN, color=False)
    w = resolve_width(tty_columns=width)
    if isinstance(text, str):
        raw_lines = [ln.rstrip("\r") for ln in text.splitlines()]
    else:
        raw_lines = [str(ln).rstrip("\r") for ln in text]
    if not raw_lines:
        return []
    g = glyphs_for(m)
    if m.ascii:
        raw_lines = [ln.replace("\u00b7", g.progress) for ln in raw_lines]
    if m.surface != SURFACE_SCREEN:
        return raw_lines

    nm = clean(tool_name) or _infer_help_tool_name(raw_lines)
    ver = clean(version)
    out = []
    section = ""
    in_stanza = False
    topic_col = 0
    prev_trimmed = ""
    openings = tuple(command_openings) if command_openings is not None else DEFAULT_COMMAND_OPENINGS

    for idx, line in enumerate(raw_lines):
        if line == "":
            if section == "usage":
                section = ""
            in_stanza = False
            topic_col = 0
            prev_trimmed = ""
            out.append("")
            continue

        if idx == 0 and len(raw_lines) > 1 and raw_lines[1] == "" and not line.startswith(" "):
            if not line.startswith("usage: ") and ": " in line:
                bname, tagline = line.split(": ", 1)
                if re.fullmatch(r"[a-z][a-z0-9-]*", bname):
                    out.extend(_header_banner(bname, tagline, ver, m, w))
                    prev_trimmed = line
                    continue

        if line.startswith("usage: "):
            section = "usage"
            in_stanza = False
            topic_col = 0
            rest = line[len("usage: "):]
            out.append(paint_token("usage:", TokenTitle, m) + " " + _style_syntax_tokens(rest, m, nm))
            prev_trimmed = line.strip()
            continue

        if section == "usage" and line.startswith(" "):
            indent_n = len(line) - len(line.lstrip(" "))
            trimmed = line[indent_n:]
            if trimmed.startswith(("[", "<", "-")) or (nm and trimmed.startswith(nm + " ")):
                left, gap, right, ok = _split_col_gap(trimmed)
                if ok and not right.startswith(("[", "<", "-")):
                    out.append((" " * indent_n) + _style_syntax_tokens(left, m, nm) + gap + paint_token(right, TokenMuted, m))
                else:
                    out.append((" " * indent_n) + _style_syntax_tokens(trimmed, m, nm))
            else:
                out.append((" " * indent_n) + paint_token(trimmed, TokenMuted, m))
            prev_trimmed = trimmed
            continue

        if not line.startswith(" "):
            in_stanza = False
            topic_col = 0
            if ":" in line:
                head, sub = line.split(":", 1)
                title = head.strip()
                subtitle = sub.strip()
                section = title.lower()
                if subtitle and w >= 2 + measure(title) + 4 + measure(subtitle):
                    lead = paint_token(g.rule * 2, TokenRule, m)
                    mid = paint_token(g.rule * (w - 2 - 1 - measure(title) - 2 - measure(subtitle)), TokenRule, m)
                    out.append(lead + " " + paint_token(title, TokenTitle, m) + " " + mid + " " + paint_token(subtitle, TokenMuted, m))
                else:
                    out.append(format_rule(m, w, title))
                    if subtitle:
                        for wl in _hang("  ", "  ", subtitle, w):
                            lead = len(wl) - len(wl.lstrip(" "))
                            out.append((" " * lead) + paint_token(wl.lstrip(" "), TokenMuted, m))
            else:
                section = ""
                if "--help " in line:
                    pos = line.index("--help") + len("--help")
                    cmd_part, prose_part = line[:pos], line[pos:]
                    out.append(_paint_walk_tokens(cmd_part, m) + paint_token(prose_part, TokenMuted, m))
                elif nm and line.startswith(nm + " "):
                    out.append(_paint_walk_tokens(line, m))
                else:
                    out.append(_style_prose_tokens(line, m))
            prev_trimmed = line.strip()
            continue

        topic_prefix = ("  %s help " % nm) if nm else ""
        if topic_prefix and line.startswith(topic_prefix):
            rest_after = line[len(topic_prefix):]
            topic, _, after_topic = rest_after.partition(" ")
            spaces_n = len(after_topic) - len(after_topic.lstrip(" "))
            if topic and spaces_n >= 1:
                spaces = " " + (" " * spaces_n)
                rhs = after_topic.lstrip(" ")
                col = measure(topic_prefix + topic + spaces)
                topic_col = col
                styled_lead = "  " + paint_token(nm + " help ", TokenAccent, m) + _bold_fg_paint(topic, TokenAccent, m) + spaces
                if measure(line) > w and col + 8 <= w:
                    wrapped = _wrap_at_col(" " * col, rhs, col, w)
                    for wi, wl in enumerate(wrapped):
                        w_rhs = wl.lstrip(" ")
                        if wi == 0:
                            out.append(styled_lead + _style_topic_summary(w_rhs, m))
                        else:
                            out.append((" " * col) + _style_topic_summary(w_rhs, m))
                else:
                    out.append(styled_lead + _style_topic_summary(rhs, m))
                prev_trimmed = line.strip()
                continue

        if topic_col > 0:
            indent_n = len(line) - len(line.lstrip(" "))
            if indent_n == topic_col and line.strip():
                out.append((" " * indent_n) + _style_topic_summary(line.lstrip(" "), m))
                prev_trimmed = line.strip()
                continue
            topic_col = 0

        if nm and not in_stanza and (line.startswith("  " + nm + " ") or line.startswith("    " + nm + " ")):
            indent_n = len(line) - len(line.lstrip(" "))
            trimmed = line[indent_n:]
            left, gap, right, ok = _split_col_gap(trimmed)
            if ok:
                col = indent_n + measure(left + gap)
                styled_left = (" " * indent_n) + _paint_walk_tokens(left, m)
                if measure(line) <= w:
                    out.append(styled_left + gap + paint_token(right, TokenMuted, m))
                elif col + 12 <= w:
                    wrapped = _wrap_at_col(" " * col, right, col, w)
                    for wi, wl in enumerate(wrapped):
                        w_rhs = wl.lstrip(" ")
                        if wi == 0:
                            out.append(styled_left + gap + paint_token(w_rhs, TokenMuted, m))
                        else:
                            out.append((" " * col) + paint_token(w_rhs, TokenMuted, m))
                else:
                    out.append(styled_left)
                    for wl in _hang((" " * indent_n) + "  ", (" " * indent_n) + "  ", right, w):
                        lead = len(wl) - len(wl.lstrip(" "))
                        out.append((" " * lead) + paint_token(wl.lstrip(" "), TokenMuted, m))
                prev_trimmed = trimmed
                continue

        if section == "global" and line.startswith("  ") and len(line) > 2 and line[2] != " ":
            left, gap, right, ok = _split_col_gap(line[2:])
            if ok:
                head_token = left.split(" ", 1)[0]
                if head_token.startswith(("-", "$")):
                    styled_head = _bold_fg_paint(head_token, TokenInfo, m) + left[len(head_token):]
                else:
                    styled_head = _bold_fg_paint(head_token, TokenAccent, m) + left[len(head_token):]
                out.append("  " + styled_head + gap + _style_prose_tokens(right, m))
            else:
                out.append("  " + _bold_fg_paint(line[2:], TokenInfo, m))
            prev_trimmed = line.strip()
            continue

        if section == "exit codes" and line.startswith("  ") and len(line) > 2 and line[2].isdigit():
            code_str, _, after = line[2:].partition(" ")
            spaces_n = len(after) - len(after.lstrip(" "))
            desc = after.lstrip(" ")
            out.append("  " + _paint_exit_code(code_str, m, True) + (" " * (1 + spaces_n)) + _style_prose_tokens(desc, m))
            prev_trimmed = line.strip()
            continue

        if len(line) > 2 and line.startswith("  ") and line[2].isalpha() and line[2].islower():
            in_stanza = True
            head, desc = _stanza_parts(line)
            out.append(_style_stanza_head(head, m, True) + _style_prose_tokens(desc, m))
            prev_trimmed = line.strip()
            continue

        indent_n = len(line) - len(line.lstrip(" "))
        trimmed = line[indent_n:]
        if in_stanza and trimmed.startswith("["):
            out.append(_style_stanza_head(line, m, False))
            prev_trimmed = trimmed
            continue

        if starts_command(trimmed, openings) or (nm and trimmed.startswith(nm + " ") and prev_trimmed.endswith(":")):
            out.append((" " * indent_n) + _paint_walk_tokens(trimmed, m))
            prev_trimmed = trimmed
            continue

        out.append((" " * indent_n) + _style_prose_tokens(trimmed, m))
        prev_trimmed = trimmed

    return out


class _Stream:
    def __init__(self, raw, no_colour, env=None, plain=False, force_color=False,
                 ascii_mode=False, accessible=False, accessible_env=None, tier=None):
        self.raw = raw
        self.env = env if env is not None else {}
        self.gone = raw is None
        try:
            self.tty = raw.isatty()
        except (AttributeError, ValueError, OSError):
            self.tty = False
        self.encoding = getattr(raw, "encoding", None) or ("utf-8" if utf8_locale(self.env) else "ascii")
        try:
            "".join(GLYPH.values()).encode(self.encoding)
            enc_utf8 = True
        except (LookupError, UnicodeEncodeError):
            enc_utf8 = False
        self.mode = choose_mode(
            plain=plain,
            no_color=no_colour,
            force_color=force_color,
            ascii_mode=(ascii_mode or not enc_utf8),
            accessible=accessible,
            stdout_tty=self.tty,
            stdin_tty=False,
            env=self.env,
            accessible_env=accessible_env,
        )
        if tier is not None:
            if tier == ColorNone:
                self.mode = Mode(
                    surface=self.mode.surface,
                    redraw=self.mode.redraw,
                    prompt=self.mode.prompt,
                    color=False,
                    tier=ColorNone,
                    ascii=self.mode.ascii,
                )
            elif tier in PALETTES:
                self.mode = Mode(
                    surface=self.mode.surface,
                    redraw=self.mode.redraw,
                    prompt=self.mode.prompt,
                    color=True,
                    tier=tier,
                    ascii=self.mode.ascii,
                )
        self.colour = self.mode.color
        self.ascii = self.mode.ascii
        self.glyphs = self.tty and enc_utf8 and not self.ascii

    def width(self):
        """Width ladder: explicit integer `40 <= COLUMNS <= 65535` overrides even when not a TTY,
        else terminal size on TTY, else 80."""
        tty_cols = None
        if self.tty:
            try:
                tty_cols = os.get_terminal_size(self.raw.fileno()).columns
            except (AttributeError, ValueError, OSError):
                tty_cols = None
        return resolve_width(self.env.get("COLUMNS", ""), tty_cols)

    def paint(self, text, sgr):
        if not self.colour or not sgr or not text:
            return text
        return "\x1b[%sm%s\x1b[0m" % (sgr, text)

    def paint_token(self, text, token):
        return paint_token(text, token, self.mode)

    def mark(self, status):
        g = glyphs_for(self.mode)
        shown = g.mark(status)
        sgr = state_color_escape(status, self.mode)
        painted = (sgr + shown + RESET) if (self.colour and sgr) else shown
        return shown, painted

    def encode(self, text):
        """The text as this stream's bytes, a character it cannot encode replaced."""
        try:
            return text.encode(self.encoding, "replace")
        except LookupError:
            return text.encode("ascii", "replace")

    def write(self, line):
        self.put(line + "\n")

    def put(self, data, wait=True):
        """A write with no line break of its own (row sc12-picker R1). With `wait`, text written
        as `write` writes it. Without, text or bytes go to the descriptor only as `select` says it
        takes them at once, 512 bytes at a time, and the bytes left are returned (b"" when all
        went), so no write waits on a screen that is stopped or unread (design/23 4a.5)."""
        if self.gone:
            return b""
        if wait:
            try:
                self.raw.write(self.encode(data).decode(self.encoding))
            except LookupError:
                self.raw.write(self.encode(data).decode("ascii"))
            except (AttributeError, ValueError, OSError):
                self.drop()
            return b""
        data = self.encode(data) if isinstance(data, str) else data
        try:
            # Flushing a buffered stream can itself wait on an unread pipe.
            return _write_ready(self.raw.fileno(), data)
        except (AttributeError, ValueError, OSError):
            self.drop()
            return b""

    def flush(self):
        try:
            self.gone or self.raw.flush()
        except (AttributeError, ValueError, OSError):
            self.drop()

    def drop(self):
        """Take nothing more; the stream's descriptor now points at the null device, so the
        interpreter's own flush at exit finds a place for what its buffer still holds."""
        self.gone = True
        try:
            null = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(null, self.raw.fileno())
            finally:
                os.close(null)
        except (AttributeError, ValueError, OSError):
            pass


def _ordered(line):
    """A refusal's line with U+2028, U+2029 and the direction controls (U+202A to U+202E, U+2066
    to U+2069) removed, so a typed word neither starts a line nor reorders one (sc4 review 1 F8)."""
    return re.sub("[\u2028\u2029\u202a-\u202e\u2066-\u2069]", "", line)


def unreadable(path, err=None):  # fallback refusal when no message catalogue is readable
    Term(err=err, messages={}).refusal_card(
        label="catalogue", state="cannot read %s" % clean(path),
        rows=(("changed", "the requested command did not run"), ("next", "reinstall the plugin")),
    )
    return 2


class Term:
    def __init__(self, no_color=False, quiet=False, env=None, out=None, err=None, messages=None,
                 plain=False, force_color=False, ascii_mode=False, accessible=False,
                 accessible_env=None, tier=None):
        env = os.environ if env is None else env
        off = colour_off(env, no_color) and not force_color
        self.out = _Stream(
            out if out is not None else sys.stdout,
            off,
            env,
            plain=plain,
            force_color=force_color,
            ascii_mode=ascii_mode,
            accessible=accessible,
            accessible_env=accessible_env,
            tier=tier,
        )
        self.err = _Stream(
            err if err is not None else sys.stderr,
            off,
            env,
            plain=plain,
            force_color=force_color,
            ascii_mode=ascii_mode,
            accessible=accessible,
            accessible_env=accessible_env,
            tier=tier,
        )
        self.quiet = quiet
        self.messages = messages if messages is not None else catalogue.load()

    def mode(self, err=False):
        return self._stream(err).mode

    def paint_token(self, text, token, err=False):
        return self._stream(err).paint_token(text, token)

    def text(self, mid, **values):
        return catalogue.fill(self.messages[mid], {k: clean(v) for k, v in values.items()})

    def _stream(self, err):
        return self.err if err else self.out

    def line(self, mid, err=False, style=None, **values):
        stream = self._stream(err)
        stream.write(stream.paint(self.text(mid, **values), STYLE_SGR.get(style)))

    def wrapped(self, mid, err=False, style=None, **values):
        """`line`'s text; on a terminal too narrow for it (row sc17-narrow-screens R1), broken at
        its first gap of three spaces where it has one, so a title's name and version stay whole
        on the first line and its words go on the next, else at spaces; a word wider than the
        window stands whole. Off a terminal, or where it fits, the one line of `line`."""
        stream = self._stream(err)
        text = self.text(mid, **values)
        width = stream.width()
        if not stream.tty or columns(text) <= width:
            return self.line(mid, err=err, style=style, **values)
        head, gap, rest = text.partition(GAP + " ")
        parts = [head.rstrip(), rest.strip()] if gap and head.strip() and rest.strip() else [text]
        for part in parts:
            for piece in (_wrap(part, width) if columns(part) > width else [part]):
                stream.write(stream.paint(piece, STYLE_SGR.get(style)))

    def put(self, data, err=True, wait=True):
        """Text with no line break added, on stderr unless told; see `_Stream.put`."""
        return self._stream(err).put(data, wait)

    def blank(self, err=False):
        self._stream(err).write("")

    def table(self, rows, err=False, indent=2, mark_at=0):
        """rows: (status or None, [cell...], after or None); a cell is a str or (str, style).
        The status shows as a column at mark_at. `after` is a line under the row, set at the
        last column's start. Columns are measured and padded by `columns`. Off a terminal one row
        is one line (row sc3-table R9); on one the table is laid out to its width (`_laid`).
        Nothing is cut but a `cut` cell on a terminal (row sc7 R2)."""
        stream = self._stream(err)
        for line in self.table_lines(rows, err=err, indent=indent, mark_at=mark_at):
            stream.write(line)

    def table_lines(self, rows, err=False, indent=2, mark_at=0):
        """Yield the lines table would print, with the same styles and width, without writing."""
        stream = self._stream(err)
        if not rows:
            return
        marked = any(r[0] for r in rows)
        grid = []
        for status, cells, after in rows:
            cells = [(clean(c[0]), c[1]) if isinstance(c, tuple) else (clean(c), None) for c in cells]
            if marked:
                shown, painted = stream.mark(status) if status else ("", "")
                cells.insert(mark_at, (shown, painted))
            grid.append((cells, clean(after) if after else after))
        ncols = max(len(cells) for cells, _ in grid)
        widths = [max((columns(cells[i][0]) for cells, _ in grid if i < len(cells)), default=0)
                  for i in range(ncols)]
        if stream.tty and stream.mode.surface == SURFACE_SCREEN:
            yield from self._laid(stream, grid, widths, indent, marked, mark_at)
            return
        for cells, after in grid:  # off a terminal one row is one line (R9)
            shown = " " * indent
            for i, (text, style) in enumerate(cells):
                is_mark = marked and i == mark_at  # its style slot holds the painted mark
                painted = style if is_mark else stream.paint(text, STYLE_SGR.get(style))
                pad = "" if i == len(cells) - 1 else " " * (widths[i] - columns(text)) + GAP
                shown += painted + pad
            yield shown.rstrip(" ")
            if after:
                start = indent + sum(w + len(GAP) for w in widths[:len(cells) - 1])
                yield " " * start + stream.paint(after, STYLE_SGR["hint"])

    def _laid(self, stream, grid, widths, indent, marked, mark_at):
        """A table on a terminal of width W (row sc3-table R3 to R8): each column but a row's last
        is as wide as its widest cell and at most a third of W; the last takes what is left. A
        plain cell or a name too wide for its column wraps at spaces inside it, the other cells
        staying on the row's first line. A path that does not fit its column and is not the row's
        last stays whole at its column's start, unpadded, and each cell after it goes under the
        row at its indent plus 4, dim, wrapped to W (review 1 F1); a last path, or an `after`
        line, that does not fit goes whole there, but an `after` of a label and a command, which
        breaks after the label's `: ` (row sc17-narrow-screens R5); a last cell with under 24
        columns left, or with
        a word longer than its room, goes there too and wraps to W. Each line of a cell is
        painted on its own; nothing is cut but a `cut` cell, which ends at its room with `…`
        (row sc7 R2)."""
        width = stream.width()
        ellipsis = "..." if stream.ascii else "\u2026"
        widths = [min(w, width // 3) for w in widths]
        fixed = " " * (indent + 4)
        starts = [indent]
        for w in widths:
            starts.append(starts[-1] + w + len(GAP))
        dim = STYLE_SGR["hint"]
        for cells, after in grid:
            blocks, under, rest = [], [], False
            at = indent  # where the next cell starts on the row's first line, as laid
            for i, (text, style) in enumerate(cells):
                last = i == len(cells) - 1
                room = width - starts[i] if last else widths[i]
                if style == "cut" and last:  # from where the row's text really ends (sc7 F2)
                    room = width - at
                if rest and not (marked and i == mark_at):  # after a path that kept its place
                    blocks.append([""])
                    if style == "cut":
                        under.append(_cut_to(text, width - len(fixed), ellipsis))
                    else:
                        under.extend(_wrap(text, width - len(fixed)) if text.strip() else [])
                elif marked and i == mark_at or columns(text) <= room:
                    blocks.append([text])
                elif style == "path" and not last:  # it keeps the first line (review 1 F1)
                    blocks.append([text])
                    rest = True
                elif style == "path":
                    blocks.append([""])
                    under.append(text)
                elif style == "cut" and last and i and room < LAST_ROOM:  # under its row, cut there
                    blocks.append([""])
                    under.append(_cut_to(text, width - len(fixed), ellipsis))
                elif style == "cut":  # it ends at its room (row sc7 R2)
                    blocks.append([fit(text, room, ellipsis)])
                elif last and i and (room < LAST_ROOM or max(map(columns, text.split()), default=0) > room):
                    blocks.append([""])
                    under.extend(_wrap(text, width - len(fixed)))
                else:
                    blocks.append(_wrap(text, room))
                at += max(widths[i], columns(blocks[i][0])) + len(GAP)
            for k in range(max(len(b) for b in blocks)):
                shown = " " * indent
                for i, (text, style) in enumerate(cells):
                    piece = blocks[i][k] if k < len(blocks[i]) else ""
                    if marked and i == mark_at:  # the mark keeps its place on the first line (R8)
                        piece, painted = (text, style) if k == 0 else ("", "")
                    else:
                        painted = stream.paint(piece, STYLE_SGR.get(style))
                    pad = "" if i == len(cells) - 1 else " " * (widths[i] - columns(piece)) + GAP
                    shown += painted + pad
                yield shown.rstrip(" ")
            for line in under:
                yield fixed + stream.paint(line, dim)
            if after:
                start = starts[len(cells) - 1]
                lead = " " * start if start + columns(after) <= width else fixed
                label, colon, rest = after.partition(": ")
                if len(lead) + columns(after) > width and colon and label.strip() and rest.strip():
                    # a label and its command that fit at neither: the label keeps its line, the
                    # command, whole, goes under it at the lead (row sc17-narrow-screens R5)
                    yield lead + stream.paint(label + ":", dim)
                    yield fixed + stream.paint(rest.strip(), dim)
                else:
                    yield lead + stream.paint(after, dim)

    def grid(self, status, label, rows, err=False):
        """One part of a status screen (packet su2-screen R4): the mark, or its blank when the
        status is None, two spaces, the label bold and padded to 8, two spaces, then each row at
        the text's column. A row is (text or [cell...], style, whole); a row of cells pads each
        cell but the last to the widest of its column among the part's rows, two spaces apart.
        On a terminal no cell but the last takes more than a third of the width: a longer one
        ends at it with an ellipsis, so one row's long cell never pushes another row's last cell
        off; a row past the width ends at it with an ellipsis, unless it is whole. A width is in
        screen columns (`columns`). No row ends in a space."""
        stream = self._stream(err)
        rows = rows or [("", None, False)]
        if stream.ascii:
            ellipsis = "..."
        else:
            try:
                ellipsis = "\u2026"
                ellipsis.encode(stream.encoding)
            except (LookupError, UnicodeEncodeError):
                ellipsis = "..."
        third = stream.width() // 3
        widths, laid = {}, []
        for cells, style, whole in rows:
            if isinstance(cells, (list, tuple)):
                cells = [clean(c) for c in cells]
                if stream.tty and not whole:
                    cells = [fit(c, third, ellipsis) if columns(c) > third else c for c in cells[:-1]] + cells[-1:]
                for i, cell in enumerate(cells[:-1]):
                    widths[i] = max(widths.get(i, 0), columns(cell))
            laid.append((cells, style, whole))
        lead = 1 if stream.tty else 4
        label = clean(label)
        for n, (cells, style, whole) in enumerate(laid):
            if isinstance(cells, list):
                line = "".join(c + " " * (widths[i] - columns(c)) + GAP for i, c in enumerate(cells[:-1]))
                line += cells[-1] if cells else ""
            else:
                line = clean(cells)
            line = line.rstrip(" ")
            plain = " " * (lead + len(GAP) + 8 + len(GAP))
            head = plain
            if n == 0:
                shown, painted = stream.mark(status) if status else ("", "")
                head = (painted + " " * max(0, lead - len(shown)) + GAP
                        + stream.paint(label, STYLE_SGR["name"]) + " " * max(0, 8 - columns(label)) + GAP)
            room = stream.width() - len(plain)
            if stream.tty and not whole and columns(line) > room:
                line = fit(line, room, ellipsis)
            shown = head + stream.paint(line, STYLE_SGR.get(style))
            stream.write(shown if line else shown.rstrip(" "))

    def reading(self, header="", grade="healthy", rows=(), need=None, unknown=None, passed=None,
                say="", under=(), tail=(), more="", at="", all_rows=False, elapsed="",
                bare=False, err=False, command_openings=None):
        """Render a quiet-by-default Reading screen (grade light, counts, findings, fixes)."""
        stream = self._stream(err)
        width = stream.width()
        lines = format_reading(
            header=header,
            grade=grade,
            rows=rows,
            need=need,
            unknown=unknown,
            passed=passed,
            say=say,
            under=under,
            tail=tail,
            more=more,
            at=at,
            all_rows=all_rows,
            elapsed=elapsed,
            bare=bare,
            mode=stream.mode,
            width=width,
            command_openings=command_openings,
        )
        for ln in lines:
            stream.write(_ordered(ln))

    def empty_section(self, title, start_cmd="", guide_url="", count_note="", err=False):
        """Render an empty capability section (`none yet`, `start`, `guide`)."""
        stream = self._stream(err)
        for ln in format_empty_section(
            title=title,
            start_cmd=start_cmd,
            guide_url=guide_url,
            count_note=count_note,
            mode=stream.mode,
        ):
            stream.write(_ordered(ln))

    def refusal_card(self, label="server", state="", thing="", chosen=False, state_wraps=False,
                     why="", rows=(), fix="", next_="", next_command=False, then=(),
                     ways=(), at="", log="", err=True, command_openings=None):
        """Render a copy-safe left-rail refusal card on Screen, or plain lines off-TTY."""
        if err:
            self.out.flush()
        stream = self._stream(err)
        width = stream.width() if (stream.tty and stream.mode.surface == SURFACE_SCREEN) else 0
        lines = format_refusal_card(
            label=label,
            state=state,
            thing=thing,
            chosen=chosen,
            state_wraps=state_wraps,
            why=why,
            rows=rows,
            fix=fix,
            next_=next_,
            next_command=next_command,
            then=then,
            ways=ways,
            at=at,
            log=log,
            mode=stream.mode,
            width=width,
            command_openings=command_openings,
        )
        for ln in lines:
            stream.write(_ordered(ln))

    def hint(self, mid, values=None, **more):
        values = dict(values or {}, **more)
        if not self.quiet:
            self.flush()  # the answer first, where both streams share one pipe
            stream = self.err  # a message that starts `next:` has no mark before it (row sc4 R1)
            text = self.text(mid, **values)
            lead = ""
            if not text.startswith("next:"):  # its mark on a terminal, `next:` off one (review 1 F7)
                lead = stream.mark("note")[1] + GAP if stream.tty else "next: "
            stream.write(lead + stream.paint(text, STYLE_SGR["hint"]))

    def error(self, mid, next_=None, whole=None, **values):
        """A refusal: the cause behind the fail mark, wrapped under itself on a terminal too narrow
        for it; `whole`, where given, alone on the next line
        at LEAD, never cut (an address, row sc17-narrow-screens R6); then, where one mends it,
        `next: ` and the command to paste, with no mark (row sc4 R1); no line holds a line or
        direction control (sc4 review 1 F8). What stdout holds goes first, where both streams
        share one pipe (row ic1-close R4)."""
        self.out.flush()
        stream = self.err
        shown, painted = stream.mark("fail")
        text = _ordered(self.text(mid, **values))
        room = stream.width() - columns(shown + GAP)
        if stream.tty and columns(text) > room:  # it wraps under itself (row sc17 R6)
            text = ("\n" + " " * columns(shown + GAP)).join(_wrap(text, room))
        stream.write(_ordered(painted + GAP) + text)
        if whole:
            stream.write(_ordered(" " * LEAD + clean(whole)))
        if next_:  # a value of the cause's own may be called `command`
            stream.write(_ordered(self.text("err.next", command=next_)))

    def marked(self, text, spans, sgr="7"):
        """One line on stdout as it is, each (start, end) of `spans` painted on a terminal; off
        one, or with colour off, the text alone (the issue's draft, packet rp6-verb R4)."""
        stream = self.out
        if CONTROL.search(text):
            text, spans = clean(text), []
        shown, at = "", 0
        for a, b in sorted(spans):
            if a < at:
                continue
            shown += text[at:a] + stream.paint(text[a:b], sgr)
            at = b
        stream.write(shown + text[at:])

    def verbatim(self, text):
        """Text on stdout as the caller made it, a line break after it: a shell script, or the
        completion callback's `name<TAB>summary` lines, each part cleaned by the caller (row
        ak12-polish R5)."""
        self.out.write(text)

    def json(self, obj):
        self.out.write(json.dumps(_cleaned(obj), ensure_ascii=False, sort_keys=False))

    def welcome(self, name="", version="", state="waiting", summary="", targets=(),
                target_suffix="", commands=(), footers=None, err=True):
        """Render a compact local-state welcome screen (defaults to stderr for exit 2)."""
        stream = self._stream(err)
        lines = format_welcome(
            name=name,
            version=version,
            state=state,
            summary=summary,
            targets=targets,
            target_suffix=target_suffix,
            commands=commands,
            footers=footers,
            mode=stream.mode,
            width=stream.width(),
        )
        for ln in lines:
            stream.write(_ordered(ln))

    def help_index(self, name="", tagline="", version="", start_title="start here:",
                   start_walk=(), groups_title="groups:", groups=(),
                   command_usage=None, pointers=(), err=False):
        """Render a scannable Level-1 help index on stdout."""
        stream = self._stream(err)
        lines = format_help_index(
            name=name,
            tagline=tagline,
            version=version,
            start_title=start_title,
            start_walk=start_walk,
            groups_title=groups_title,
            groups=groups,
            command_usage=command_usage,
            pointers=pointers,
            mode=stream.mode,
            width=stream.width(),
        )
        for ln in lines:
            stream.write(_ordered(ln))

    def help_page(self, text, version="", tool_name="", err=False, command_openings=None):
        """Render a Level-2/3 help page on stdout."""
        stream = self._stream(err)
        lines = format_help_page(
            text=text,
            version=version,
            tool_name=tool_name,
            mode=stream.mode,
            width=stream.width(),
            command_openings=command_openings,
        )
        for ln in lines:
            stream.write(_ordered(ln))

    def flush(self):
        for stream in (self.out, self.err):
            stream.flush()


def append(path, text):
    """The one file this package appends to, setup's journal (packet ak3-setup R9)."""
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(text)


def keep(path, data, mode=0o600):
    """A file of the issue's drafts written whole, by a rename beside it, so a reader sees the old
    bytes or the new ones (packet rp6-verb R4, R5); a link at the temporary name is not followed."""
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, ".%s.%d.tmp" % (name, os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
