package night

import (
	"sync"
	"syscall"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// rowGuard serializes the watchdog, stream and wall timer. Only the first
// stop wins. Once Wait returns, finish disarms and joins both timers.
type rowGuard struct {
	proc  effects.Process
	clock effects.Clock
	grace time.Duration
	done  chan struct{}

	mu     sync.Mutex
	reason relay.StopReason
	exited bool
	timers sync.WaitGroup
}

func guardRow(proc effects.Process, clock effects.Clock, wall, grace time.Duration) *rowGuard {
	if clock == nil {
		clock = effects.SystemClock{}
	}
	g := &rowGuard{proc: proc, clock: clock, grace: grace, done: make(chan struct{})}
	g.after(wall, func() { g.terminate(relay.WallClock) })
	return g
}

func (g *rowGuard) after(d time.Duration, fire func()) {
	tick := g.clock.After(d)
	g.timers.Go(func() {
		select {
		case <-tick:
			fire()
		case <-g.done:
		}
	})
}

func (g *rowGuard) claim(reason relay.StopReason, stop func()) bool {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.exited || g.reason != "" {
		return false
	}
	g.reason = reason
	stop()
	return true
}

func (g *rowGuard) terminate(reason relay.StopReason) {
	g.claim(reason, func() {
		g.proc.Signal(syscall.SIGTERM)
		g.after(g.grace, func() {
			g.mu.Lock()
			defer g.mu.Unlock()
			if !g.exited {
				g.proc.Signal(syscall.SIGKILL)
			}
		})
	})
}

func (g *rowGuard) finish() relay.StopReason {
	g.mu.Lock()
	g.exited = true
	close(g.done)
	g.mu.Unlock()
	g.timers.Wait()
	return g.reason
}
