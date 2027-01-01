package gate

import (
	"os/exec"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// TestProbe_ErrorIsNotRemembered (review 1's TestRev1_NoMakeIsRemembered,
// as it must now end): a probe with make off the PATH is no answer, so it
// is not stored; with make back 23 hours later the merge asks again, finds
// `make check` and the red recipe refuses it.
func TestProbe_ErrorIsNotRemembered(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	w := newProbeWorld(t, redCheck, "PATH=/nonexistent; ", nil)
	if v := w.gateVerify(); v.Status != relay.CheckUnrun || !strings.Contains(v.BranchLast, "exit 127") {
		t.Fatalf("the gate's verify %s %q; want unrun, exit 127", v.Status, v.BranchLast)
	}
	w.prefix = ""
	w.clock.Advance(23 * time.Hour)
	sha, err := w.merge()
	w.untouched(t, sha, err, "aborted", "verify exit 2")
	if n := probes(w.lines); n != 2 {
		t.Errorf("%d probes, %q; want the merge to ask again", n, w.lines)
	}
}

// TestProbe_OldMemo (fix 1 item 2; review 1's F2): what a relay before
// this change stored for its probe, exit 0, 2 or 124, is no answer now:
// the probe runs, and the repository's own answer holds.
func TestProbe_OldMemo(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	for _, c := range []struct {
		old                      int
		makefile, status, detail string
	}{
		{0, "other: ; @exit 3\n", relay.CheckSkipped, ""}, // the old "make check", where none is true
		{2, redCheck, relay.CheckRed, ""},                 // the old none, where the check is red
		{effects.CutExit, "check: ; @true\n", relay.CheckGreen, "make check green"},
	} {
		w := newProbeWorld(t, c.makefile, "", nil)
		head := gitIn(t, w.root, "rev-parse", "HEAD")
		ts := w.clock.Now().UTC().Format(time.RFC3339)
		if err := night.LoadMemo(w.fx.FS, effects.StateDir(w.fx.Getenv)).Put(w.root, head, "make -n check >/dev/null 2>&1", night.MemoEntry{Exit: c.old, Status: relay.CheckRed, TS: ts, Limit: 60}); err != nil {
			t.Fatal(err)
		}
		w.clock.Advance(time.Hour)
		if v := w.gateVerify(); v.Status != c.status || probes(w.lines) != 1 {
			t.Errorf("old exit %d: the gate's verify %s %q, %d probes; want %s, the probe run", c.old, v.Status, v.BranchLast, probes(w.lines), c.status)
		}
		if c.status != relay.CheckRed {
			sha, err := w.merge()
			w.mergedAsMain(t, c.makefile, c.detail, sha, err)
		}
	}
}

// TestProbe_AnswersAreRemembered (fix 1 item 2): the two answers are kept,
// so a merge at the same head asks no second probe; an entry for the probe
// that holds no answer is a miss, and the probe runs again.
func TestProbe_AnswersAreRemembered(t *testing.T) {
	if _, err := exec.LookPath("make"); err != nil {
		t.Skip("no make")
	}
	for makefile, detail := range map[string]string{"": "", "other: ; @exit 3\n": "", "check: ; @true\n": "make check green"} {
		w := newProbeWorld(t, makefile, "", nil)
		w.gateVerify()
		sha, err := w.merge()
		w.mergedAsMain(t, makefile, detail, sha, err)
		if n := probes(w.lines); n != 1 {
			t.Errorf("%q: %d probes; want the merge to take the gate's answer", makefile, n)
		}
	}
	w := newProbeWorld(t, redCheck, "", nil)
	w.gateVerify()
	var probe string
	for _, l := range w.lines {
		if isProbe(l) {
			probe = l
		}
	}
	head := gitIn(t, w.root, "rev-parse", "HEAD")
	w.clock.Advance(time.Minute)
	ts := w.clock.Now().UTC().Format(time.RFC3339)
	if err := night.LoadMemo(w.fx.FS, effects.StateDir(w.fx.Getenv)).Put(w.root, head, probe, night.MemoEntry{Exit: 127, Last: "sh: make: command not found", Status: relay.CheckRed, TS: ts, Limit: 60}); err != nil {
		t.Fatal(err)
	}
	sha, err := w.merge()
	w.untouched(t, sha, err, "aborted", "verify exit 2")
	if n := probes(w.lines); n != 2 {
		t.Errorf("%d probes; want the entry with no answer a miss", n)
	}
}
