package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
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
	app := systemCLI()
	app.selfPath = func() (string, error) { return link, nil }
	app.execServe = func(bin string, argv []string) error {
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
		if rc := app.run(args, strings.NewReader(""), &bytes.Buffer{}, &stderr); rc != 7 {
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
	if rc := app.run([]string{"ps"}, strings.NewReader(""), &bytes.Buffer{}, &bytes.Buffer{}); rc != 7 || out.String() != "path\nps\n" {
		t.Errorf("from PATH: exit %d, %q", rc, out.String())
	}

	// neither: copy-safe refusal naming make install, exit 3
	os.Remove(filepath.Join(onPath, serveName))
	var stderr bytes.Buffer
	rc := app.run([]string{"say", "made-hq", "x"}, strings.NewReader(""), &bytes.Buffer{}, &stderr)
	if rc != 3 || !strings.Contains(stderr.String(), "\n    make install\n") {
		t.Errorf("no Python side: exit %d, %q; want 3 and copy-safe 4-space make install line", rc, stderr.String())
	}

	const config = "plugin/lib/agentik-tool.conf"
	conf, err := os.ReadFile(filepath.Join(copyIn(t, "../..", config), config))
	if err != nil {
		t.Fatal(err)
	}
	_, after, found := strings.Cut(string(conf), "\nremedy=")
	remedy, _, _ := strings.Cut(after, "\n")
	if !found || remedy == "" || !strings.Contains(stderr.String(), remedy) {
		t.Errorf("expected remedy %q in %q", remedy, stderr.String())
	}
	var u bytes.Buffer
	usage(&u)
	for _, v := range []string{"serve ", "ps ", "say ", "stop    <chain>"} {
		if !strings.Contains(u.String(), "\n  "+v) {
			t.Errorf("usage lacks %q", v)
		}
	}
}

func TestStopRouting(t *testing.T) {
	for _, args := range [][]string{{"--bogus", "val"}, {"name", "--json"}, {"name", "--wait", "--wait"},
		{"--now", "name", "--now"}, {"one", "two"}, {"name", "--wait", "--wait=1"}, {"--wait=1"}} {
		if servePass(append([]string{"stop"}, args...)) {
			t.Errorf("forwarded %q", args)
		}
	}
	if !servePass([]string{"stop", "--wait=3", "name", "--now"}) {
		t.Error("did not forward a bounded wait")
	}
}

func TestServiceConfig(t *testing.T) {
	const fixture = "tests/serve/config_cases.json"
	data, err := os.ReadFile(filepath.Join(copyIn(t, "../..", fixture), fixture))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name, Text string
		OK         bool
	}
	if err := json.Unmarshal(data, &cases); err != nil || len(cases) == 0 {
		t.Fatalf("fixtures: %v", err)
	}
	for _, tc := range cases {
		t.Run(tc.Name, func(t *testing.T) {
			w := ak8Setup(t, true)
			ak8Write(t, w.repoFile(), tc.Text)
			cfg, err := effects.LoadConfig(describeFS, getenv, w.repo)
			if (err == nil) != tc.OK || len(cfg.Unknown) != 0 || len(cfg.Warnings) != 0 {
				t.Fatalf("load: %v, unknown %v, warnings %v", err, cfg.Unknown, cfg.Warnings)
			}
			code, m, _, _ := ak8Run(t, "describe", "config", "--json")
			if (code == exitOK) != tc.OK || m["ok"] != tc.OK || tc.OK && len(m["warnings"].([]any)) != 0 {
				t.Fatalf("describe: %d %v", code, m)
			}
		})
	}
}
