package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

// TestRL1_9_ServePass (rl1-serve R9): serve, ps, say and stop with one
// positional argument pass to agentik-relay-serve with their arguments
// unchanged, the file beside the binary's resolved path first, else the
// first on PATH; stop with no argument stays the night's verb; with no
// Python side, one line naming make install and exit 3.
func TestRL1_9_ServePass(t *testing.T) {
	dir := t.TempDir()
	beside, onPath := filepath.Join(dir, "bin"), filepath.Join(dir, "path")
	for _, d := range []string{beside, onPath} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	// a stand-in: it prints its own folder's name, then each argument on a line, and exits 7
	script := "#!/bin/sh\nbasename \"$(dirname \"$0\")\"\nfor a in \"$@\"; do printf '%s\\n' \"$a\"; done\nexit 7\n"
	for _, d := range []string{beside, onPath} {
		if err := os.WriteFile(filepath.Join(d, serveName), []byte(script), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	self := filepath.Join(beside, "agentik-relay")
	if err := os.WriteFile(self, nil, 0o755); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "relay")
	if err := os.Symlink(self, link); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	oldSelf, oldExec := selfPath, execServe
	defer func() { selfPath, execServe = oldSelf, oldExec }()
	selfPath = func() (string, error) { return link, nil }
	execServe = func(bin string, argv []string) error {
		c := exec.Command(bin, argv[1:]...)
		c.Stdout = &out
		return c.Run()
	}
	t.Setenv("PATH", onPath+":/usr/bin:/bin")

	for _, args := range [][]string{
		{"serve", "/x/made-hq", "--profile", "service", "--foreground", "--prompt", "two words  spaced"},
		{"ps", "--json"},
		{"say", "made-hq", "a text; with $HOME and 'quotes'"},
		{"stop", "made-hq", "--now", "--wait"},
	} {
		out.Reset()
		var stderr bytes.Buffer
		if rc := run(args, strings.NewReader(""), &bytes.Buffer{}, &stderr); rc != 7 {
			t.Errorf("%v: exit %d, want the stand-in's 7 (%s)", args, rc, stderr.String())
		}
		want := "bin\n" + strings.Join(args, "\n") + "\n"
		if out.String() != want {
			t.Errorf("%v: the stand-in got %q, want %q", args, out.String(), want)
		}
	}
	if servePass([]string{"stop"}) || servePass([]string{"stop", "--json"}) {
		t.Error("stop with no argument passed; it is the night's verb")
	}

	// none beside: the first on PATH
	os.Remove(filepath.Join(beside, serveName))
	out.Reset()
	if rc := run([]string{"ps"}, strings.NewReader(""), &bytes.Buffer{}, &bytes.Buffer{}); rc != 7 || out.String() != "path\nps\n" {
		t.Errorf("from PATH: exit %d, %q", rc, out.String())
	}

	// neither: one line naming make install, exit 3
	os.Remove(filepath.Join(onPath, serveName))
	var stderr bytes.Buffer
	rc := run([]string{"say", "made-hq", "x"}, strings.NewReader(""), &bytes.Buffer{}, &stderr)
	if rc != 3 || strings.Count(stderr.String(), "\n") != 1 || !strings.Contains(stderr.String(), "make install") {
		t.Errorf("no Python side: exit %d, %q; want 3 and one line naming make install", rc, stderr.String())
	}

	var u bytes.Buffer
	usage(&u)
	for _, v := range []string{"serve ", "ps ", "say ", "stop    <chain>"} {
		if !strings.Contains(u.String(), "\n  "+v) {
			t.Errorf("usage lacks %q", v)
		}
	}
}
