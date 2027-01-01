package gate

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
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

// TestLoadWait_NoMergeUnverified: a signal in the wait before the merge's
// probe for its verify line refuses the merge. Unresolved is not none: a
// repo whose verify line never ran is not merged into.
func TestLoadWait_NoMergeUnverified(t *testing.T) {
	w := newWorld(t)
	write(t, w.root, "Makefile", "check: ; @echo ok\n")
	gitIn(t, w.root, "add", ".")
	gitIn(t, w.root, "commit", "-qm", "a check")
	st := w.stage(t, "a.txt", "history/sittings/2026-09-22-1.md")
	res, why, g, err := Run(w.fx, st, pk([]string{"a.txt"}), nil, seen, Verify{Name: "auto"})
	if res != relay.GreenResult {
		t.Fatalf("Run = %s %s %v", res, why, err)
	}
	st.Unlock()
	before := gitIn(t, w.root, "rev-parse", "HEAD")
	lines := signalInWait(t, w)
	w.fx.Identity = func() (string, string) { return "t", "t@t" }
	if sha, err := MergeIfGreen(w.fx, w.root, g, "a1", "auto"); err == nil || !strings.Contains(err.Error(), "signal:SIGTERM") {
		t.Errorf("MergeIfGreen = %q, %v; want the signal's refusal", sha, err)
	}
	if head := gitIn(t, w.root, "rev-parse", "HEAD"); head != before || len(*lines) != 0 {
		t.Errorf("main moved %s to %s, lines %q", before, head, *lines)
	}
}
