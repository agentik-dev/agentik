package relay

import (
	"fmt"
	"path/filepath"
	"slices"
	"strings"
)

// Mark is one check a gathered gate marks: the `check` and the `status`
// its `gate` event carries, and N an acceptance line's number, from 1.
type Mark struct {
	Check, Status string
	N             int
}

// Marks is the checks of a gathered gate in the order the gate marks them,
// each with the status its `gate` event carries (AR45): branch (only when
// the tree is off it), exit, commit, clean, origin, touch, the
// orchestrator's charter, queue and merges, packet-source, each acceptance
// line and verify. A check the gather skipped (g.Skipped) reads skipped.
// The ledger carries the orchestrator's three only for an orchestrator
// sitting and packet-source only with a packets source, and none of the
// four is red without one. None for a gate that did not gather.
func (g Gate) Marks() []Mark {
	if !g.Gathered {
		return nil
	}
	var out []Mark
	mark := func(name string, ok bool) {
		s := CheckGreen
		switch {
		case slices.Contains(g.Skipped, name):
			s = CheckSkipped
		case !ok:
			s = CheckRed
		}
		out = append(out, Mark{Check: name, Status: s})
	}
	if g.OffBranch {
		out = append(out, Mark{Check: "branch", Status: CheckRed})
	}
	mark("exit", g.ResultSeen && g.ExitOK)
	mark("commit", g.Commit)
	mark("clean", g.Clean)
	mark("origin", g.OriginSame)
	mark("touch", len(g.Outside) == 0)
	mark("charter", !g.NoCharter)
	mark("queue", !g.QueueInvalid)
	mark("merges", !g.Unproven)
	mark("packet-source", !g.PacketDiffers)
	for i, c := range g.Lines {
		out = append(out, Mark{Check: "acceptance", Status: c.Status, N: i + 1})
	}
	if c := g.Verify; c != nil {
		out = append(out, Mark{Check: "verify", Status: c.Status})
	}
	return out
}

// RedChecks lists the names of what Decide does not pass in a gathered g
// (AR45). First every check of Marks whose status is none of green,
// same-as-main and skipped (a red one, and an unrun line), in the order the
// gate marks them, each the `check` its own `gate` event carries (two such
// acceptance lines are `acceptance` twice); then the two with no `gate`
// event behind them: `main-moved` when the base moved, `orphans` when the
// sweep killed any. Empty, never nil, when there is none or the gate did
// not gather. The `sitting` line's `gate.red` uses these names.
func (g Gate) RedChecks() []string {
	red := []string{}
	for _, m := range g.Marks() {
		if !passes(m.Status) {
			red = append(red, m.Check)
		}
	}
	if g.Gathered && g.MainMoved {
		red = append(red, string(MainMoved))
	}
	if g.Gathered && g.Orphans > 0 {
		red = append(red, string(Orphans))
	}
	return red
}

// Cause is the first fact behind each check Red names in g (AR62 act 1):
// each check once, in Red's order, joined by "; ", a path or a last line
// clipped to 60 runes, after its root is written `.` and HOME `~`, and the
// whole to 200. An acceptance line's first
// failing one speaks for it, `(+<n> more)` counting the others; its shell
// is never in it. "" when Red names none. The gate's end line carries it
// as `cause` and the `sitting` line's gate object uses it too.
// the reason stays the stop reason.
func (g Gate) Cause(home string) string {
	var parts []string
	if g.Remote != "" { // AR88: the remote's read stopped the gate
		parts = append(parts, "ls-remote: "+string(g.Remote))
	}
	named := map[string]bool{}
	for _, check := range g.RedChecks() {
		if !named[check] {
			named[check] = true
			parts = append(parts, causeOf(g, check, home))
		}
	}
	return clip(strings.Join(parts, "; "), 200)
}

// causeOf is the first fact of one check Red named in g.
func causeOf(g Gate, check, home string) string {
	switch check {
	case "branch":
		return "branch: off the row's branch"
	case "exit":
		if !g.ResultSeen {
			return "exit: no result event"
		}
		return "exit: is_error"
	case "commit":
		return "commit: none"
	case "clean":
		if g.Dirty == 1 {
			return "clean: 1 path"
		}
		return fmt.Sprintf("clean: %d paths", g.Dirty)
	case "origin":
		return "origin: a remote moved"
	case "touch":
		return "touch: " + clip(shown(g, home, g.Outside[0]), 60) + " outside may touch" + more(len(g.Outside)-1)
	case "charter":
		return "charter: none"
	case "queue":
		return "queue: invalid at the head"
	case "merges":
		return "merges: unproven"
	case "packet-source":
		return "packet-source: differs at the head"
	case "acceptance":
		first, n := -1, 0
		for i, c := range g.Lines {
			if !passes(c.Status) {
				if first < 0 {
					first = i
				}
				n++
			}
		}
		c := g.Lines[first]
		if c.Status == CheckUnrun {
			return fmt.Sprintf("acceptance %d: unrun", first+1) + more(n-1)
		}
		return fmt.Sprintf("acceptance %d: last %q, want %s", first+1, clip(shown(g, home, c.BranchLast), 60), c.Expect) + more(n-1)
	case "verify":
		switch c := g.Verify; {
		case c.Cut > 0:
			return fmt.Sprintf("verify: exit 124, cut at %d s", c.Cut)
		case c.Status == CheckUnrun:
			return "verify: unrun"
		default:
			return fmt.Sprintf("verify: exit %d, last %q", c.BranchExit, clip(shown(g, home, c.BranchLast), 60))
		}
	case string(MainMoved):
		main := g.Main
		if len(main) > 12 {
			main = main[:12]
		}
		return "main-moved: main at " + main
	case string(Orphans):
		return fmt.Sprintf("orphans: %d swept", g.Orphans)
	}
	return check
}

// shown is s with the row's root (the tree's, above .claude/worktrees)
// written `.` and then HOME `~`, as report's Markdown writes them, before
// any clip, so no clip leaves a fragment of either (AR62 fix round, F1;
// relay-r1 §14 D18).
func shown(g Gate, home, s string) string {
	wts := filepath.Dir(filepath.Clean(g.Worktree))
	if root := filepath.Dir(filepath.Dir(wts)); g.Worktree != "" && filepath.Base(wts) == "worktrees" &&
		filepath.Base(filepath.Dir(wts)) == ".claude" && root != "/" {
		s = strings.ReplaceAll(s, root, ".")
	}
	if home = filepath.Clean(home); home != "." && home != "/" {
		s = strings.ReplaceAll(s, home, "~")
	}
	return s
}

// more is ` (+<n> more)`, or "" when n is none.
func more(n int) string {
	if n <= 0 {
		return ""
	}
	return fmt.Sprintf(" (+%d more)", n)
}

// clip is s cut to n runes, `...` marking the cut: a copy of night's
// unexported clip (AR62 act 1).
func clip(s string, n int) string {
	r := []rune(s)
	if len(r) <= n {
		return s
	}
	return string(r[:n-3]) + "..."
}
