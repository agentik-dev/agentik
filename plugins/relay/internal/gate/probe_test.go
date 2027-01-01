package gate

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// prefixShell puts *prefix before the verify probe alone (a machine
// without make, a stand-in make), and keeps every line it is given.
type prefixShell struct {
	effects.Shell
	prefix *string
	lines  *[]string
}

func (s prefixShell) Run(dir, line string, timeout time.Duration) (int, string, error) {
	*s.lines = append(*s.lines, line)
	if isProbe(line) {
		line = *s.prefix + line
	}
	return s.Shell.Run(dir, line, timeout)
}

func isProbe(line string) bool { return strings.Contains(line, "make -n MAKEFLAGS=n check") }

// probes counts the verify probes in lines.
func probes(lines []string) int {
	n := 0
	for _, l := range lines {
		if isProbe(l) {
			n++
		}
	}
	return n
}

// probeWorld is newGatedGreen, its main holding files, with a probe
// prefix, the lines its shell ran and its clock.
type probeWorld struct {
	*gatedGreen
	prefix string
	lines  []string
	clock  *effects.StepClock
}

// newProbeWorld gates a1 green with no verify line over a main whose
// files are set by main, then puts its shell behind prefix and its memo
// under a state dir of its own.
func newProbeWorld(t *testing.T, makefile, prefix string, main func(root string)) *probeWorld {
	t.Helper()
	g := newGatedGreenWith(t, makefile, main)
	w := &probeWorld{gatedGreen: g, prefix: prefix}
	w.fx.Getenv = stateEnv(t.TempDir())
	w.clock = g.fx.Clock.(passClock).StepClock
	w.fx.Shell = prefixShell{w.fx.Shell, &w.prefix, &w.lines}
	return w
}

// newGatedGreenWith is newGatedGreen with main's extra files, committed.
func newGatedGreenWith(t *testing.T, makefile string, main func(root string)) *gatedGreen {
	t.Helper()
	if main == nil {
		return newGatedGreen(t, makefile)
	}
	w := newWorld(t)
	if makefile != "" {
		write(t, w.root, "Makefile", makefile)
	}
	main(w.root)
	gitIn(t, w.root, "add", ".")
	gitIn(t, w.root, "commit", "-qm", "main's makefile")
	st := w.stage(t, "a.txt", "history/sittings/2026-09-22-1.md")
	res, why, g, err := Run(w.fx, st, pk([]string{"a.txt"}), nil, seen, Verify{})
	if res != relay.GreenResult {
		t.Fatalf("Run = %s %s %v", res, why, err)
	}
	st.Unlock()
	w.fx.Identity = func() (string, string) { return "t", "t@t" }
	w.fx.Clock = passClock{&effects.StepClock{T: time.Date(2026, 9, 22, 1, 0, 0, 0, time.UTC)}}
	return &gatedGreen{w, g, gitIn(t, w.root, "rev-parse", "main"), gitIn(t, w.root, "rev-parse", "a1")}
}

// gateVerify is the gate's verify check of a1 with `verify: auto`.
func (w *probeWorld) gateVerify() *relay.Check {
	return verify(w.fx, w.fx.Shell, w.root, w.root, "a1", Verify{Name: "auto"}, false, "verify")
}

// mergedAsMain asserts the merge went in, its ledger line main's: detail
// "" with no verify line, else the line's.
func (w *gatedGreen) mergedAsMain(t *testing.T, what, detail, sha string, err error) {
	t.Helper()
	if err != nil || sha == "" || gitIn(t, w.root, "rev-parse", "HEAD") != sha {
		t.Fatalf("%s: merged %q, %v", what, sha, err)
	}
	b, err := json.Marshal(w.lastMerge())
	if err != nil {
		t.Fatal(err)
	}
	got := strings.NewReplacer(sha, "SHA", w.root, "ROOT").Replace(string(b))
	if want := `{"detail":"` + detail + `","event":"merge","night":"2026-09-22-1","result":"merged","root":"ROOT","row":"a1","sha":"SHA","ts":"2026-09-22T01:00:00Z"}`; got != want {
		t.Errorf("%s: the merge line\n%s\nwant\n%s", what, got, want)
	}
}

const redCheck = "check: ; @exit 3\n"

