"""g9: which guards hold in a folder, what arms each, and what each refused (design/20 §3 item 14).

`read(folder, env, sid)` is `agentik session guard --json`'s object, `lines` its plain form, and
`titled` what the doctor's `guard` row adds. The rows come from `lineguard.RULES`, and `top_of` and
`arming` answer as they answer the hook. Nothing here writes, starts a process or judges a line.
"""

from __future__ import annotations

from . import instructionguard, lineguard, resolver
from .lines import _clean


def _standing(name: str, cell: str, top, env) -> tuple:
    """R4: (armed, what `arming` gave for a title or None) for a rule of the table, as the judge
    would have it where the shell stands; `top` is the folder's checkout or None."""
    if cell == lineguard.PRODUCT:
        return top is not None or name not in lineguard._GIT_RULES, None
    got = None if top is None else lineguard.arming(cell, top, env)
    return got is not None, got


def read(folder: str, env, sid) -> dict:
    """R2 and R3: the object less its envelope. `sid` is this session's id; None, or an id off
    the log's own pattern (R6), is no session, and no path is made from it."""
    if not (isinstance(sid, str) and instructionguard._SID.match(sid)):
        sid = None
    refused, errors, changed = {}, None, None
    if sid is not None:
        refused, errors, changed = instructionguard.refusals(
            resolver.session_dir(resolver.state_dir(env), sid))

    def count(name):
        return None if sid is None else refused.get(name, 0)

    top, rows = lineguard.top_of(folder, {}), []
    for name, cell, *_ in lineguard.RULES:
        product = cell == lineguard.PRODUCT
        armed, got = _standing(name, cell, top, env)
        file, entry, line = got or (None, None, None)
        rows.append({"name": name, "by": "product" if product else "title",
                     "title": None if product else cell, "armed": armed, "file": file,
                     "entry": entry, "line": line,
                     "helpers_only": name in lineguard._HELPER_RULES, "refusals": count(name)})
    gated = instructionguard.count_here(env, folder)
    rows.append({"name": instructionguard.LIST, "by": "list", "title": None, "armed": gated > 0,
                 "file": None, "entry": None, "line": None, "helpers_only": False,
                 "refusals": count(instructionguard.LIST), "gated": gated})
    return {"folder": folder, "checkout": top, "session": sid, "guards": rows,
            "errors": errors, "changed": changed}


def _by(g: dict) -> str:
    if g["by"] == "list":
        return f"{g['gated']} gated here"
    if g["by"] == "product":
        return "product" if g["armed"] else "product (no checkout here)"
    if g["armed"]:
        return f"entry {g['entry']} of {g['file']}, line {g['line']}"
    return f"no line here arms it (title `{g['title']}`)"


def lines(d: dict) -> list:
    """R7: one line a guard, through `lines._clean`, so no path or title breaks or colours one."""
    out = []
    for g in d["guards"]:
        text = f"{g['name']}: {'armed' if g['armed'] else 'not armed'}, {_by(g)}"
        if g["helpers_only"]:
            text += " (a helper's calls alone)"
        if g["refusals"] is not None:
            text += f"; refusals: {g['refusals']}"
        out.append(_clean(text))
    return out


def titled(folder: str, env) -> list:
    """R9: each titled guard of the table and what arms it for `folder`, in the table's order."""
    top, out = lineguard.top_of(folder, {}), []
    for name, cell, *_ in lineguard.RULES:
        if cell == lineguard.PRODUCT:
            continue
        got = _standing(name, cell, top, env)[1]
        by = f"entry {got[1]} of {got[0]}, line {got[2]}" if got else "no line here arms it"
        out.append(_clean(f"{name}: {by}"))
    return out
