package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"slices"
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

func TestStatusWatchPlain(t *testing.T) {
	newWatchWorld(t)
	for _, c := range []struct {
		args    []string
		escapes bool
	}{
		{[]string{"status", "--watch", "1"}, true},
		{[]string{"status", "--watch", "1", "--plain"}, false},
	} {
		var out, errb bytes.Buffer
		code := run(c.args, strings.NewReader(""), &out, &errb)
		if code != exitOK || errb.Len() != 0 || !strings.Contains(out.String(), "no night yet") || strings.Contains(out.String(), "\x1b") != c.escapes {
			t.Errorf("run(%q) = %d, %q, %q; want escapes=%t", c.args, code, out.String(), errb.String(), c.escapes)
		}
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

// TestSplitUXArgsPlaces holds where a surface flag is read (review 1, F1): in
// front of the verb, or after status, whose own flags they are; never a
// flag's value, a positional word, an argument passed on, or past `--`.
func TestSplitUXArgsPlaces(t *testing.T) {
	plain := term.Flags{Plain: true}
	for _, c := range []struct {
		name string
		args []string
		want term.Flags
		rest []string
	}{
		{"in front of a verb", []string{"--plain", "status", "--night", "n"}, plain, []string{"status", "--night", "n"}},
		{"each one in front", []string{"--plain", "--accessible", "--no-input", "--color", "--ascii", "ps"},
			term.Flags{Plain: true, Accessible: true, NoInput: true, Color: true, ASCII: true}, []string{"ps"}},
		{"--no-color after --color", []string{"--color", "--no-color", "ps"}, term.Flags{}, []string{"ps"}},
		{"after status", []string{"status", "--watch", "5", "--accessible", "--hold"},
			term.Flags{Accessible: true}, []string{"status", "--watch", "5", "--hold"}},
		{"in front of passed text", []string{"--plain", "say", "made-hq", "--plain"}, plain, []string{"say", "made-hq", "--plain"}},

		{"say's text", []string{"say", "made-hq", "--plain"}, term.Flags{}, []string{"say", "made-hq", "--plain"}},
		{"serve's prompt", []string{"serve", "/x", "--prompt", "--color"}, term.Flags{}, []string{"serve", "/x", "--prompt", "--color"}},
		{"stop's chain", []string{"stop", "made-hq", "--ascii"}, term.Flags{}, []string{"stop", "made-hq", "--ascii"}},
		{"hook's event", []string{"hook", "--plain"}, term.Flags{}, []string{"hook", "--plain"}},
		{"attach's row", []string{"attach", "--plain", "--print"}, term.Flags{}, []string{"attach", "--plain", "--print"}},
		{"gate's row", []string{"gate", "--no-input"}, term.Flags{}, []string{"gate", "--no-input"}},
		{"resume's row", []string{"resume", "--plain"}, term.Flags{}, []string{"resume", "--plain"}},
		{"doctor's --line", []string{"doctor", "--verify", "d", "--line", "--plain"}, term.Flags{}, []string{"doctor", "--verify", "d", "--line", "--plain"}},
		{"plan's --queue", []string{"plan", "--queue", "--ascii"}, term.Flags{}, []string{"plan", "--queue", "--ascii"}},
		{"run's --words", []string{"run", "--words", "--no-color", "--dry"}, term.Flags{}, []string{"run", "--words", "--no-color", "--dry"}},
		{"status's --night", []string{"status", "--night", "--plain"}, term.Flags{}, []string{"status", "--night", "--plain"}},
		{"status's --night, then the flag", []string{"status", "--night", "--plain", "--plain"}, plain, []string{"status", "--night", "--plain"}},
		{"past -- on status", []string{"status", "--", "--plain"}, term.Flags{}, []string{"status", "--", "--plain"}},
	} {
		got, rest := splitUXArgs(append([]string(nil), c.args...))
		if got != c.want || !slices.Equal(rest, c.rest) {
			t.Errorf("%s: splitUXArgs(%q) = %+v, %q; want %+v, %q", c.name, c.args, got, rest, c.want, c.rest)
		}
	}
}

// TestSayTextIsWhole: the Python side gets say's text as it was typed, a
// surface flag's spelling and --json included.
func TestSayTextIsWhole(t *testing.T) {
	t.Setenv("PATH", t.TempDir())
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, serveName), []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	self := filepath.Join(dir, "agentik-relay")
	if err := os.WriteFile(self, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	oldSelf, oldExec := selfPath, execServe
	t.Cleanup(func() { selfPath, execServe = oldSelf, oldExec })
	selfPath = func() (string, error) { return self, nil }
	var got []string
	execServe = func(_ string, argv []string) error { got = argv[1:]; return nil }
	for _, c := range []struct{ args, want []string }{
		{[]string{"--plain", "stop", "made-hq", "--now"}, []string{"stop", "made-hq", "--now"}},
		{[]string{"say", "made-hq", "--plain"}, []string{"say", "made-hq", "--plain"}},
		{[]string{"--plain", "say", "made-hq", "--json"}, []string{"say", "made-hq", "--json"}},
	} {
		got = nil
		var out, errb bytes.Buffer
		run(c.args, strings.NewReader(""), &out, &errb)
		if !slices.Equal(got, c.want) {
			t.Errorf("run(%q): the Python side got %q, want %q (%s)", c.args, got, c.want, errb.String())
		}
	}
	got = nil
	var diag bytes.Buffer
	if rc := run([]string{"--plain", "stop", "made-hq", "--json"}, strings.NewReader(""), &bytes.Buffer{}, &diag); rc != exitUsage || got != nil || !strings.Contains(diag.String(), "--json and --plain") {
		t.Errorf("conflicting stop flags: exit %d, forwarded %q, error %q", rc, got, diag.String())
	}
}

// TestFlagValuesKeepSurfaceSpellings: a verb's own value flag takes the next
// argument whatever it spells, and an argument no verb knows stays refused:
// `kill --plain` never becomes a kill of the whole night.
func TestFlagValuesKeepSurfaceSpellings(t *testing.T) {
	state := t.TempDir()
	repo := t.TempDir()
	oldEnv, oldTop := getenv, toplevel
	t.Cleanup(func() { getenv, toplevel = oldEnv, oldTop })
	getenv = func(k string) string {
		if k == "XDG_STATE_HOME" {
			return state
		}
		return ""
	}
	toplevel = func() (string, error) { return repo, nil }
	do := func(args ...string) (int, string, string) {
		var out, errb bytes.Buffer
		code := run(args, strings.NewReader(""), &out, &errb)
		return code, out.String(), errb.String()
	}

	code, out, errs := do("doctor", "--verify", filepath.Join(repo, "absent"), "--line", "--plain")
	if code != exitUsage || strings.Contains(errs, "unknown argument") || !strings.Contains(errs, "no branch at HEAD") {
		t.Errorf("doctor --line --plain = %d %q %q; want --plain as the line's value", code, out, errs)
	}
	code, out, errs = do("report", "--write", "--plain")
	if _, err := os.Stat(filepath.Join(repo, "--plain")); err != nil || code != exitOK {
		t.Errorf("report --write --plain = %d %q %q (%v); want the file --plain written", code, out, errs, err)
	}
	code, out, errs = do("--plain", "report", "--write", "--json")
	if _, err := os.Stat(filepath.Join(repo, "--json")); err != nil || code != exitOK {
		t.Errorf("--plain report --write --json = %d %q %q (%v); want the file --json written", code, out, errs, err)
	}
	code, out, errs = do("status", "--watch", "--ascii")
	if code != exitUsage || !strings.Contains(errs, `--watch "--ascii": want seconds`) {
		t.Errorf("status --watch --ascii = %d %q %q; want --ascii as --watch's value", code, out, errs)
	}
	for _, verb := range []string{"kill", "stop", "resume", "gate", "attach"} {
		code, out, errs = do(verb, "--plain")
		if code != exitUsage || !strings.Contains(errs, `unknown argument "--plain"`) {
			t.Errorf("%s --plain = %d %q %q; want the argument refused", verb, code, out, errs)
		}
	}
}

// TestJSONReadsAsBefore: run's own read of --json, which doctor and a stub
// use, is any --json after the verb, one past `--` included; --plain in front
// of status and after it are one command.
func TestJSONReadsAsBefore(t *testing.T) {
	for _, args := range [][]string{
		{"--plain", "status", "--", "--json"},
		{"--plain", "plan", "--queue", "--json"},
		{"--plain", "run", "--words", "--json"},
		{"--plain", "version", "--json"},
		{"--plain", "attach", "ar2", "--json"},
	} {
		flags, rest := splitUXArgs(args)
		if !flags.Plain || !slices.Equal(rest, args[1:]) || asksJSON(rest) {
			t.Errorf("%q: want --plain with no JSON conflict, got %+v, %q", args, flags, rest)
		}
	}
	stubs["stubbed"] = true
	t.Cleanup(func() { delete(stubs, "stubbed") })
	for _, args := range [][]string{{"stubbed", "--json"}, {"stubbed", "--", "--json"}} {
		var out, errb bytes.Buffer
		if code := run(args, strings.NewReader(""), &out, &errb); code != exitNotBuilt || !strings.Contains(out.String(), `"verb"`) {
			t.Errorf("run(%q) = %d, %q, %q; want the JSON answer", args, code, out.String(), errb.String())
		}
	}
	for _, args := range [][]string{{"--plain", "status", "--json"}, {"status", "--plain", "--json"}, {"status", "--json", "--plain"}} {
		var out, errb bytes.Buffer
		if code := run(args, strings.NewReader(""), &out, &errb); code != exitUsage || out.Len() != 0 ||
			!strings.Contains(errb.String(), "two surfaces") {
			t.Errorf("run(%q) = %d, %q, %q; want the refusal", args, code, out.String(), errb.String())
		}
	}
}

// TestHelpNeedsNoPin (review 1, F2, ruled): where no environment can be
// pinned, the help still prints and exits 0, since it does nothing the pin
// guards; every verb that ran under the pin before still exits 2.
func TestHelpNeedsNoPin(t *testing.T) {
	oldPin := pinFor
	t.Cleanup(func() { pinFor = oldPin })
	pinFor = func() (func(), error) { return nil, errors.New("no pinned environment") }
	for _, verb := range []string{"-h", "--help", "help"} {
		var out, errb bytes.Buffer
		if code := run([]string{verb}, strings.NewReader(""), &out, &errb); code != exitOK || errb.Len() != 0 || !strings.HasPrefix(out.String(), "usage: relay") {
			t.Errorf("%s = %d, %q, %q; want the usage and exit 0", verb, code, out.String(), errb.String())
		}
	}
	for _, verb := range []string{"status", "resume", "report", "attach", "plan", "run", "stop", "kill", "gate", "clean", "doctor", "no-such-verb"} {
		var out, errb bytes.Buffer
		if code := run([]string{verb}, strings.NewReader(""), &out, &errb); code != exitUsage || out.Len() != 0 ||
			errb.String() != "relay "+verb+": no pinned environment\n" {
			t.Errorf("%s = %d, %q, %q; want the pin's refusal and exit 2", verb, code, out.String(), errb.String())
		}
	}
}

// TestPlainAndJSONFixIsTheCommandGiven (review 1, F4): the refusal's fix is
// the command that was given, less --plain and with its own arguments, so it
// never turns a kill of one row into a kill of the night.
func TestPlainAndJSONFixIsTheCommandGiven(t *testing.T) {
	for _, c := range []struct {
		args []string
		fix  string
	}{
		{[]string{"--plain", "plan", "--json"}, "agentik relay plan --json"},
		{[]string{"--plain", "report", "--json", "--night", "2026-12-24-1"}, "agentik relay report --json --night 2026-12-24-1"},
		{[]string{"--plain", "report", "--json", "--write", "a b.md"}, "agentik relay report --json --write 'a b.md'"},
		{[]string{"--plain", "kill", "ar2", "--json"}, "agentik relay kill ar2 --json"},
		{[]string{"status", "--plain", "--json"}, "agentik relay status --json"},
	} {
		var out, errb bytes.Buffer
		code := run(c.args, strings.NewReader(""), &out, &errb)
		lines := strings.Split(strings.TrimRight(errb.String(), "\n"), "\n")
		if code != exitUsage || out.Len() != 0 || !strings.HasSuffix(lines[len(lines)-1], " "+c.fix) {
			t.Errorf("run(%q) = %d, %q, %q; want the fix %q", c.args, code, out.String(), errb.String(), c.fix)
		}
	}
}
