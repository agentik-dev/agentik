package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/cli-base/cliguard"
	"github.com/agentik-dev/cli-base/live"
	"github.com/agentik-dev/cli-base/render"
	"github.com/agentik-dev/cli-base/term"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
)

func TestZeroIOHelpAndVersion(t *testing.T) {
	oldEnv := getenv
	oldPin := pinFor
	t.Cleanup(func() {
		getenv = oldEnv
		pinFor = oldPin
	})
	pinFor = func() (func(), error) {
		t.Fatalf("pinFor must not run for --help or version")
		return nil, nil
	}
	for _, args := range [][]string{{"--help"}, {"-h"}, {"help"}, {"version"}, {"--version"}} {
		var out, errb bytes.Buffer
		code := run(args, strings.NewReader(""), &out, &errb)
		if code != exitOK || errb.Len() != 0 || out.Len() == 0 {
			t.Fatalf("run(%q) = %d, out=%q, err=%q", args, code, out.String(), errb.String())
		}
	}
}

func TestPlainAndJSONRefusedWithCard(t *testing.T) {
	var out, errb bytes.Buffer
	code := run([]string{"status", "--plain", "--json"}, strings.NewReader(""), &out, &errb)
	if code != exitUsage || out.Len() != 0 {
		t.Fatalf("got code=%d out=%q err=%q", code, out.String(), errb.String())
	}
	errStr := errb.String()
	if !strings.Contains(errStr, "--json") || !strings.Contains(errStr, "--plain") {
		t.Fatalf("expected conflict reason in stderr: %q", errStr)
	}
	if !strings.Contains(errStr, "agentik relay status --json") {
		t.Fatalf("expected copy-safe fix command in stderr: %q", errStr)
	}
}

func TestRefusalCardVisibleScreenEqualsNoColor(t *testing.T) {
	r := render.Refusal{
		Label:       "relay",
		State:       "nested run refused",
		Why:         "already inside a measurement or a session",
		Fix:         "agentik relay status",
		NextCommand: true,
	}
	screen := term.Mode{Surface: term.Screen, Color: true, Tier: term.ColorTrue}
	noColor := term.Mode{Surface: term.Screen, Color: false, Tier: term.ColorNone}
	scrLines := r.CardWith(screen, 80, render.RefusalCatalog{})
	ncLines := r.CardWith(noColor, 80, render.RefusalCatalog{})
	scrOut := strings.Join(scrLines, "\n")
	ncOut := strings.Join(ncLines, "\n")
	if !strings.Contains(scrOut, "\x1b[") {
		t.Fatalf("expected ANSI color on Screen: %q", scrOut)
	}
	if term.Visible(scrOut) != ncOut {
		t.Fatalf("Visible(Screen) != NO_COLOR:\nscreen=%q\nnocolor=%q", term.Visible(scrOut), ncOut)
	}
	if scrLines[len(scrLines)-1] != "    agentik relay status" {
		t.Fatalf("last line must be 4-space copy-safe fix, got %q", scrLines[len(scrLines)-1])
	}
}

func TestWatchWithPlainAndRedraw(t *testing.T) {
	state := t.TempDir()
	dir := night.NightDir(state, "2026-12-24-1")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	st := map[string]any{"night": "2026-12-24-1", "state": "stopped:queue-empty", "rows": []any{}, "resume": []any{}}
	b, _ := json.Marshal(st)
	if err := os.WriteFile(filepath.Join(dir, "status.json"), b, 0o600); err != nil {
		t.Fatal(err)
	}

	var plainBuf bytes.Buffer
	night.WatchWith(&plainBuf, effects.OSFS{}, state, "2026-12-24-1", time.Second, func(time.Duration) {}, func(int, string) bool { return false }, term.Mode{Surface: term.Plain})
	if strings.Contains(plainBuf.String(), "\x1b") {
		t.Fatalf("plain watch emitted ANSI escapes: %q", plainBuf.String())
	}

	var screenBuf bytes.Buffer
	night.WatchWith(&screenBuf, effects.OSFS{}, state, "2026-12-24-1", time.Second, func(time.Duration) {}, func(int, string) bool { return false }, term.Mode{Surface: term.Screen, Redraw: true})
	got := screenBuf.String()
	if !strings.Contains(got, live.SyncBegin) || !strings.Contains(got, live.SyncEnd) {
		t.Fatalf("screen watch missing DEC 2026 sync bracket: %q", got)
	}
}

func TestUsageAndDescribeClean(t *testing.T) {
	var buf bytes.Buffer
	usage(&buf)
	help := buf.String()
	if strings.Contains(help, "\u2014") {
		t.Fatalf("em-dash in usage: %q", help)
	}
	// Prose words in help must not use "sitting" (note --max-sittings is a flag name).
	stripped := strings.ReplaceAll(help, "--max-sittings", "")
	stripped = strings.ReplaceAll(stripped, "--words", "")
	banned := regexp.MustCompile(`(?i)\b(sittings?|floor|doors?|lanes?|seats?|words?|kits?|pins?)\b`)
	if m := banned.FindString(stripped); m != "" {
		t.Fatalf("banned metaphor %q in usage:\n%s", m, help)
	}

	desc := describeAnswer()
	for _, n := range desc.Needs {
		if m := banned.FindString(n.Why); m != "" {
			t.Fatalf("banned metaphor %q in describe need %s: %q", m, n.Name, n.Why)
		}
	}
	for _, s := range settings {
		if m := banned.FindString(s.summary); m != "" {
			t.Fatalf("banned metaphor %q in setting %s: %q", m, s.key, s.summary)
		}
	}
}

func TestCLIGuardsRelay(t *testing.T) {
	root := cliguard.RepoRoot(t)
	cliguard.GofmtClean(t, root)
}
