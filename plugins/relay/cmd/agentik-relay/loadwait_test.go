package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"regexp"
	"runtime"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/testtime"
)

// loudLoad is a load over the breaker's threshold on any machine: 99, or 5
// times the cores where that is more.
func loudLoad() float64 { return float64(max(99, 5*runtime.NumCPU())) }

// waitLine is what the relay says on stderr when a line starts to wait
// for the load.
func waitLine(load float64, cores int) string {
	return fmt.Sprintf("relay: waiting for the load to fall: %.2f on %d cores, above the threshold of %d (4 x the cores); at most 10 minutes\n", load, cores, 4*cores)
}

// waitWorld is a signalWorld whose Makefile adds a byte to mark whenever
// make reads it, `make -n` too: a mark says that a measured line started.
type waitWorld struct {
	signalWorld
	mark string
}

// newWaitWorld is a waitWorld on a loud machine (load 99, 0% idle), or a
// quiet one, whose row accepts acceptance.
func newWaitWorld(t *testing.T, loud, branch bool, acceptance string) waitWorld {
	t.Helper()
	path, mark := quietPath(t), filepath.Join(t.TempDir(), "mark")
	if loud {
		path = machinePath(t, loudLoad(), 0)
	}
	return waitWorld{buildSignalWorld(t, branch, path, acceptance, "_ := $(shell printf x >> "+mark+")\ncheck: ; @echo ok\n"), mark}
}

// start runs the relay verb with its stderr in a file, and returns the
// command, the file's reader, its stdout (read once done is closed) and done.
func (w waitWorld) start(t *testing.T, args ...string) (cmd *exec.Cmd, stderr func() string, stdout *bytes.Buffer, done chan struct{}) {
	t.Helper()
	f, err := os.Create(filepath.Join(t.TempDir(), "stderr"))
	if err != nil {
		t.Fatal(err)
	}
	cmd, stdout, done = exec.Command(w.bin, args...), &bytes.Buffer{}, make(chan struct{})
	cmd.Dir, cmd.Env = w.root, w.env(filepath.Join(filepath.Dir(w.root), "home"))
	cmd.Stdout, cmd.Stderr = stdout, f
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	go func() { cmd.Wait(); f.Close(); close(done) }()
	t.Cleanup(func() {
		select {
		case <-done:
		default:
			cmd.Process.Kill()
			<-done
		}
	})
	return cmd, func() string { b, _ := os.ReadFile(f.Name()); return string(b) }, stdout, done
}

// signalled starts the verb, sends sig once stderr says that it waits for
// the load, and asserts the exit: 1, 2 seconds after the signal at most,
// stderr the wait's line once and the stop line, stdout empty, no measured
// line started and nothing in the memo.
func (w waitWorld) signalled(t *testing.T, sig syscall.Signal, name string, args ...string) {
	t.Helper()
	cmd, stderr, stdout, done := w.start(t, args...)
	for end := time.Now().Add(testtime.Scaled(20 * time.Second)); !strings.Contains(stderr(), "waiting for the load"); {
		select {
		case <-done:
			t.Fatalf("relay %s ended (%v) before it said that it waits; stderr:\n%s", args[0], cmd.ProcessState, stderr())
		default:
		}
		if time.Now().After(end) {
			t.Fatalf("relay %s never said that it waits; stderr:\n%s", args[0], stderr())
		}
		time.Sleep(5 * time.Millisecond)
	}
	cmd.Process.Signal(sig)
	select {
	case <-done:
	case <-time.After(testtime.Scaled(2 * time.Second)):
		t.Fatalf("relay %s is alive %s after %s; stderr:\n%s", args[0], testtime.Scaled(2*time.Second), name, stderr())
	}
	if code := cmd.ProcessState.ExitCode(); code != 1 {
		t.Errorf("relay %s: exit %d, want 1", args[0], code)
	}
	if want := waitLine(loudLoad(), runtime.NumCPU()) + "relay " + args[0] + ": stopped by signal:" + name + "\n"; stderr() != want {
		t.Errorf("relay %s: stderr\n%swant\n%s", args[0], stderr(), want)
	}
	if stdout.Len() != 0 {
		t.Errorf("relay %s: stdout %q, want none", args[0], stdout)
	}
	if b, err := os.ReadFile(w.mark); err == nil {
		t.Errorf("relay %s: make ran %d times after the signal", args[0], len(b))
	}
	if b, err := os.ReadFile(w.memo()); err == nil {
		t.Errorf("relay %s: the memo after the signal: %s", args[0], b)
	}
}

