package night

import (
	"errors"
	"strings"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// TestProbe_PlanAgreesWithTheGate (row 282, fix 1 item 3): the plan's
// verify baseline shows a probe that gave no answer as unrun with its
// reason, as the gate's verify is, never as a repo with no verify line;
// the two answers are what they were.
func TestProbe_PlanAgreesWithTheGate(t *testing.T) {
	for _, c := range []struct {
		name     string
		probe    effects.ShellResult
		status   string // "" for no verify line
		reason   string
		measured bool
	}{
		{"make missing", effects.ShellResult{Exit: 127, Last: "sh: make: command not found"}, relay.CheckUnrun, "`make -n check` gave no answer: exit 127: sh: make: command not found", false},
		{"a missing prerequisite", effects.ShellResult{Exit: 2, Last: "make: *** No rule to make target 'gen.txt', needed by 'check'.  Stop."}, relay.CheckUnrun, "exit 2: make: *** No rule to make target 'gen.txt', needed by 'check'.", false},
		{"cut", effects.ShellResult{Exit: effects.CutExit}, relay.CheckUnrun, "`make -n check` did not finish: exit 124", false},
		{"killed", effects.ShellResult{Exit: 143}, relay.CheckUnrun, "`make -n check` did not finish: exit 143", false},
		{"cannot start", effects.ShellResult{Exit: -1, Err: errors.New("the probe could not start")}, relay.CheckUnrun, "the probe could not start", false},
		{"no rule for check", effects.ShellResult{Exit: 2, Last: noRule4}, "", "", false},
		{"no makefile", effects.ShellResult{Exit: 3, Last: noMakefile}, "", "", false},
		{"make check", effects.ShellResult{}, relay.CheckGreen, "", true},
	} {
		t.Run(c.name, func(t *testing.T) {
			sh := &effects.FakeShell{Results: map[string]effects.ShellResult{verifyProbe: c.probe}}
			got := verifyBaseline(sh, "/root", "auto", "")
			switch {
			case c.status == "" && got != nil:
				t.Fatalf("verifyBaseline = %+v; want no verify line", got)
			case c.status == "":
				return
			case got == nil:
				t.Fatalf("verifyBaseline = nil; want %s %q", c.status, c.reason)
			}
			if got.Status != c.status || !strings.Contains(got.MainLast, c.reason) {
				t.Errorf("verifyBaseline = %s %q; want %s with %q", got.Status, got.MainLast, c.status, c.reason)
			}
			if c.status == relay.CheckUnrun && (got.Name != "auto" || got.MainExit != -1) {
				t.Errorf("the unrun baseline %+v; want the queue's verify, exit -1", got)
			}
			if ran := len(sh.Calls()) > 1; ran != c.measured {
				t.Errorf("calls %q; want a line measured: %v", sh.Calls(), c.measured)
			}
		})
	}
}