// TestProbe_EveryErrorRefused (row 282, fix 1 item 1; review 1's F1): with
// a real make and a `check` whose recipe fails, every end of the probe that
// is no answer leaves the gate's verify unrun and refuses the merge, naming
// the exit and make's last line. On the base each of them merged.
func TestProbe_EveryErrorRefused(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	type row struct {
		name, makefile, prefix string
		main                   func(root string)
		want                   []string
	}
	rows := []row{
		{name: "spaces for a tab", makefile: "check:\n    exit 3\n", want: []string{"exit 2: Makefile:2: *** missing separator"}},
		{name: "a missing include", makefile: "include local.mk\n" + redCheck, want: []string{"exit 2: ", "local.mk"}},
		{name: "an error call on an unset variable", makefile: "ifndef REV_FOO\n$(error set REV_FOO)\nendif\n" + redCheck, want: []string{"exit 2: Makefile:2: *** set REV_FOO."}},
		{name: "a missing prerequisite of check", makefile: "check: gen.txt ; @exit 3\n", want: []string{"exit 2: ", "gen.txt", "needed by"}},
		{name: "a missing prerequisite of check under -k", makefile: keepGoing + "check: gen.txt ; @exit 3\n", want: []string{"exit 2: ", "gen.txt", "needed by"}},
		{name: "a missing include under -k", makefile: keepGoing + "include local.mk\n" + redCheck, want: []string{"exit 2: ", "local.mk"}},
		{name: "a missing include and no check under -k", makefile: keepGoing + "include local.mk\nall: ; @true\n", want: []string{"exit 2: ", "local.mk"}},
		{name: "a missing include and no check under --keep-going", makefile: "MAKEFLAGS += --keep-going\ninclude local.mk\nall: ; @true\n", want: []string{"exit 2: ", "local.mk"}},
		{name: "an include whose rule fails, no check, under -k", makefile: keepGoing + "include gen.mk\ngen.mk: ; @exit 4\n", want: []string{"exit 2: ", "[gen.mk] Error 4"}},
		{name: "an include whose rule fails, no check, under --keep-going", makefile: "MAKEFLAGS += --keep-going\ninclude gen.mk\ngen.mk: ; @exit 4\n", want: []string{"exit 2: ", "[gen.mk] Error 4"}},
		{name: "a missing include and no check under -k from an include", makefile: "include common.mk\ninclude local.mk\nall: ; @true\n", main: func(root string) { write(t, root, "common.mk", keepGoing) }, want: []string{"exit 2: ", "local.mk"}},
		{name: "no make on the PATH", makefile: redCheck, prefix: "PATH=/nonexistent; ", want: []string{"exit 127: ", "make"}},
		{name: "126", makefile: redCheck, prefix: "make() { return 126; }; ", want: []string{"exit 126: no output"}},
		{name: "128", makefile: redCheck, prefix: "make() { return 128; }; ", want: []string{"exit 128: no output"}},
		{name: "1", makefile: redCheck, prefix: "make() { echo 'make: it broke' >&2; return 1; }; ", want: []string{"exit 1: make: it broke"}},
		{name: "a makefile that is a directory", main: func(root string) { write(t, root, "Makefile/x", "x\n") }, want: []string{"exit 2: ", "Is a directory"}},
		{name: "a makefile that is a link to nothing", main: func(root string) {
			if err := os.Symlink("nowhere", filepath.Join(root, "Makefile")); err != nil {
				t.Fatal(err)
			}
		}, want: []string{"exit 3: relay: ", "akefile cannot be read"}},
		{name: "a GNUmakefile first, with no check", main: func(root string) { write(t, root, "GNUmakefile", "other: ; @true\nx\n") }, want: []string{"exit 2: ", "missing separator"}},
	}
	if _, err := os.Stat("/usr/bin/xcrun"); err == nil && runtime.GOOS == "darwin" {
		rows = append(rows, row{name: "Apple's make stub with no developer dir", makefile: redCheck, prefix: "export DEVELOPER_DIR=/nonexistent; ", want: []string{"exit 1: ", "xcrun"}})
	}
	for _, c := range rows {
		t.Run(c.name, func(t *testing.T) {
			w := newProbeWorld(t, c.makefile, c.prefix, c.main)
			v := w.gateVerify()
			if v.Status != relay.CheckUnrun {
				t.Errorf("the gate's verify %s %q; want unrun", v.Status, v.BranchLast)
			}
			for _, p := range c.want {
				if !strings.Contains(v.BranchLast, p) {
					t.Errorf("the gate's verify reason %q; want %q in it", v.BranchLast, p)
				}
			}
			sha, err := w.merge()
			w.untouched(t, sha, err, "aborted", append([]string{probeRefused + "`make -n check` gave no answer: "}, c.want...)...)
		})
	}
}

// TestProbe_UnreadableMakefile: a Makefile make cannot read is an error,
// though make 3.81 then says only that it has no rule for `check`: the
// probe reads it first.
func TestProbe_UnreadableMakefile(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	if os.Geteuid() == 0 {
		t.Skip("root reads every file")
	}
	w := newProbeWorld(t, redCheck, "", nil)
	mk := filepath.Join(w.root, "Makefile")
	if err := os.Chmod(mk, 0); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.Chmod(mk, 0o644) })
	if v := w.gateVerify(); v.Status != relay.CheckUnrun || !strings.Contains(v.BranchLast, "akefile cannot be read") {
		t.Errorf("the gate's verify %s %q; want unrun, the Makefile cannot be read", v.Status, v.BranchLast)
	}
}

