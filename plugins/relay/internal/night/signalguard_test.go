package night

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/testtime"
)

// Row 282, fix 1 item 4: review 1's F3, the guards of the bound shell
// that no TestLoadWait test held.

// pointIdle is the idle share; its read number at calls end.
type pointIdle struct {
	share float64
	at, n int
	end   func()
}

func (i *pointIdle) Idle() (float64, error) {
	if i.n++; i.n == i.at && i.end != nil {
		i.end()
	}
	return i.share, nil
}

// pointLoad reads series in turn, its last for ever; read number at calls
// end.
type pointLoad struct {
	series []float64
	at, n  int
	end    func()
}

func (l *pointLoad) Load() (float64, int, error) {
	v := l.series[min(l.n, len(l.series)-1)]
	if l.n++; l.n == l.at && l.end != nil {
		l.end()
	}
	return v, 16, nil
}

// TestLoadWait_SignalEachPoint (review 1's TestRev1_SignalEachPoint): a
// signal at each read of the load and of the idle share, the read between
// Close and Open before the line among them: the error is the signal's
// name, no line starts after it and nothing is stored; a line that had
// ended by itself keeps its own result.
func TestLoadWait_SignalEachPoint(t *testing.T) {
	for _, sig := range []string{"SIGTERM", "SIGINT", "SIGHUP"} {
		for _, c := range []struct {
			name           string
			loads          []float64
			share          float64
			loadAt, idleAt int
			runs           int // lines started at most
		}{
			{"first load read, high", []float64{99}, 0, 1, 0, 0},
			{"first load read, low", []float64{1}, 0, 1, 0, 0},
			{"first idle read", []float64{99}, 0, 0, 1, 0},
			{"first idle read, quiet", []float64{99}, 0.9, 0, 1, 0},
			{"a poll's load read", []float64{99}, 0, 3, 0, 0},
			{"the read in which the load falls", []float64{99, 99, 1}, 0, 3, 0, 0},
			{"a poll's idle read", []float64{99}, 0, 0, 3, 0},
			{"between Close and Open, idle read", []float64{40}, 0, 0, 1, 0},
			{"the load read after the line", []float64{1}, 0, 2, 0, 1},
			{"the idle read after the line", []float64{1, 40}, 0.9, 0, 1, 1},
		} {
			repo, _ := fixture(t)
			fx, g, sh, _ := fakes(repo, false)
			g.Heads = map[string]string{"/root": "m0"}
			ctx, cancel := context.WithCancelCause(context.Background())
			end := func() { cancel(errors.New("signal:" + sig)) }
			fx.Ctx = ctx
			fx.Clock, fx.Load = newJump(), &pointLoad{series: c.loads, at: c.loadAt, end: end}
			fx.Idle = &pointIdle{share: c.share, at: c.idleAt, end: end}
			b := newBound(fx, "/state", "/root")
			_, _, err := b.Run("/root", "make check", time.Hour)
			_, _, later := b.Run("/root", "echo later", time.Hour)
			if ctx.Err() == nil {
				t.Errorf("%s: the signal never came", c.name)
			}
			// A line that ended by itself before the signal is its own
			// result, judged and stored; every other is the signal's.
			own := c.runs > 0
			if len(sh.Calls()) > c.runs || !own && (err == nil || err.Error() != "signal:"+sig) || later == nil || later.Error() != "signal:"+sig {
				t.Errorf("%s %s: %d lines started, %v, later %v; want at most %d, the signal's", sig, c.name, len(sh.Calls()), err, later, c.runs)
			}
			if !own && fx.FS.Exists("/state/"+MemoFile) {
				t.Errorf("%s %s: a memo written after the signal", sig, c.name)
			}
			cancel(nil)
		}
	}
}

// askedCtx is a trap's context that tells, once, that its Err was read:
// the bound shell's first look at the trap, before the root's lock.
type askedCtx struct {
	context.Context
	once  sync.Once
	asked chan struct{}
}

func (c *askedCtx) Err() error {
	err := c.Context.Err()
	c.once.Do(func() { close(c.asked) })
	return err
}

// heldRoot is a bound shell over /root whose memo holds `make check`
// green, the trap's context ctx, and /root's lock held until the
// function returned is called.
func heldRoot(t *testing.T, ctx context.Context) (*boundShell, func()) {
	t.Helper()
	repo, _ := fixture(t)
	fx, g, _, _ := fakes(repo, false)
	g.Heads = map[string]string{"/root": "m0"}
	clock := newJump()
	fx.Clock, fx.Ctx = clock, ctx
	if err := LoadMemo(fx.FS, "/state").Put("/root", "m0", "make check", MemoEntry{Exit: 0, Status: "green", TS: clock.Now().UTC().Format(time.RFC3339), Limit: time.Hour.Seconds()}); err != nil {
		t.Fatal(err)
	}
	unlock, err := RootLock("/root")
	if err != nil {
		t.Fatal(err)
	}
	var once sync.Once
	release := func() { once.Do(unlock) }
	t.Cleanup(release)
	return newBound(fx, "/state", "/root"), release
}

type ran struct {
	exit int
	err  error
}

func runAsync(b *boundShell) <-chan ran {
	done := make(chan ran, 1)
	go func() {
		exit, _, err := b.Run("/root", "make check", time.Hour)
		done <- ran{exit, err}
	}()
	return done
}

// TestLoadWait_SignalBeforeTheRootLock: a line asked after the signal
// neither waits for the root's lock nor answers from the memo.
func TestLoadWait_SignalBeforeTheRootLock(t *testing.T) {
	ctx, cancel := context.WithCancelCause(context.Background())
	cancel(errors.New("signal:SIGTERM"))
	b, release := heldRoot(t, ctx)
	done := runAsync(b)
	select {
	case r := <-done:
		if r.err == nil || r.err.Error() != "signal:SIGTERM" || r.exit != -1 {
			t.Errorf("Run = %d, %v; want -1, signal:SIGTERM", r.exit, r.err)
		}
	case <-time.After(testtime.Scaled(2 * time.Second)):
		release()
		r := <-done
		t.Errorf("Run waited for the root's lock after the signal; then %d, %v", r.exit, r.err)
	}
}

// TestLoadWait_SignalWhileOnTheRootLock: a signal that lands while the
// line waits for the root's lock ends it there, the memo's answer unread.
func TestLoadWait_SignalWhileOnTheRootLock(t *testing.T) {
	inner, cancel := context.WithCancelCause(context.Background())
	defer cancel(nil)
	ctx := &askedCtx{Context: inner, asked: make(chan struct{})}
	b, release := heldRoot(t, ctx)
	done := runAsync(b)
	select {
	case <-ctx.asked: // past the look before the lock, and on it
	case <-time.After(testtime.Scaled(5 * time.Second)):
		t.Fatal("the bound shell never read the trap")
	}
	cancel(errors.New("signal:SIGINT"))
	release()
	if r := <-done; r.err == nil || r.err.Error() != "signal:SIGINT" || r.exit != -1 {
		t.Errorf("Run = %d, %v; want -1, signal:SIGINT, not the memo's answer", r.exit, r.err)
	}
}
