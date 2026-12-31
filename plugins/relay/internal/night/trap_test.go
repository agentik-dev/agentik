package night

import (
	"context"
	"os"
	"sync/atomic"
	"syscall"
	"testing"
	"testing/synctest"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

func TestTrapStopJoinsHandlerAndDrains(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		reg := &effects.Groups{}
		killing, release := make(chan struct{}), make(chan struct{})
		reg.Add(effects.Group{Pgid: 7}, func(sig os.Signal) error {
			if sig == syscall.SIGTERM {
				close(killing)
				<-release
			}
			return nil
		})
		ch := make(chan os.Signal, 1)
		ctx, stop := trapSignals(context.Background(), reg, ch, func() {})
		ch <- syscall.SIGTERM
		<-killing
		done := make(chan struct{})
		go func() {
			stop()
			close(done)
		}()
		synctest.Wait()
		if ctx.Err() != nil {
			t.Error("normal cancellation overtook the handler")
		}
		close(release)
		<-ctx.Done()
		synctest.Wait()
		select {
		case <-done:
			t.Error("stop returned with a live group")
		default:
		}
		reg.Done(7)
		<-done
		stop()
		if got := Signalled(ctx); got != "signal:SIGTERM" {
			t.Fatalf("cause = %q", got)
		}
	})
}

func TestTrapBufferedSignalAtStop(t *testing.T) {
	ch := make(chan os.Signal, 1)
	ch <- syscall.SIGHUP
	ctx, stop := trapSignals(context.Background(), nil, ch, func() {})
	stop()
	if got := Signalled(ctx); got != "signal:SIGHUP" {
		t.Fatalf("cause = %q", got)
	}
}

func TestTrapStopWithoutSignal(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		reg := &effects.Groups{}
		reg.Add(effects.Group{Pgid: 7}, func(os.Signal) error {
			t.Error("unexpected signal on ordinary stop")
			return nil
		})
		start := time.Now()
		ch := make(chan os.Signal, 1)
		var calls atomic.Int32
		ctx, stop := trapSignals(context.Background(), reg, ch, func() { calls.Add(1) })
		go stop()
		stop()
		synctest.Wait()
		if ctx.Err() != context.Canceled || Signalled(ctx) != "" || calls.Load() != 1 {
			t.Fatalf("cause %v, unsubscribe count %d", context.Cause(ctx), calls.Load())
		}
		if time.Since(start) != 0 {
			t.Error("ordinary stop drained a live group")
		}
	})
}

func TestTrapStopWaitsForEscalation(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		reg := &effects.Groups{}
		signals := make(chan os.Signal, 2)
		reg.Add(effects.Group{Pgid: 7}, func(sig os.Signal) error {
			signals <- sig
			return nil
		})
		ch := make(chan os.Signal, 1)
		ch <- syscall.SIGINT
		ctx, stop := trapSignals(context.Background(), reg, ch, func() {})
		<-ctx.Done()
		stop()
		if len(signals) != 2 || <-signals != syscall.SIGTERM || <-signals != syscall.SIGKILL {
			t.Fatal("stop returned before escalation")
		}
		if Signalled(ctx) != "signal:SIGINT" {
			t.Fatalf("unexpected cause %v", context.Cause(ctx))
		}
	})
}