func (w waitWorld) memo() string { return filepath.Join(w.state, "agentik-relay", night.MemoFile) }

// events are the names of the ledger's lines, a `breaker` line's with its
// state.
func (w waitWorld) events(t *testing.T) []string {
	t.Helper()
	var out []string
	files, _ := filepath.Glob(filepath.Join(w.state, "agentik-relay", "ledger", "*.jsonl"))
	for _, f := range files {
		b, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for _, l := range strings.Split(strings.TrimSpace(string(b)), "\n") {
			var m map[string]any
			if err := json.Unmarshal([]byte(l), &m); err != nil {
				t.Fatalf("%v: %s", err, l)
			}
			ev := fmt.Sprint(m["event"])
			if s, ok := m["state"]; ok && ev == "breaker" {
				ev += " " + fmt.Sprint(s)
			}
			out = append(out, ev)
		}
	}
	return out
}

var waitSignals = []struct {
	sig  syscall.Signal
	name string
}{{syscall.SIGTERM, "SIGTERM"}, {syscall.SIGINT, "SIGINT"}, {syscall.SIGHUP, "SIGHUP"}}

const (
	readsOK = "`echo ok` reads `ok`"
	asMain  = "`cat Makefile` as main"
)

// TestLoadWait_SignalEndsPlan: each signal during plan's wait for the load
// ends it; the ledger holds the breaker's open and no close.
func TestLoadWait_SignalEndsPlan(t *testing.T) {
	w := newWaitWorld(t, true, false, readsOK)
	for _, s := range waitSignals {
		t.Run(s.name, func(t *testing.T) { w.signalled(t, s.sig, s.name, "plan", "--rows", "r") })
	}
	if got, want := w.events(t), strings.Fields("breaker_open plan breaker_open plan breaker_open plan"); !reflect.DeepEqual(got, under(want)) {
		t.Errorf("the ledger holds %q, want %q", got, under(want))
	}
}

// under is each of ss with its underscore a space.
func under(ss []string) []string {
	for i := range ss {
		ss[i] = strings.ReplaceAll(ss[i], "_", " ")
	}
	return ss
}

// TestLoadWait_SignalEndsGate: the same for a hand gate, in each of its two
// waits: before the baseline on main of an `as main` line, after which no
// line of the row runs, and before the verify line's probe.
func TestLoadWait_SignalEndsGate(t *testing.T) {
	for _, c := range []struct {
		name, acceptance string
		gated            bool // the row's own lines ran before the wait
	}{{"baseline", asMain, false}, {"verify", readsOK, true}} {
		w := newWaitWorld(t, true, true, c.acceptance)
		for _, s := range waitSignals {
			t.Run(c.name+"/"+s.name, func(t *testing.T) { w.signalled(t, s.sig, s.name, "gate", "r") })
		}
		events := strings.Join(w.events(t), ",")
		if n := strings.Count(events, "breaker open"); n != len(waitSignals) || strings.Contains(events, "breaker close") {
			t.Errorf("%s: the ledger holds %s, want %d opens and no close", c.name, events, len(waitSignals))
		}
		if gated := strings.Contains(events, "gate"); gated != c.gated {
			t.Errorf("%s: the ledger holds %s; gate lines %v, want %v", c.name, events, gated, c.gated)
		}
	}
}

// TestLoadWait_SignalEndsDryRun: the same for run's own plan. --dry, so
// nothing is ever spawned.
func TestLoadWait_SignalEndsDryRun(t *testing.T) {
	newWaitWorld(t, true, false, readsOK).signalled(t, syscall.SIGTERM, "SIGTERM", "run", "--dry", "--rows", "r")
}

