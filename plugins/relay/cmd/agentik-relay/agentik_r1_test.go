package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// TestAgentikR1_4_StopLineReadsBoth (agentik-r1 §6.3; ruling 5): a ledger's
// stop line parks its rows whichever spelling its resume lines hold.
func TestAgentikR1_4_StopLineReadsBoth(t *testing.T) {
	got := redSittings(map[string]any{"event": "stop", "resume": []any{"relay resume a", "agentik relay resume b", "no line"}})
	var ids []string
	for _, r := range got {
		ids = append(ids, r[0])
	}
	if !reflect.DeepEqual(ids, []string{"a", "b"}) {
		t.Errorf("redSittings read %q, want a and b", ids)
	}
}

// TestAgentikR1_4_OldNameNote (§4.1; ruling 6): under the old name, on a
// terminal, for any verb but hook, one note; else none.
func TestAgentikR1_4_OldNameNote(t *testing.T) {
	const note = "relay: renamed; use 'agentik relay …' (ends 2026-12-31)"
	for _, tc := range []struct {
		argv0, verb string
		tty         bool
		want        string
	}{
		{"relay", "status", true, note},
		{"/opt/go/bin/relay", "run", true, note},
		{"relay", "", true, note},
		{"relay", "hook", true, ""},
		{"relay", "status", false, ""},
		{"agentik-relay", "status", true, ""},
		{"/x/agentik-relay", "hook", false, ""},
	} {
		if got := aliasNote(tc.argv0, tc.verb, tc.tty); got != tc.want {
			t.Errorf("aliasNote(%q, %q, %v) = %q, want %q", tc.argv0, tc.verb, tc.tty, got, tc.want)
		}
	}
}

// TestAgentikR1_5_InstallTarget (agentik-r1 §4.1, D3): `make -n install
// BINDIR=D` builds agentik-relay into D, stamped with the plugin's version (rv1 R1), links relay to it, places the
// agentik front door through scripts/install-door (DW1R), then relinks
// GOPATH's relay only when it exists, then refuses a dirty plugin/lib, plugin/bin
// or plugin.json and runs the Python side's install-cli into PREFIX (rl1-serve R10).
// `make -n build` stamps its build the same way (rv1 review 1, F5).
// make -n runs no recipe: nothing is built or installed.
func TestAgentikR1_5_InstallTarget(t *testing.T) {
	d := t.TempDir()
	makeN := func(args ...string) []byte {
		t.Helper()
		cmd := exec.Command("make", append([]string{"--no-print-directory", "-n"}, args...)...)
		cmd.Dir = filepath.Join("..", "..")
		for _, kv := range os.Environ() {
			if !strings.HasPrefix(kv, "MAKE") && !strings.HasPrefix(kv, "MFLAGS=") {
				cmd.Env = append(cmd.Env, kv)
			}
		}
		out, err := cmd.Output()
		if err != nil {
			t.Fatalf("make -n %s: %v\n%s", strings.Join(args, " "), err, out)
		}
		return out
	}
	p := t.TempDir()
	out := makeN("install", "BINDIR="+d, "PREFIX="+p)
	lines := strings.Split(strings.TrimSpace(string(out)), "\n")
	// rv1 R1: the build stamped with the plugin's version, as plugin.json says it.
	v := pluginVersion(filepath.Join("..", "..", "plugin"))
	if v == "" {
		t.Fatal("plugin/.claude-plugin/plugin.json holds no version")
	}
	want := []string{"mkdir -p " + d, `go build -ldflags "-X main.version=` + v + `" -o ` + d + "/agentik-relay ./cmd/agentik-relay",
		"ln -sf agentik-relay " + d + "/relay", "sh scripts/install-door scripts/agentik " + d + "/agentik"}
	if len(lines) != 8 || !reflect.DeepEqual(lines[:4], want) {
		t.Fatalf("make -n install printed:\n%s\nwant first:\n%s", out, strings.Join(want, "\n"))
	}
	if l := lines[4]; !strings.Contains(l, "$(go env GOPATH)/bin/relay") || !strings.Contains(l, "ln -sf "+d+"/agentik-relay") ||
		!strings.Contains(l, "-e ") {
		t.Errorf("the GOPATH relink: %q", l)
	}
	if g := lines[5] + lines[6]; !strings.Contains(g, "git status --porcelain") || !strings.Contains(g, "plugin/lib plugin/bin") ||
		!strings.Contains(g, "exit 2") {
		t.Errorf("the clean-tree guard: %q", g)
	}
	if l, want := lines[7], `plugin/bin/agentik-relay-serve install-cli --prefix "`+p+`"`; l != want {
		t.Errorf("the Python side's install: %q, want %q", l, want)
	}
	if b, want := strings.TrimSpace(string(makeN("build"))), `go build -ldflags "-X main.version=`+v+`" -o bin/agentik-relay ./cmd/agentik-relay`; b != want {
		t.Errorf("make -n build printed:\n%s\nwant:\n%s", b, want)
	}
}
