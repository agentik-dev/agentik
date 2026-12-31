package main

import (
	"bytes"
	"io"
	"strings"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

// Older fixtures override these for the duration of one test. Only the
// test driver reads them. New tests can use an independent systemCLI.
var (
	pinFor      = pinEnvironment
	claudeProbe = probeClaude
	gitWorktree = listWorktrees
	bandVersion = effects.BandVersion
)

func run(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	app := systemCLI()
	app.pinFor, app.claudeProbe, app.gitWorktree = pinFor, claudeProbe, gitWorktree
	app.bandVersion = bandVersion
	return app.run(args, stdin, stdout, stderr)
}

func TestVersionSurface(t *testing.T) {
	app := cliDeps{
		pinFor:    func() (func(), error) { panic("metadata must not pin the environment") },
		execServe: func(string, []string) error { panic("metadata must not start a service") },
	}
	for _, args := range [][]string{
		{"version"}, {"--version"}, {"version", "--json"}, {"version", "run"},
		{"--plain", "version", "--json"},
	} {
		var out, diag bytes.Buffer
		code := app.run(args, nil, &out, &diag)
		if code != exitOK || out.String() != "relay "+version+"\n" || diag.Len() != 0 {
			t.Errorf("%q: exit %d stdout %q stderr %q", args, code, out.String(), diag.String())
		}
	}
	var out, diag bytes.Buffer
	code := app.run([]string{"--help"}, nil, &out, &diag)
	if code != exitOK || diag.Len() != 0 || !strings.Contains(out.String(), "version as text, even with --json") ||
		strings.Contains(out.String(), "every verb takes --json") {
		t.Errorf("help: exit %d stdout %q stderr %q", code, out.String(), diag.String())
	}
}

func TestJSONEncodeFailure(t *testing.T) {
	var out, diag bytes.Buffer
	if writeJSON(&out, &diag, make(chan int)) || out.Len() != 0 || !strings.Contains(diag.String(), "writing JSON") {
		t.Fatalf("stdout %q stderr %q", out.String(), diag.String())
	}
}

func TestJSONWriteFailure(t *testing.T) {
	var diag bytes.Buffer
	if code := systemCLI().run([]string{"describe", "--json"}, nil, closedOutput{}, &diag); code != exitUsage || diag.Len() == 0 {
		t.Fatalf("exit %d stderr %q", code, diag.String())
	}
}

type closedOutput struct{}

func (closedOutput) Write([]byte) (int, error) { return 0, io.ErrClosedPipe }
