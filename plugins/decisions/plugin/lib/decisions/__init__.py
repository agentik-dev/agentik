"""decisions: six verbs over one sectioned DECISIONS.md per repo, plus doctor, backlog and analyze.

The package parser reads ledgers. questions.parse reads questions.
"""

from .common import (
    Refusal, bounded, bounded_err, git_top, read_text, write_text, commit_texts, held,
    keeps_crlf, disk_text, on_disk, records_of, records_answer, records_repo, records_reset,
    records_prime, git_memo, read_only, today, ledger_top, RECORDS_KEY, GIT_TIMEOUT, VERSION,
)
from .ledger import (
    Entry, Area, Ledger, parse, load, locate, where, in_the_way, display, check_entry, lint,
    repeats, sentences, dropped, unclosed, final_parenthetical, format_of, format_guard,
    FormatRefusal, READ_FORMAT, bold_title, NAME, IN_FORCE, is_every, is_tree, ordered,
    TITLES, PROPOSED, SUPERSEDED, EVERY_SESSION, TREE_SESSION, IN_FORCE_CAP, LEGACY,
)
from .lookup import (
    cmd_show, cmd_find, excerpt, title_line, pick_area, area_keys, legacy_areas, legacy_blocks,
)
from .ask import (
    cmd_new, question, insert_question, insert_proposed, next_number, parse_options,
    option_lines, QUESTIONS, FRESH, PARTS, LOCK, NEW_WAIT,
)
from .render import (
    cmd_render, block, apply, tilde, is_ledger, block_bytes, growth, tail_note, tree_file,
    list_gate, gate_said, holds_markers, invited, hand_said, companion_agents, seed_agents_text,
    same_file, hard_names, link_again, BEGIN, END, TARGET, AGENTS_TARGET, GATES,
)
from .answer import cmd_answer, insert_entry, amend_entry, drop_line, move_entry
from .speak import (
    CONTRACT, RENDER, RENDER_WALL, HELPER_MAX_DEPTH, respeak_root, respeak_source, read_sources,
    helper_depth, repo_config, render_text,
)
from .selector import cmd_ask, payload, question_of, question_of_agy, kept, PER_CALL
from .doctor import (
    cmd_doctor, run_checks, read_provider, session_state, in_range, first_path, MARKETPLACE,
    PLUGIN, TOOL, OLD_MARKETPLACE, OLD_PLUGIN, SESSION_STATE, PROVIDER_RANGE, PATH_LINE, remedy,
)
from .backlog import cmd_backlog, nice_items, build_order, placement
from .analyze import cmd_analyze, ANALYSES, path_class, percent, churn, block_at
from .cli import build_parser, main, alias_note, VERBS, ALIAS, NOTE, DETAIL, EXITS, GROUPS

__all__ = [
    "Refusal", "bounded", "bounded_err", "git_top", "read_text", "write_text", "commit_texts",
    "held", "keeps_crlf", "disk_text", "on_disk", "records_of", "records_answer", "records_repo",
    "records_reset", "records_prime", "git_memo", "read_only", "today", "ledger_top",
    "RECORDS_KEY", "GIT_TIMEOUT", "VERSION",
    "Entry", "Area", "Ledger", "parse", "load", "locate", "where", "in_the_way", "display",
    "check_entry", "lint", "repeats", "sentences", "dropped", "unclosed", "final_parenthetical",
    "format_of", "format_guard", "FormatRefusal", "READ_FORMAT", "bold_title", "NAME", "IN_FORCE",
    "is_every", "is_tree", "ordered", "TITLES", "PROPOSED", "SUPERSEDED", "EVERY_SESSION",
    "TREE_SESSION", "IN_FORCE_CAP", "LEGACY",
    "cmd_show", "cmd_find", "excerpt", "title_line", "pick_area", "area_keys", "legacy_areas",
    "legacy_blocks", "cmd_new", "question", "insert_question", "insert_proposed", "next_number",
    "parse_options", "option_lines", "QUESTIONS", "FRESH", "PARTS", "LOCK", "NEW_WAIT",
    "cmd_render", "block", "apply", "tilde", "is_ledger", "block_bytes", "growth", "tail_note",
    "tree_file", "list_gate", "gate_said", "holds_markers", "invited", "hand_said",
    "companion_agents", "seed_agents_text", "same_file", "hard_names", "link_again",
    "BEGIN", "END", "TARGET", "AGENTS_TARGET", "GATES",
    "cmd_answer", "insert_entry", "amend_entry", "drop_line", "move_entry",
    "CONTRACT", "RENDER", "RENDER_WALL", "HELPER_MAX_DEPTH", "respeak_root", "respeak_source",
    "read_sources", "helper_depth", "repo_config", "render_text", "cmd_ask", "payload",
    "question_of", "question_of_agy", "kept", "PER_CALL",
    "cmd_doctor", "run_checks", "read_provider", "session_state", "in_range", "first_path",
    "MARKETPLACE", "PLUGIN", "TOOL", "OLD_MARKETPLACE", "OLD_PLUGIN", "SESSION_STATE",
    "PROVIDER_RANGE", "PATH_LINE", "remedy", "cmd_backlog", "nice_items", "build_order",
    "placement", "cmd_analyze", "ANALYSES", "path_class", "percent", "churn", "block_at",
    "build_parser", "main", "alias_note", "VERBS", "ALIAS", "NOTE", "DETAIL", "EXITS", "GROUPS",
]
