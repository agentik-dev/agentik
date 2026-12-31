package main

import (
	"fmt"
	"io"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
)

// reportVerb is `agentik-relay report [--night D] [--write PATH] [--json]`: the
// morning read from the ledger, as markdown (the root written `.`, home
// `~`); --write puts it at PATH relative to this repo (D18), the only write
// into a repo. A night with no `night-open` line takes its state from its
// status (TakeStatus): `planning`, or its mark's end (AR60 act 2).
func reportVerb(args []string, stdout, stderr io.Writer) int {
	f, _, err := flagSet(args, valueFlags["report"], []string{"--json"}, false)
	if err != nil {
		fmt.Fprintf(stderr, "relay report: %v\nusage: relay report [--night D] [--write PATH] [--json]\n", err)
		return exitUsage
	}
	state, n := stateAndNight(f)
	lines, err := effects.NewLedger(state, effects.SystemClock{}, "").Lines()
	if err != nil {
		fmt.Fprintf(stderr, "relay report: the ledger: %v\n", err)
		return exitUsage
	}
	r := night.BuildReport(lines, n, effects.OSGit{})        // a hand merge read from git (AR56)
	r.TakeStatus(night.ReadStatus(effects.OSFS{}, state, n)) // a night with no night-open line: its status's state (AR60 act 2)
	if f["--json"] != "" {
		if !writeJSON(stdout, stderr, r) {
			return exitUsage
		}
		return exitOK
	}
	md := night.Markdown(r, night.RootOf(lines, n), getenv("HOME"))
	if rel := f["--write"]; rel != "" {
		repo, err := toplevel()
		if err != nil || repo == "" {
			fmt.Fprintf(stderr, "relay report: --write needs a repo: %v\n", err)
			return exitUsage
		}
		if _, err := night.WriteReport(effects.OSFS{}, repo, rel, md); err != nil {
			fmt.Fprintf(stderr, "relay report: %v\n", err)
			return exitUsage
		}
		fmt.Fprintf(stdout, "relay report: wrote %s\n", rel)
		return exitOK
	}
	stdout.Write(md)
	return exitOK
}