// TestLoadWait_SignalNamedEachTime: the wait ends on the trap's context,
// which names the signal, never on the registry's kill, which comes
// first: 20 times in a row the exit is the signal's.
func TestLoadWait_SignalNamedEachTime(t *testing.T) {
	w := newWaitWorld(t, true, false, readsOK)
	for i := 0; i < 20 && !t.Failed(); i++ {
		w.signalled(t, syscall.SIGTERM, "SIGTERM", "plan", "--rows", "r")
	}
}

// TestLoadWait_QuietMachine is the control of the cases above: on a quiet
// machine the same worlds start make, fill the memo and say nothing of a
// wait.
func TestLoadWait_QuietMachine(t *testing.T) {
	for _, c := range []struct {
		args   []string
		accept string
		exit   int
	}{{[]string{"plan", "--rows", "r"}, readsOK, 0}, {[]string{"run", "--dry", "--rows", "r"}, readsOK, 0},
		{[]string{"gate", "r"}, readsOK, 1}, {[]string{"gate", "r"}, asMain, 1}} { // r has no commit: its gate is red
		w := newWaitWorld(t, false, c.args[0] == "gate", c.accept)
		cmd, stderr, stdout, done := w.start(t, c.args...)
		select {
		case <-done:
		case <-time.After(testtime.Scaled(30 * time.Second)):
			t.Fatalf("relay %v did not end; stderr:\n%s", c.args, stderr())
		}
		mark, _ := os.ReadFile(w.mark)
		if code := cmd.ProcessState.ExitCode(); code != c.exit || len(mark) == 0 || strings.Contains(stderr(), "waiting") {
			t.Errorf("relay %v = %d, make ran %d times; stdout:\n%s\nstderr:\n%s", c.args, code, len(mark), stdout, stderr())
		}
		if _, err := os.Stat(w.memo()); err != nil {
			t.Errorf("relay %v: no memo: %v", c.args, err)
		}
	}
}

// pollClock is a clock whose waits up to a breaker poll pass at once.
type pollClock struct{ *effects.StepClock }

func (c pollClock) After(d time.Duration) <-chan time.Time {
	ch := c.StepClock.After(d)
	if d > 0 && d <= night.DefaultBreaker.Poll {
		c.Advance(d)
	}
	return ch
}

// TestLoadWait_SaidOnStderrAlone: a plan, a hand gate and a dry run that
// wait out a load say so in one line on stderr; stdout holds what it holds
// with no wait, but for the breaker's counts a plan already gave.
func TestLoadWait_SaidOnStderrAlone(t *testing.T) {
	const queue = "../../internal/queue/testdata/valid.yaml"
	for _, args := range [][]string{{"plan", "--queue", queue}, {"plan", "--queue", queue, "--json"}, {"gate", "a3-machine"}, {"gate", "a3-machine", "--json"}} {
		verb := func(loads ...float64) (stdout, stderr string) {
			if args[0] == "gate" {
				gateFakes(t, true)
			} else {
				planFakes(t, "main")
				measuring(t)
			}
			made, clock := effectsFor, pollClock{&effects.StepClock{T: time.Date(2026, 9, 22, 22, 0, 0, 0, time.UTC)}}
			load := &effects.FakeLoad{Series: loads}
			effectsFor = func(state, night string) effects.Effects {
				fx := made(state, night)
				fx.Clock, fx.Load = clock, load
				return fx
			}
			var out, errb bytes.Buffer
			run(args, strings.NewReader(""), &out, &errb)
			return out.String(), errb.String()
		}
		out, said := verb(99, 1)
		quiet, none := verb(1)
		if want := waitLine(99, 16); said != want || none != "" {
			t.Errorf("%v: stderr %q under load, want %q; %q with none", args, said, want, none)
		}
		if same := steady(quiet); out == "" || steady(out) != same {
			t.Errorf("%v: stdout under load\n%s\nwith none\n%s", args, out, quiet)
		}
	}
}

// steady is a verb's stdout without what differs from call to call: the
// breaker's counts, a session's id, the temp paths and the milliseconds.
func steady(s string) string { return unsteady.ReplaceAllString(s, "") }

var unsteady = regexp.MustCompile(`, the breaker opened 1 time \(30 s, load 99\.00\)|"breaker":\{[^}]*\}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|/[^" ]*/Test[^" ]*|"baseline_ms":\d+`)
