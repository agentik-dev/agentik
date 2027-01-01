package night

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

const (
	waitSaid  = ": waiting for the load to fall: 99.00 on 16 cores, above the threshold of 64 (4 x the cores); at most 10 minutes\n"
	shellSaid = "relay" + waitSaid
)

// TestLoadWait_SaidOncePerWait: a line that waits for the load says so on
// Effects.Stderr when its wait begins, once however many polls it takes and
// again at the next wait, through a plan, the gate's baseline and a spawn,
// which names its row. The plan and the ledger are what they are with no
// Stderr.
func TestLoadWait_SaidOncePerWait(t *testing.T) {
	plan := func(said *bytes.Buffer) (string, []map[string]any) {
		repo, q := fixture(t)
		fx, _, _, l := fakes(repo, false)
		fx.Clock, fx.Load = newJump(), &effects.FakeLoad{Series: []float64{99, 99, 99, 20}}
		if said != nil {
			fx.Stderr = said
		}
		p, err := BuildPlan(fx, q, Options{Repo: repo, State: "/state", UUID: func() string { return "u" }})
		if err != nil {
			t.Fatal(err)
		}
		for i := range p.Rows {
			p.Rows[i].BaselineMS = 0
		}
		b, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		lines := l.Written()
		for _, l := range lines {
			delete(l, "baseline_ms")
		}
		return strings.ReplaceAll(string(b), repo, ""), lines
	}
	var said bytes.Buffer
	p, l := plan(&said)
	if said.String() != shellSaid {
		t.Errorf("a plan said %q, want %q once", said.String(), shellSaid)
	}
	if p0, l0 := plan(nil); p != p0 || !reflect.DeepEqual(l, l0) {
		t.Errorf("the plan or its ledger changed with Stderr:\n%s\n%v\nwant\n%s\n%v", p, l, p0, l0)
	}

	repo, q := fixture(t)
	fx, _, _, _ := fakes(repo, false)
	lines := q.Rows[1].Packet.Acceptance[:2]
	// Each line: the wait's reads, then the read after the line.
	fx.Clock, fx.Load = newJump(), &effects.FakeLoad{Series: []float64{99, 99, 20, 20, 99, 20}}
	said.Reset()
	fx.Stderr = &said
	BaselineOnMain(fx, "/root", lines)
	if said.String() != shellSaid+shellSaid {
		t.Errorf("a baseline of two lines that wait said %q, want %q twice", said.String(), shellSaid)
	}

	fx, _, _, _ = fakes(repo, false)
	fx.Clock, fx.Load = newJump(), &effects.FakeLoad{Series: []float64{99, 99, 20}}
	said.Reset()
	fx.Stderr = &said
	rp := &RowPlan{ID: "r1", Worktree: "/root/.claude/worktrees/r1", SessionID: "s1", Spawn: []string{"claude", "-p"}}
	RunRow(fx, &effects.FakeSpawner{}, &Staged{Path: rp.Worktree, Branch: "r1", Base: "main"}, rp, []byte("prompt"), RunOptions{Context: 1000, Wall: time.Hour})
	if want := "relay r1" + waitSaid; said.String() != want {
		t.Errorf("a spawn that waits said %q, want %q", said.String(), want)
	}
}

// endLoad is a load over the breaker's threshold whose read number at
// (from 1) calls end: a signal landing in that read.
type endLoad struct {
	at, n int
	end   func()
}

func (l *endLoad) Load() (float64, int, error) {
	if l.n++; l.n == l.at {
		l.end()
	}
	return 99, 16, nil
}

// trapCtx is a verb's trap context and the signal that ends it.
func trapCtx(t *testing.T) (context.Context, func()) {
	ctx, cancel := context.WithCancelCause(context.Background())
	t.Cleanup(func() { cancel(nil) })
	return ctx, func() { cancel(errors.New("signal:SIGTERM")) }
}

// TestLoadWait_TrapEndsIt: the trap's context (Effects.Ctx) ends a measured
// line's wait for the load. The line's error names the signal; no line
// starts, this one, a later one or one the memo holds; nothing is stored.
func TestLoadWait_TrapEndsIt(t *testing.T) {
	for _, at := range []int{1, 2, 3} { // before the wait's first poll, and in a poll
		repo, _ := fixture(t)
		fx, g, sh, _ := fakes(repo, false)
		g.Heads = map[string]string{"/root": "m0"}
		var signal func()
		fx.Ctx, signal = trapCtx(t)
		fx.Clock, fx.Load = newJump(), &endLoad{at: at, end: signal}
		b := newBound(fx, "/state", "/root")
		for _, line := range []string{"make check", "echo later"} {
			if exit, _, err := b.Run("/root", line, time.Hour); exit != -1 || err == nil || err.Error() != "signal:SIGTERM" {
				t.Errorf("read %d: %q = %d, %v; want unrun, signal:SIGTERM", at, line, exit, err)
			}
		}
		if calls := sh.Calls(); len(calls) != 0 {
			t.Errorf("read %d: lines started after the signal: %q", at, calls)
		}
		if b.memo == nil || fx.FS.Exists("/state/"+MemoFile) {
			t.Errorf("read %d: a memo written after the signal, or none to write", at)
		}
		if why, _ := b.stopReason(); why != "" {
			t.Errorf("read %d: the signal reads as the owner's stop %q", at, why)
		}
	}
}

// signalShell runs each line as one the trap's signal kills.
type signalShell struct{ signal func() }

func (s signalShell) Run(string, string, time.Duration) (int, string, error) {
	s.signal()
	return 143, "", nil
}

// TestLoadWait_KilledLineIsNotStored: a line that the signal killed is no
// measure of main: unrun, never a red in the memo.
func TestLoadWait_KilledLineIsNotStored(t *testing.T) {
	repo, _ := fixture(t)
	fx, g, _, _ := fakes(repo, false)
	g.Heads = map[string]string{"/root": "m0"}
	var signal func()
	fx.Ctx, signal = trapCtx(t)
	fx.Shell = signalShell{signal}
	b := newBound(fx, "/state", "/root")
	if _, _, err := b.Run("/root", "make check", time.Hour); err == nil || err.Error() != "signal:SIGTERM" {
		t.Errorf("the killed line's error %v, want signal:SIGTERM", err)
	}
	if fx.FS.Exists("/state/" + MemoFile) {
		t.Error("the killed line is in the memo")
	}
}

// TestLoadWait_OwnerStopWithTrap: with a trap's context the owner's stop
// ends the wait as it did, under its own name, and leaves the trap's
// context alone.
func TestLoadWait_OwnerStopWithTrap(t *testing.T) {
	repo, _ := fixture(t)
	fx, _, sh, _ := fakes(repo, false)
	fx.Ctx, _ = trapCtx(t)
	var b *boundShell
	fx.Clock, fx.Load = newJump(), &endLoad{at: 2, end: func() { b.stop("owner-stop", "stop") }}
	b = newBound(fx, "/state", "/root")
	if _, _, err := b.Run("/root", "make check", time.Hour); err == nil || err.Error() != "owner-stop" || len(sh.Calls()) != 0 {
		t.Errorf("the owner's stop in the wait: %v, calls %q", err, sh.Calls())
	}
	if fx.Ctx.Err() != nil {
		t.Error("the owner's stop ended the trap's context")
	}
}
