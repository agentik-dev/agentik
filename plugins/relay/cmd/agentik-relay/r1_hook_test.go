package main

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/night"
)

// TestR1_HookVerbDeniesThePidDir: main's own hook verb hands the hooks the
// account's pid dir (hooks.OS{AccountDir: night.PidDir}), so a Write to the
// pid file in a row is denied though XDG_STATE_HOME is elsewhere. Without
// that wiring the hooks see no pid dir and the Write passes.
func TestR1_HookVerbDeniesThePidDir(t *testing.T) {
	dir, err := night.PidDir()
	if err != nil {
		t.Fatal(err)
	}
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_STATE_HOME", filepath.Join(home, "xdg"))
	t.Setenv(night.RowVar, "r1")
	target := filepath.Join(dir, night.PidFileName)
	in, _ := json.Marshal(map[string]any{"tool_name": "Write", "cwd": home,
		"tool_input": map[string]string{"file_path": target}})
	var out, errb bytes.Buffer
	if code := run([]string{"hook", "PreToolUse"}, bytes.NewReader(in), &out, &errb); code != 0 {
		t.Fatalf("hook PreToolUse: exit %d, stderr %q", code, errb.String())
	}
	if !strings.Contains(out.String(), `"permissionDecision":"deny"`) || !strings.Contains(out.String(), "relay: pid-dir: ") {
		t.Errorf("relay hook PreToolUse, Write %s in a row: %q", target, out.String())
	}
}
