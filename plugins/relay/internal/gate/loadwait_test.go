package gate

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/packet"
	"github.com/agentik-dev/agentik-relay/internal/queue"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// signalLoad is a load over the breaker's threshold whose first read is
// where the trap's signal lands.
type signalLoad struct{ signal func() }

func (l signalLoad) Load() (float64, int, error) { l.signal(); return 99, 16, nil }

// countShell counts the lines it starts.
type countShell struct {
	effects.Shell
	lines *[]string
}

func (s countShell) Run(dir, line string, timeout time.Duration) (int, string, error) {
	*s.lines = append(*s.lines, line)
	return s.Shell.Run(dir, line, timeout)
}

// signalInWait gives w a trap's context that a signal ends in the first
// wait for the load, and returns the lines its shell starts.
func signalInWait(t *testing.T, w *world) *[]string {
	t.Helper()
	ctx, cancel := context.WithCancelCause(context.Background())
	t.Cleanup(func() { cancel(nil) })
	lines := &[]string{}
	w.fx.Ctx, w.fx.Load = ctx, signalLoad{func() { cancel(errors.New("signal:SIGTERM")) }}
	w.fx.Shell = countShell{w.fx.Shell, lines}
	return lines
}

// TestLoadWait_HandStopsAfterTheBaseline: a signal in the wait before the
// baseline on main ends the hand gate there: no line of the row starts and
// the ledger holds no gate line.
func TestLoadWait_HandStopsAfterTheBaseline(t *testing.T) {
	w := newWorld(t)
	w.stage(t, "a.txt").Unlock()
	lines := signalInWait(t, w)
	row := queue.Row{ID: "a1", Base: "main", Packet: pk([]string{"a.txt"}, packet.Line{Shell: "cat a.txt", Expect: "as main", Kind: packet.AsMain})}
	res, _, _, err := Hand(w.fx, w.root, Verify{Name: "echo verified"}, row)
	if res != relay.Unrun || err == nil || !strings.Contains(err.Error(), "signal:SIGTERM") || len(*lines) != 0 {
		t.Errorf("Hand = %s, %v, lines %q; want unrun, signal:SIGTERM, none", res, err, *lines)
	}
	for _, l := range w.ledger.Written() {
		if l["event"] == "gate" {
			t.Errorf("a gate line after the signal: %v", l)
		}
	}
}

// gatedGreen is a world whose main holds Makefile makefile ("" for none),
// its row a1 gated green with no verify line, and a clock whose waits pass
// at once. merge merges a1 with `verify: auto`; untouched asserts that it
// refused and left main, the root's tree and the row's branch as they were.
type gatedGreen struct {
	*world
	g         relay.Gate
	main, tip string
}

