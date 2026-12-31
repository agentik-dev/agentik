package main

import (
	"fmt"
	"io"
	"path/filepath"
	"strings"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
)

// clean is `agentik-relay clean --merged|--stale [--json]` (§8, §9): --merged
// removes each worktree under the root's .claude/worktrees/ whose branch
// is an ancestor of main, unless its stage lock has a live holder
// (night.LiveHolder, AR66: a paused row's tree is at its cut); --stale removes each stage lock whose holder is
// gone (a dead or restarted pid, R6 §4) and the worktree it held when that
// worktree's tip equals its cut (the stage line's head_before) and its
// row's last exit line is not the account's stop (run 10 ruling 1),
// printing each path. Never forced (a dirty worktree stays, named), never the
// working tree it runs in, and never a branch. Exit 0 when every candidate
// went, 1 when one stayed, 2 when called wrongly.
func clean(args []string, stdout, stderr io.Writer) int {
	merged, stale, asJSON, bad := false, false, false, false
	for _, a := range args {
		switch a {
		case "--merged":
			merged = true
		case "--stale":
			stale = true
		case "--json":
			asJSON = true
		default:
			bad = true
		}
	}
	if !merged && !stale || bad {
		fmt.Fprintln(stderr, "usage: relay clean --merged|--stale [--json]")
		return exitUsage
	}
	type kept struct {
		Path string `json:"path"`
		Why  string `json:"why"`
	}
	out := struct {
		Removed []string `json:"removed"`
		Kept    []kept   `json:"kept"`
		Locks   []string `json:"locks,omitempty"`
	}{[]string{}, []kept{}, nil}
	repo, err := toplevel()
	if err != nil || repo == "" {
		repo = "."
	}
	fx := effectsFor(effects.StateDir(getenv), "")
	code := exitOK
	root, err := fx.Git.Root(repo)
	w := fx.Git
	var wts []effects.Worktree
	if err == nil {
		wts, err = w.Worktrees(root)
	}
	if err != nil {
		fmt.Fprintf(stderr, "relay clean: %v\n", err)
		return exitUsage
	}
	here, _ := filepath.Abs(repo)
	under := filepath.Join(root, ".claude", "worktrees") + string(filepath.Separator)
	held := map[string]bool{} // the stale locks' worktrees
	if stale {
		gone, err := night.ReapStale(fx)
		if err != nil {
			fmt.Fprintf(stderr, "relay clean: %v\n", err)
			code = exitRed
		}
		for _, h := range gone {
			out.Locks = append(out.Locks, h.Worktree)
			held[filepath.Clean(h.Worktree)] = true
		}
	}
	var lines []map[string]any
	if stale && fx.Ledger != nil {
		lines, _ = fx.Ledger.Lines()
	}
	for _, wt := range wts {
		if !strings.HasPrefix(wt.Path, under) || wt.Branch == "" {
			continue
		}
		switch {
		case stale && held[filepath.Clean(wt.Path)]:
			if r := night.AccountKept(lines, filepath.Base(wt.Path)); r != "" {
				out.Kept = append(out.Kept, kept{wt.Path, "its last exit was the account's stop (" + string(r) + "): kept for the next attempt"})
				code = exitRed
				continue
			}
			st := night.StagedFromLedger(lines, filepath.Base(wt.Path))
			tip, err := fx.Git.Head(wt.Path)
			if st == nil || st.Path != wt.Path || err != nil || tip != st.HeadBefore {
				out.Kept = append(out.Kept, kept{wt.Path, "its tip is not its cut: commits past the stage"})
				code = exitRed
				continue
			}
		case !merged:
			continue
		default:
			if anc, err := fx.Git.IsAncestor(root, wt.Branch, "main"); err != nil || !anc {
				continue
			}
			if h, live := night.LiveHolder(fx.Procs, wt.Path); live { // a paused row's tree (AR66 ruling 4)
				out.Kept = append(out.Kept, kept{wt.Path, fmt.Sprintf("its stage lock is held by pid %d", h.Pid)})
				code = exitRed
				continue
			}
		}
		if wt.Path == here {
			out.Kept = append(out.Kept, kept{wt.Path, "the working tree clean runs in"})
			code = exitRed
			continue
		}
		if err := w.WorktreeRemove(root, wt.Path); err != nil {
			out.Kept = append(out.Kept, kept{wt.Path, err.Error()})
			code = exitRed
			continue
		}
		out.Removed = append(out.Removed, wt.Path)
	}
	if asJSON {
		if !writeJSON(stdout, stderr, out) {
			return exitUsage
		}
	} else {
		for _, p := range out.Locks {
			fmt.Fprintln(stdout, "lock "+p)
		}
		for _, p := range out.Removed {
			fmt.Fprintln(stdout, p)
		}
		for _, k := range out.Kept {
			fmt.Fprintf(stderr, "relay clean: kept %s: %s\n", k.Path, k.Why)
		}
	}
	return code
}
