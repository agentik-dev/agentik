package night

import (
	"os"
	"slices"
	"syscall"
	"testing"
	"testing/synctest"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

type signalLog struct {
	effects.Process
	got []os.Signal
}

func (p *signalLog) Signal(s os.Signal) error {
	p.got = append(p.got, s)
	return nil
}

func TestRowWallAndGrace(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p, clock := &signalLog{}, &effects.StepClock{}
		g := guardRow(p, clock, time.Hour, time.Minute)
		clock.Advance(time.Hour)
		synctest.Wait()
		if !slices.Equal(p.got, []os.Signal{syscall.SIGTERM}) {
			t.Fatalf("at wall: %v", p.got)
		}
		g.terminate(relay.CeilingKill)
		clock.Advance(time.Minute)
		synctest.Wait()
		if reason := g.finish(); reason != relay.WallClock || !slices.Equal(p.got, []os.Signal{syscall.SIGTERM, syscall.SIGKILL}) {
			t.Fatalf("after grace: %v, %v", reason, p.got)
		}
	})
}

func TestRowExitDisarmsKill(t *testing.T) {
	p, clock := &signalLog{}, &effects.StepClock{}
	g := guardRow(p, clock, time.Hour, time.Minute)
	g.terminate(relay.CeilingKill)
	g.finish()
	clock.Advance(2 * time.Hour)
	if !slices.Equal(p.got, []os.Signal{syscall.SIGTERM}) {
		t.Fatalf("signals: %v", p.got)
	}
}

func TestExitedRowRejectsLateWatchdog(t *testing.T) {
	g := guardRow(&signalLog{}, &effects.StepClock{}, time.Hour, time.Minute)
	g.finish()
	if g.claim(relay.HelperStorm, func() { t.Fatal("group signalled after exit") }) {
		t.Fatal("late watchdog claimed an exited row")
	}
}
