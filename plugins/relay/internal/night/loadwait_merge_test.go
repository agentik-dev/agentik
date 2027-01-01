package night_test

import (
	"bytes"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/gate"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/queue"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// advancing is a clock whose every wait passes at once.
type advancing struct{ *effects.StepClock }

func (c advancing) After(d time.Duration) <-chan time.Time {
	ch := c.StepClock.After(d)
	c.Advance(d)
	return ch
}

// TestLoadWait_RefusedMergeInANight: a merge-on-green row whose merge the
// load kept from its verify probe is not merged: main stays, the row has no
// merge sha, the run's output and the `merge` line name the reason, and the
// report lists it as waiting on a hand merge.
func TestLoadWait_RefusedMergeInANight(t *testing.T) {
	w, q, by := nightWorld(t, spec{id: "r1", echo: "ok", fixture: "ok.jsonl", merge: "merge-on-green"})
	o := w.opts(t, by)
	var out bytes.Buffer
	o.Out = &out
	main := gitIn(t, w.root, "rev-parse", "main")
	o.Merge = func(r queue.Row, g relay.Gate) (string, error) {
		fx := w.fx
		fx.Clock, fx.Load = advancing{&effects.StepClock{T: fx.Clock.Now()}}, &effects.FakeLoad{Series: []float64{99}}
		return gate.MergeIfGreen(fx, w.root, g, r.ID, "auto")
	}
	n := runNight(t, w, q, o)
	if sha := n.Sittings["r1"].MergeSHA; sha != "" || gitIn(t, w.root, "rev-parse", "main") != main || states(n) != "r1=green" {
		t.Fatalf("merge sha %q, main moved from %s, or %s", sha, main, states(n))
	}
	const why = "merge r1: the verify line's probe: load"
	if l := lastOf(w.ledger.Written(), "merge"); l["result"] != "aborted" || l["detail"] != why || !strings.Contains(out.String(), "relay r1: merge: "+why) {
		t.Errorf("the merge line %v, the output\n%s\nwant both to say %q", l, out.String(), why)
	}
	lines, err := w.ledger.Lines()
	if err != nil {
		t.Fatal(err)
	}
	r := night.BuildReport(lines, n.ID)
	if len(r.Merged) != 0 || len(r.Waiting) != 1 || !strings.HasPrefix(r.Waiting[0], "r1 ") {
		t.Errorf("the report: merged %v, waiting %v; want r1 waiting", r.Merged, r.Waiting)
	}
}