// keepGoing is a makefile's -k, under which make ends its no-rule line at
// the target's full stop, with no `  Stop.` (review 2's F1).
const keepGoing = "MAKEFLAGS += -k\n"

// TestProbe_NoneMergesAsMain: no makefile, one with no `check` (3.81's
// words, the machine's make), no makefile and no make, `verify` empty, and
// no `check` under a makefile's -k or --keep-going, its own or from an
// include, and no `check` beside an absent `-include`, with and without
// -k, each merge as main merges them, their ledger line what it was.
func TestProbe_NoneMergesAsMain(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	common := func(root string) { write(t, root, "common.mk", keepGoing) }
	for _, c := range []struct {
		name, makefile, prefix, verify string
		main                           func(root string)
	}{
		{"no makefile", "", "", "auto", nil},
		{"no check target", "other: ; @exit 3\n", "", "auto", nil},
		{"no makefile, no make", "", "PATH=/nonexistent; ", "auto", nil},
		{"verify empty", redCheck, "", "", nil},
		{"no check target, MAKEFLAGS += -k", keepGoing + "all: ; @true\n", "", "auto", nil},
		{"no check target, MAKEFLAGS += --keep-going", "MAKEFLAGS += --keep-going\nall: ; @true\n", "", "auto", nil},
		{"no check target, -k from an include", "include common.mk\nall: ; @true\n", "", "auto", common},
		{"no check target, an optional include absent", "-include gen.mk\nall: ; @true\n", "", "auto", nil},
		{"no check target, an optional include absent, under -k", keepGoing + "-include gen.mk\nall: ; @true\n", "", "auto", nil},
	} {
		t.Run(c.name, func(t *testing.T) {
			w := newProbeWorld(t, c.makefile, c.prefix, c.main)
			if c.verify == "auto" {
				if v := w.gateVerify(); v.Status != relay.CheckSkipped {
					t.Errorf("the gate's verify %s %q; want skipped", v.Status, v.BranchLast)
				}
			}
			sha, err := MergeIfGreen(w.fx, w.root, w.g, "a1", c.verify)
			w.mergedAsMain(t, c.name, "", sha, err)
		})
	}
}

// TestProbe_KeepGoingRedCheckRefused: under a makefile's -k, a `check`
// whose recipe fails is a verify line, red at the gate, and the merge is
// refused as without -k.
func TestProbe_KeepGoingRedCheckRefused(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	w := newProbeWorld(t, keepGoing+redCheck, "", nil)
	if v := w.gateVerify(); v.Status != relay.CheckRed || v.Name != "make check" {
		t.Errorf("the gate's verify %s %q %q; want make check red", v.Status, v.Name, v.BranchLast)
	}
	sha, err := MergeIfGreen(w.fx, w.root, w.g, "a1", "auto")
	w.untouched(t, sha, err, "aborted", `verify exit 2, last "make: *** [check] Error 3"`)
}

// TestProbe_MakeflagsAnswersKept: other flags in a makefile's MAKEFLAGS
// give the answers they gave before the probe's command-line MAKEFLAGS:
// none with no `check`, and `make check`, red, with one whose recipe fails.
func TestProbe_MakeflagsAnswersKept(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	for _, f := range []string{"-rR", "-s", "-j4", "--warn-undefined-variables"} {
		t.Run(f, func(t *testing.T) {
			mf := "MAKEFLAGS += " + f + "\n"
			if v := newProbeWorld(t, mf+"all: ; @true\n", "", nil).gateVerify(); v.Status != relay.CheckSkipped {
				t.Errorf("no check: the gate's verify %s %q; want skipped", v.Status, v.BranchLast)
			}
			if v := newProbeWorld(t, mf+redCheck, "", nil).gateVerify(); v.Status != relay.CheckRed || v.Name != "make check" {
				t.Errorf("a red check: the gate's verify %s %q %q; want make check red", v.Status, v.Name, v.BranchLast)
			}
		})
	}
}

// TestProbe_PlanKnowsTheLine (review 1's TestRev1_PlanKnowsTheLine, as it
// must now end): the plan measured a red `make check` on main; the merge's
// probe then cannot run make, and the merge is refused on the probe.
func TestProbe_PlanKnowsTheLine(t *testing.T) {
	w := newProbeWorld(t, redCheck, "PATH=/nonexistent; ", nil)
	b := &relay.Check{Name: "make check", Expect: "exit 0", MainExit: 2, MainLast: "x", Status: relay.CheckRed, Head: w.main}
	sha, err := MergeIfGreen(w.fx, w.root, w.g, "a1", "auto", b)
	w.untouched(t, sha, err, "aborted", probeRefused, "exit 127")
}