func newGatedGreen(t *testing.T, makefile string) *gatedGreen {
	t.Helper()
	w := newWorld(t)
	if makefile != "" {
		write(t, w.root, "Makefile", makefile)
		gitIn(t, w.root, "add", ".")
		gitIn(t, w.root, "commit", "-qm", "a Makefile")
	}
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

// passClock is a clock whose every wait passes at once.
type passClock struct{ *effects.StepClock }

func (c passClock) After(d time.Duration) <-chan time.Time {
	ch := c.StepClock.After(d)
	c.Advance(d)
	return ch
}

func (w *gatedGreen) merge() (string, error) {
	return MergeIfGreen(w.fx, w.root, w.g, "a1", "auto")
}

// lastMerge is the ledger's last line, which a merge writes either way.
func (w *gatedGreen) lastMerge() map[string]any {
	ws := w.ledger.Written()
	return ws[len(ws)-1]
}

func (w *gatedGreen) untouched(t *testing.T, sha string, err error, result string, reasons ...string) {
	t.Helper()
	if err == nil || sha != "" {
		t.Errorf("merged %q, %v; want a refusal", sha, err)
		return
	}
	l := w.lastMerge()
	detail, _ := l["detail"].(string)
	if l["event"] != "merge" || l["result"] != result || l["sha"] != "" {
		t.Errorf("the last ledger line %v, want a merge line %s", l, result)
	}
	for _, r := range reasons {
		if !strings.Contains(err.Error(), r) || !strings.Contains(detail, r) {
			t.Errorf("the refusal %q, its line's detail %q; want %q in both", err, detail, r)
		}
	}
	if main, tip := gitIn(t, w.root, "rev-parse", "HEAD"), gitIn(t, w.root, "rev-parse", "a1"); main != w.main || tip != w.tip {
		t.Errorf("main %s, a1 %s; want %s and %s", main, tip, w.main, w.tip)
	}
	if dirty := gitIn(t, w.root, "status", "--porcelain", "--untracked-files=no"); dirty != "" {
		t.Errorf("the root's tree after the refusal:\n%s", dirty)
	}
}

const probeRefused = "merge a1: the verify line's probe: "

// TestLoadWait_NoMergeUnverified: a merge whose probe for the verify line
// did not run is refused, naming the probe and why: a signal in its wait
// for the load, the load still high when the wait ends, a probe that
// cannot start, one cut at its limit and one killed. Unresolved is never
// "no verify line".
func TestLoadWait_NoMergeUnverified(t *testing.T) {
	const red = "check: ; @exit 3\n"
	t.Run("signal", func(t *testing.T) {
		w := newGatedGreen(t, red)
		lines := signalInWait(t, w.world)
		sha, err := w.merge()
		w.untouched(t, sha, err, "aborted", probeRefused+"signal:SIGTERM")
		if len(*lines) != 0 {
			t.Errorf("lines started after the signal: %q", *lines)
		}
	})
	t.Run("load", func(t *testing.T) {
		w := newGatedGreen(t, red)
		w.fx.Load = &effects.FakeLoad{Series: []float64{99}}
		sha, err := w.merge()
		w.untouched(t, sha, err, "aborted", probeRefused+"load")
	})
	t.Run("load, no check target", func(t *testing.T) {
		w := newGatedGreen(t, "")
		w.fx.Load = &effects.FakeLoad{Series: []float64{99}}
		sha, err := w.merge()
		w.untouched(t, sha, err, "aborted", probeRefused+"load")
	})
	t.Run("cannot start", func(t *testing.T) {
		w := newGatedGreen(t, red)
		w.fx.Shell = probeFails{w.fx.Shell}
		sha, err := w.merge()
		w.untouched(t, sha, err, "aborted", probeRefused+"the probe could not start")
	})
	for name, exit := range map[string]int{"cut": effects.CutExit, "killed": -1, "killed under sh": 143} {
		t.Run(name, func(t *testing.T) {
			w := newGatedGreen(t, red)
			w.fx.Getenv = stateEnv(t.TempDir())
			sh := w.fx.Shell
			w.fx.Shell = probeExits{sh, exit}
			sha, err := w.merge()
			w.untouched(t, sha, err, "aborted", probeRefused+"`make -n check` did not finish")
			// It is no answer for the next merge at this head either.
			w.fx.Shell = sh
			sha, err = w.merge()
			w.untouched(t, sha, err, "aborted", "verify exit 2")
		})
	}
}

// stateEnv is an environment that holds the state root alone, so the memo
// is kept there.
func stateEnv(state string) func(string) string {
	return func(k string) string {
		if k == "XDG_STATE_HOME" {
			return state
		}
		return ""
	}
}

// probeExits is the machine's shell with the verify probe ending in exit.
type probeExits struct {
	effects.Shell
	exit int
}

func (s probeExits) Run(dir, line string, timeout time.Duration) (int, string, error) {
	if strings.Contains(line, "make -n check") {
		return s.exit, "", nil
	}
	return s.Shell.Run(dir, line, timeout)
}

// TestLoadWait_AnchorIsNeverThePass: whatever the baseline on main is, a
// green, an unrun (the load, a stale head), a cut or none, a red verify
// line on the merged tree refuses the merge.
func TestLoadWait_AnchorIsNeverThePass(t *testing.T) {
	check := func(status string, exit int, last, head string) func(string) *relay.Check {
		return func(main string) *relay.Check {
			return &relay.Check{Name: "make check", MainExit: exit, MainLast: last, Status: status, Head: strings.Replace(head, "main", main, 1)}
		}
	}
	for name, c := range map[string]struct {
		base   func(main string) *relay.Check
		result string
	}{
		"none":              {func(string) *relay.Check { return nil }, "aborted"},
		"green":             {check(relay.CheckGreen, 0, "ok", "main"), "aborted"},
		"green, other head": {check(relay.CheckGreen, 0, "ok", "0000000"), "aborted"},
		"unrun: load":       {check(relay.CheckUnrun, -1, night.LoadReason, ""), "aborted"},
		"cut":               {check(relay.CheckRed, effects.CutExit, "", "main"), "branch-only"},
	} {
		t.Run(name, func(t *testing.T) {
			w := newGatedGreen(t, "check: ; @exit 3\n")
			sha, err := MergeIfGreen(w.fx, w.root, w.g, "a1", "auto", c.base(w.main))
			w.untouched(t, sha, err, c.result)
		})
	}
}

// TestLoadWait_MergeOnAQuietMachine is the control: the same merges with
// no load. A red check refuses on the merged tree, a red main measured
// before it refuses as branch-only, and a repository with no check target,
// with a Makefile or without, merges, its ledger line what it was.
func TestLoadWait_MergeOnAQuietMachine(t *testing.T) {
	w := newGatedGreen(t, "check: ; @exit 3\n")
	sha, err := w.merge()
	w.untouched(t, sha, err, "aborted", "verify exit 2")

	w = newGatedGreen(t, "check: ; @exit 3\n")
	main := &relay.Check{Name: "make check", MainExit: 2, MainLast: "red", Status: relay.CheckRed, Head: w.main}
	sha, err = MergeIfGreen(w.fx, w.root, w.g, "a1", "auto", main)
	w.untouched(t, sha, err, "branch-only", "main red: make check exits 2")

	for _, makefile := range []string{"", "other: ; @exit 3\n"} {
		w := newGatedGreen(t, makefile)
		sha, err := w.merge()
		if err != nil || sha == "" || gitIn(t, w.root, "rev-parse", "HEAD") != sha {
			t.Fatalf("no check target in %q: merged %q, %v", makefile, sha, err)
		}
		b, err := json.Marshal(w.lastMerge())
		if err != nil {
			t.Fatal(err)
		}
		got := strings.NewReplacer(sha, "SHA", w.root, "ROOT").Replace(string(b))
		if want := `{"detail":"","event":"merge","night":"2026-09-22-1","result":"merged","root":"ROOT","row":"a1","sha":"SHA","ts":"2026-09-22T01:00:00Z"}`; got != want {
			t.Errorf("no check target in %q: the merge line\n%s\nwant\n%s", makefile, got, want)
		}
	}
}
