"""Tests for the Cross-Project CLI Style Guide primitives:
- 4-tier color palette, 6 sealed marks + light + structural connectors, and Mode matrix in `agentik_term`
- Shared cross-language parity vectors in `tests/surface-vectors.json`
- Quiet-by-default `reading(...)`, `empty_section(...)`, and copy-safe `refusal_card(...)`
- Universal stdlib `scripts/screenlines` + `templates/screen.yaml` under `/usr/bin/python3 -I`
- Opt-in `scripts/sync` placement of `scripts/screenlines` and `scripts/screen.yaml`
"""
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_term import term  # noqa: E402

SCREENLINES = ROOT / "scripts" / "screenlines"
CORPUS = ROOT / "templates" / "screen.yaml"
VECTORS_PATH = ROOT / "tests" / "surface-vectors.json"
STYLE_GUIDE = ROOT / "docs" / "CLI-STYLE-GUIDE.md"
SYNC = ROOT / "scripts" / "sync"


class FakeStream(io.StringIO):
    def __init__(self, tty=True, encoding="utf-8"):
        super().__init__()
        self._tty = tty
        self._enc = encoding

    def isatty(self):
        return self._tty

    @property
    def encoding(self):
        return self._enc


class SurfaceVectorsAndTermTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))

    def test_shared_boolean_spellings(self):
        for value, expected in self.vectors["boolean_flags"].items():
            with self.subTest(value=value):
                flags, rest = term.parse_global_flags(["--ascii=" + value, "--", "--plain"])
                self.assertIs(flags["ascii_mode"], expected)
                self.assertEqual(rest, ["--", "--plain"])

    def test_oversized_columns_never_require_a_large_integer(self):
        self.assertEqual(term.resolve_width("9" * 5000, 72), 72)

    def test_ascii_reading_counts_at_narrow_width(self):
        for surface in (term.SURFACE_PLAIN, term.SURFACE_SCREEN):
            with self.subTest(surface=surface):
                lines = term.format_reading(mode=term.Mode(surface=surface, ascii=True, color=False),
                                            width=40, need=1, unknown=1, passed=5)
                self.assertTrue(lines[0].isascii())
                self.assertIn("1 check needs you . 1 unknown . 5 pass", lines[0])

    def test_reading_supplementary_lines_are_clean(self):
        for key in ("under", "tail"):
            with self.subTest(key=key):
                lines = term.format_reading(**{key: ["  a\x1b[31m\nb\x07\u202e "]})
                self.assertEqual(lines[-1], "  a b")

    def test_stanza_description_begins_at_display_column_twenty(self):
        mode = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.Color16)
        for command in ("  run 界", "  run e\u0301"):
            with self.subTest(command=command):
                line = command + " " * (20 - term.measure(command)) + "read the page"
                rendered, = term.format_help_page(line, mode=mode, tool_name="tool")
                self.assertEqual(term.visible(rendered), line)
                self.assertTrue(rendered.endswith("read the page"), rendered)

    def test_wide_help_topics_align(self):
        lines = term.format_help_index(name="tool", groups=[("wide界", "first"), ("short", "second")])
        columns = [term.measure(line.split(word)[0]) for word in ("first", "second")
                   for line in lines if line.endswith(word)]
        self.assertEqual(columns, [22, 22])

    def test_standalone_screenlines_strips_the_same_sequences(self):
        pattern = runpy.run_path(str(SCREENLINES))["ESCAPE"]
        for text in ("\x1b[31mx\x1b[0m", "\x1b]2;header\x07x", "\x9b2Kx", "x\x1b["):
            self.assertEqual(pattern.sub("", text), term.visible(text))

    def test_width_ladder_vectors(self):
        for case in self.vectors["width_ladder"]:
            got = term.resolve_width(case["columns_env"], case["tty_columns"])
            self.assertEqual(got, case["want"], case)

    def test_color_tier_vectors(self):
        for case in self.vectors["color_tiers"]:
            got = term.detect_color_tier(case["colorterm"], case["term"])
            self.assertEqual(got, case["want"], case)

    def test_choose_mode_vectors_and_conflict_refusal(self):
        for case in self.vectors["choose_mode"]:
            got = term.choose_mode(
                stdout_tty=case["stdout_tty"],
                stdin_tty=case["stdin_tty"],
                env=case["env"],
                accessible_env=case.get("accessible_env"),
                **case["flags"],
            )
            self.assertEqual(got.as_dict(), case["want"], case["name"])

        with self.assertRaises(ValueError):
            term.choose_mode(plain=True, json_mode=True, stdout_tty=True)

    def test_measure_columns_vectors(self):
        for case in self.vectors["measure_columns"]:
            self.assertEqual(term.measure(case["input"]), case["want"], case)

    def test_sealed_glyph_marks_and_lights(self):
        for state, want in self.vectors["glyph_marks"]["utf8"].items():
            self.assertEqual(term.GLYPHS_UTF8.mark(state), want, state)
        for state, want in self.vectors["glyph_marks"]["ascii"].items():
            self.assertEqual(term.GLYPHS_ASCII.mark(state), want, state)

        self.assertEqual(term.GLYPHS_UTF8.light("healthy", term.Color16), ("\u25cf", "\x1b[32m"))
        self.assertEqual(term.GLYPHS_UTF8.light("degraded", term.Color16), ("\u25cf", "\x1b[33m"))
        self.assertEqual(term.GLYPHS_UTF8.light("unhealthy", term.Color16), ("\u25cf", "\x1b[31m"))
        self.assertEqual(term.GLYPHS_UTF8.light("unknown", term.Color16), ("\u25cb", "\x1b[2m"))
        self.assertEqual(term.GLYPHS_ASCII.light("healthy", term.ColorNone), ("*", ""))
        self.assertEqual(term.GLYPHS_ASCII.light("unknown", term.ColorNone), ("o", ""))

    def test_semantic_palette_tokens_and_distinct_unknown(self):
        for tier, expected_map in self.vectors["palette_tokens"].items():
            pal = term.palette_for(tier)
            self.assertEqual(pal, expected_map, tier)
            if tier != term.ColorNone:
                # Unknown must never share OK green or Warn amber.
                self.assertNotEqual(pal[term.TokenUnknown], pal[term.TokenOK], tier)
                self.assertNotEqual(pal[term.TokenUnknown], pal[term.TokenWarn], tier)
                self.assertNotEqual(pal[term.TokenUnknown], pal[term.TokenBroken], tier)

    def test_reading_vectors_and_color_carries_no_fact(self):
        rv = self.vectors["reading"]
        inp = dict(rv["input"])
        width = inp.pop("width")

        m_no_color = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone, ascii=False)
        got_screen = term.format_reading(mode=m_no_color, width=width, **inp)
        self.assertEqual(got_screen, rv["screen_no_color"])

        m_plain = term.Mode(surface=term.SURFACE_PLAIN, color=False, tier=term.ColorNone, ascii=False)
        got_plain = term.format_reading(mode=m_plain, width=width, **inp)
        self.assertEqual(got_plain, rv["plain"])
        for ln in got_plain:
            self.assertNotIn("\x1b", ln)

        # Color carries zero exclusive facts across ColorTrue, Color256, and Color16.
        for tier in (term.ColorTrue, term.Color256, term.Color16):
            m_col = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=tier, ascii=False)
            colored = term.format_reading(mode=m_col, width=width, **inp)
            self.assertTrue(any("\x1b[" in ln for ln in colored), tier)
            stripped = [term.visible(ln) for ln in colored]
            self.assertEqual(stripped, rv["screen_no_color"], tier)

        # `--all` reveals passing rows that are folded by default.
        all_lines = term.format_reading(mode=m_no_color, width=width, all_rows=True, **inp)
        self.assertTrue(any("auth-api" in ln for ln in all_lines))

    def test_empty_section_scaffolding(self):
        m = term.Mode(surface=term.SURFACE_SCREEN, color=False)
        lines = term.format_empty_section(
            "services",
            start_cmd="nodectl catalog",
            guide_url="https://example.org/docs/deploy",
            count_note="8 in catalog",
            mode=m,
        )
        self.assertEqual(
            lines,
            [
                "\u00b7 services    none yet   8 in catalog",
                "    start     nodectl catalog",
                "    guide     https://example.org/docs/deploy",
            ],
        )

    def test_refusal_card_copy_safety_and_degraded_parity(self):
        cv = self.vectors["refusal_card"]
        inp = dict(cv["input"])
        width = inp.pop("width")

        m_no_color = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone, ascii=False)
        got_card = term.format_refusal_card(mode=m_no_color, width=width, **inp)
        self.assertEqual(got_card, cv["screen_no_color"])

        m_ascii = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone, ascii=True)
        got_ascii = term.format_refusal_card(mode=m_ascii, width=width, **inp)
        self.assertEqual(got_ascii, cv["screen_ascii"])

        m_plain = term.Mode(surface=term.SURFACE_PLAIN, color=False, tier=term.ColorNone, ascii=False)
        got_plain = term.format_refusal_card(mode=m_plain, width=0, **inp)
        self.assertEqual(got_plain, cv["plain"])

        # Copy-safety invariant: runnable commands sit on standalone 4-space indented lines
        # with zero left rail and zero right border across every color tier.
        for tier in (term.ColorTrue, term.Color256, term.Color16):
            m_col = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=tier, ascii=False)
            colored = term.format_refusal_card(mode=m_col, width=width, **inp)
            self.assertEqual([term.visible(ln) for ln in colored], cv["screen_no_color"], tier)
            self.assertIn("    nodectl --context prod-east logs auth-api -n 100", colored)
            self.assertIn("    nodectl --context prod-east restart auth-api", colored)

    def test_term_stream_methods_tty_vs_pipe_and_ascii_fallback(self):
        out_tty = FakeStream(tty=True)
        err_tty = FakeStream(tty=True)
        writer = term.Term(
            env={"COLORTERM": "truecolor", "TERM": "xterm-256color", "COLUMNS": "80"},
            out=out_tty,
            err=err_tty,
            messages={"err.next": "next: {command}", "demo.msg": "ready: {name}"},
        )
        self.assertEqual(writer.mode().tier, term.ColorTrue)
        writer.reading(
            header="nodectl status",
            grade="healthy",
            passed=12,
            elapsed="0.1s",
            rows=[("ok", "api", "ready")],
        )
        writer.empty_section("backups", start_cmd="nodectl backup init")
        writer.refusal_card(
            label="token",
            state="expired",
            fix="nodectl auth login",
        )
        rendered_out = term.visible(out_tty.getvalue())
        rendered_err = term.visible(err_tty.getvalue())
        self.assertIn("\u25cf healthy   12 pass", rendered_out)
        self.assertIn("\u00b7 backups     none yet", rendered_out)
        self.assertIn("\u2717 token       expired", rendered_err)
        self.assertIn("\n    nodectl auth login\n", err_tty.getvalue())

        # C locale on TTY selects 1-column ASCII marks automatically.
        out_c = FakeStream(tty=True)
        writer_c = term.Term(
            env={"LC_ALL": "C", "NO_COLOR": "1", "COLUMNS": "80"},
            out=out_c,
            err=FakeStream(tty=True),
            messages={"err.next": "next: {command}"},
        )
        self.assertTrue(writer_c.mode().ascii)
        writer_c.reading(grade="unknown", unknown=1, rows=[("unknown", "probe", "timed out")])
        self.assertIn("o unknown   1 check could not be read", out_c.getvalue())
        self.assertIn("  ? probe  timed out", out_c.getvalue())


class ScreenlinesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def run_cli(self, *args):
        proc = subprocess.run(
            [sys.executable, "-I", str(SCREENLINES), *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def test_clean_screen_passes_isolated_python39_floor(self):
        sample = self.dir / "clean.txt"
        sample.write_text(
            "\n".join([
                "nodectl status \u00b7 prod-east",
                "\u2500" * 80,
                "\u25cf degraded   1 check needs you \u00b7 1 unknown \u00b7 42 pass                        0.4s",
                "  ! tls     certificate expires in 5 days",
                "            fix: nodectl --context prod-east renew-cert",
                "  ? backup  vault-01 probe timed out",
            ]) + "\n",
            encoding="utf-8",
        )
        rc, out, err = self.run_cli("check", "--corpus", str(CORPUS), str(sample))
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("0 error hits", out)

    def test_error_rules_and_ansi_stripping(self):
        bad = self.dir / "bad.txt"
        bad.write_text(
            "\n".join([
                "\x1b[31m\u2717 service\x1b[0m  failed \u2014 restart it",
                "  ! cache   isn't ready; try later.",
                "  ! disk    space might run low because logs grew",
                "  Recovery: run again",
                "  \u26a0 legacy warning symbol",
            ]) + "\n",
            encoding="utf-8",
        )
        rc, out, err = self.run_cli("check", "--corpus", str(CORPUS), "--json", str(bad))
        self.assertEqual((rc, err), (1, ""))
        report = json.loads(out)
        self.assertFalse(report["ok"])
        hit_rules = {f["rule"] for f in report["findings"]}
        for expected in (
            "em-dash",
            "contraction",
            "semicolon",
            "full-stop",
            "hedge",
            "reason",
            "next-label",
            "next-phrase",
            "retired-glyph",
        ):
            self.assertIn(expected, hit_rules)

    def test_ratchet_allows_unchanged_baseline_and_blocks_new_or_rising_hits(self):
        old_dump = self.dir / "old.txt"
        same_dump = self.dir / "same.txt"
        worse_dump = self.dir / "worse.txt"
        old_dump.write_text("  ! cache  isn't ready\n  \u2713 api    healthy\n", encoding="utf-8")
        same_dump.write_text("  ! cache  isn't ready\n  \u2713 api    healthy\n  \u2713 db     healthy\n", encoding="utf-8")
        worse_dump.write_text("  ! cache  isn't ready\n  ! queue  can't connect\n", encoding="utf-8")

        rc_ok, out_ok, err_ok = self.run_cli(
            "ratchet", "--corpus", str(CORPUS), "--parent", str(old_dump), str(same_dump)
        )
        self.assertEqual((rc_ok, err_ok), (0, ""), out_ok)

        rc_bad, out_bad, _ = self.run_cli(
            "ratchet", "--corpus", str(CORPUS), "--parent", str(old_dump), str(worse_dump)
        )
        self.assertEqual(rc_bad, 1)
        self.assertIn("contraction", out_bad)

    def test_json_overlay_with_exceptions(self):
        overlay = self.dir / "overlay.json"
        overlay.write_text(json.dumps({"version": 1, "categories": {"words": {"entries": [
            {"id": "old-word", "phrase": "widget", "severity": "error",
             "exceptions": ["kept widget"], "fix": "use item"}
        ]}}}, indent=4), encoding="utf-8")
        screen = self.dir / "screen.txt"
        screen.write_text("kept widget\nwidget\n", encoding="utf-8")
        code, out, err = self.run_cli("check", "--corpus", str(CORPUS),
                                      "--overlay", str(overlay), "--json", str(screen))
        self.assertEqual((code, err), (1, ""))
        hits = [(h["rule"], h["line"]) for h in json.loads(out)["findings"]]
        self.assertEqual(hits, [("old-word", 2)])

    def test_invalid_json_corpora_are_usage_errors(self):
        corpus = self.dir / "rules.json"
        screen = self.dir / "screen.txt"
        screen.write_text("text\n", encoding="utf-8")
        for data in ('{"version":1, "version":1}', '{"version":1,"categories":{"x":null}}',
                     '{"version":NaN}', '[]', '{'):
            with self.subTest(data=data):
                corpus.write_text(data, encoding="utf-8")
                code, _, err = self.run_cli("check", "--corpus", str(corpus), str(screen))
                self.assertEqual(code, 2)
                self.assertIn("rules.json", err)
                self.assertNotIn("Traceback", err)

    def test_overlay_and_refusals_exit_two(self):
        overlay = self.dir / "overlay.yaml"
        overlay.write_text(
            "version: 1\n"
            "categories:\n"
            "  domain_words:\n"
            "    note: Custom lexicon.\n"
            "    entries:\n"
            "      - id: retired-box-word\n"
            "        pattern: '\\bbox\\b'\n"
            "        severity: error\n"
            "        fix: 'use server'\n",
            encoding="utf-8",
        )
        screen = self.dir / "screen.txt"
        screen.write_text("  ! node  box unreachable\n", encoding="utf-8")
        rc, out, _ = self.run_cli(
            "check", "--corpus", str(CORPUS), "--overlay", str(overlay), str(screen)
        )
        self.assertEqual(rc, 1)
        self.assertIn("retired-box-word", out)

        rc_missing, _, err_missing = self.run_cli("check", str(self.dir / "missing.txt"))
        self.assertEqual(rc_missing, 2)
        self.assertIn("unreadable", err_missing)


class SyncOptInScreenlinesTest(unittest.TestCase):
    def test_sync_places_screenlines_and_corpus_only_when_opted_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(os.path.realpath(tmp)) / "sample-cli"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            scripts_dir = repo / "scripts"
            scripts_dir.mkdir()
            (scripts_dir / "screenlines").write_text("", encoding="utf-8")
            (scripts_dir / "screen.yaml").write_text("", encoding="utf-8")

            proc = subprocess.run([str(SYNC), str(repo)], capture_output=True, text=True)
            self.assertEqual((proc.returncode, proc.stderr), (0, ""))
            self.assertEqual((scripts_dir / "screenlines").read_bytes(), SCREENLINES.read_bytes())
            self.assertTrue(os.access(scripts_dir / "screenlines", os.X_OK))
            self.assertEqual((scripts_dir / "screen.yaml").read_bytes(), CORPUS.read_bytes())

            chk = subprocess.run([str(SYNC), "--check", str(repo)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

            sha = subprocess.run(
                ["shasum", "-a", "256", "-c", "scripts/vendored.sha256"],
                cwd=str(repo),
                capture_output=True,
                text=True,
            )
            self.assertEqual(sha.returncode, 0, sha.stdout + sha.stderr)

    def test_zero_em_dashes_in_style_guide_and_term_files(self):
        for path in (
            STYLE_GUIDE,
            ROOT / "lib" / "agentik_term" / "term.py",
            SCREENLINES,
            CORPUS,
            VECTORS_PATH,
            Path(__file__),
        ):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("\u2014", text, str(path))


if __name__ == "__main__":
    unittest.main()
