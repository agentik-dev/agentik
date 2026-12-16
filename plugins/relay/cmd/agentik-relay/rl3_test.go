package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// goTestLine is one go test command of the test recipe, as make -n prints
// it: from `go test` to the `&` that starts it beside the others.
var goTestLine = regexp.MustCompile(`go test [^&;\n]*`)

// makeNTest prints `make -n test` with args, the caller's AGENTIK_CPUS and
// make's own variables left out of its environment. make -n runs no recipe.
func makeNTest(t *testing.T, args ...string) string {
	t.Helper()
	cmd := exec.Command("make", append([]string{"--no-print-directory", "-n", "test"}, args...)...)
	cmd.Dir = filepath.Join("..", "..")
	for _, kv := range os.Environ() {
		if !strings.HasPrefix(kv, "MAKE") && !strings.HasPrefix(kv, "MFLAGS=") && !strings.HasPrefix(kv, "AGENTIK_CPUS=") {
			cmd.Env = append(cmd.Env, kv)
		}
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("make -n test %s: %v\n%s", strings.Join(args, " "), err, out)
	}
	return string(out)
}

// TestRL3_1_TestRecipeClamp (rl3 R1, R2): every go test of `make -n test`
// carries -p N, N = min(8, max(1, int(AGENTIK_CPUS))); unset or not an
// integer, none carries -p. The recipe runs internal/night's and
// internal/gate's shards beside the main go test, which leaves both out.
func TestRL3_1_TestRecipeClamp(t *testing.T) {
	for _, tc := range []struct {
		args []string
		want string // the -p flag every go test carries, or "" for none
	}{
		{[]string{"AGENTIK_CPUS=2"}, "-p 2"},
		{[]string{"AGENTIK_CPUS=64"}, "-p 8"},
		{[]string{"AGENTIK_CPUS=1"}, "-p 1"},
		{[]string{"AGENTIK_CPUS=0"}, "-p 1"},
		{nil, ""},
		{[]string{"AGENTIK_CPUS=x"}, ""},
		{[]string{"AGENTIK_CPUS="}, ""},
	} {
		out := makeNTest(t, tc.args...)
		lines := goTestLine.FindAllString(out, -1)
		if len(lines) != 3 {
			t.Fatalf("make -n test %v: %d go test lines, want 3 (the main one, night's shards, gate's shards):\n%s", tc.args, len(lines), out)
		}
		for _, l := range lines {
			has := regexp.MustCompile(`(^| )-p `).MatchString(l)
			if tc.want == "" && has {
				t.Errorf("make -n test %v: %q carries -p, want none", tc.args, l)
			}
			if tc.want != "" && !strings.Contains(l, " "+tc.want+" ") {
				t.Errorf("make -n test %v: %q, want %s", tc.args, l, tc.want)
			}
		}
		for _, want := range []string{"internal/night/testdata/shards.txt", "internal/gate/testdata/shards.txt", "/internal/(night|gate)$"} {
			if !strings.Contains(out, want) {
				t.Errorf("make -n test %v: no %q in\n%s", tc.args, want, out)
			}
		}
	}
}
