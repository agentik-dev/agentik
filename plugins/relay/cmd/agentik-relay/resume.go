package main

import (
	"context"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
)

// resumeVerb is `agentik-relay resume [<row>]`: with a row, `claude --resume
// <uuid>` printed and run (interactively, by exec) in the tree git lists at
// <root>/.claude/worktrees/<row>, the uuid its newest Claude Code
// transcript's; a row with no branch, tree or transcript gets the picker,
// `claude --resume`, in the root (resumeDoor). The ledger's session_id and
// worktree are only printed, never run (AR22 act 3, ADV13-8). With none,
// the latest night's resume lines. Exit 2 for a row with no sitting (the
// ledger may refuse, never direct).
func resumeVerb(args []string, stdout, stderr io.Writer) int {
	// The run guard (ADV10-18): a sitting never resumes one, as `agentik-relay run`.
	if night.Nested(getenv) {
		fmt.Fprintf(stderr, "relay resume: %v\n", night.ErrNested)
		return exitUsage
	}
	f, row, err := flagSet(args, nil, []string{"--json"}, true)
	if err != nil {
		fmt.Fprintf(stderr, "relay resume: %v\nusage: agentik relay resume [<row>]\n", err)
		return exitUsage
	}
	if recordsRefused(stderr) { // rr6 R2: before the pid file
		return exitUsage
	}
	// A refused resume prints the line it would exec (as --print does), so
	// the owner's door stays obvious (AR21 act 2).
	release, code := holdPid("resume", stderr, func() {
		if row == "" {
			return
		}
		state, _ := stateAndNight(f)
		if lines, err := effects.NewLedger(state, effects.SystemClock{}, "").Lines(); err == nil {
			if session, tree := resumeTarget(lines, row); session != "" && tree != "" {
				if dir, argv, err := resumeDoor(effectsFor(state, "").Git, row); err == nil {
					printResume(stdout, dir, argv, session, tree)
				}
			}
		}
	})
	if release == nil {
		return code
	}
	defer release()
	_, stop := night.Trap(context.Background(), &effects.Groups{}) // measures nothing; exec resets it
	defer stop()
	state, n := stateAndNight(f)
	lines, err := effects.NewLedger(state, effects.SystemClock{}, "").Lines()
	if err != nil {
		fmt.Fprintf(stderr, "relay resume: the ledger: %v\n", err)
		return exitUsage
	}
	if row == "" {
		r := night.BuildReport(lines, n, effects.OSGit{}) // a hand-merged row has no resume (AR56)
		if f["--json"] != "" {
			if !writeJSON(stdout, stderr, map[string]any{"night": n, "resume": r.Resume}) {
				return exitUsage
			}
			return exitOK
		}
		switch {
		case n == "":
			fmt.Fprintln(stdout, "no night yet")
		case len(r.Resume) == 0:
			fmt.Fprintf(stdout, "night %s: nothing to resume\n", n)
		default:
			fmt.Fprintf(stdout, "night %s: %d red or failed row(s) to resume\n", n, len(r.Resume))
		}
		for _, l := range r.Resume {
			fmt.Fprintln(stdout, l)
		}
		return exitOK
	}
	session, tree := resumeTarget(lines, row)
	if session == "" || tree == "" {
		fmt.Fprintf(stderr, "relay resume: row %s: no session in the ledger\n", row)
		return exitUsage
	}
	dir, argv, err := resumeDoor(effectsFor(state, "").Git, row)
	if err != nil {
		fmt.Fprintf(stderr, "relay resume: row %s: %v\n", row, err)
		return exitUsage
	}
	printResume(stdout, dir, argv, session, tree)
	if err := execResume(dir, argv); err != nil {
		fmt.Fprintf(stderr, "relay resume: %v\n", err)
		return exitUsage
	}
	return exitOK
}

// resumeTarget is row's last sitting's session and its worktree, from the
// ledger's lines; "" when there is none. They are claims: resume prints
// them and refuses a row with none, never execs them (AR22 act 3).
func resumeTarget(lines []map[string]any, row string) (session, tree string) {
	for _, l := range lines {
		if l["row"] != row {
			continue
		}
		switch l["event"] {
		case "sitting":
			session, _ = l["session_id"].(string)
		case "stage":
			tree, _ = l["worktree"].(string)
		}
	}
	return session, tree
}

// resumeLine is the line resume execs: `cd <dir> && claude --resume [<uuid>]`.
func resumeLine(dir string, argv []string) string {
	return fmt.Sprintf("cd %s && %s", night.TildeQuote([]string{dir}, getenv("HOME")), night.Quote(argv))
}

// printResume prints the line resume execs, then the ledger's claim,
// quoted, as a claim only.
func printResume(w io.Writer, dir string, argv []string, session, tree string) {
	fmt.Fprintln(w, resumeLine(dir, argv))
	fmt.Fprintf(w, "  the ledger's claim (printed, never run): session %q in %q\n", session, tree)
}

// resumeDoor is the dir and argv resume execs for row, from git and
// Claude Code's store alone (AR22 act 3, ADV13-8): the root is the pinned
// git's for this directory; a row with a branch whose tree `git worktree
// list` holds at exactly <root>/.claude/worktrees/<row> (its real path
// that one, no link) and whose store holds a transcript gets `claude
// --resume <uuid>` there, the newest's; any other row the picker,
// `claude --resume`, in the root.
func resumeDoor(g effects.Git, row string) (string, []string, error) {
	wd, err := os.Getwd()
	if err != nil {
		return "", nil, err
	}
	root, err := g.Root(wd)
	if err != nil || root == "" {
		return "", nil, fmt.Errorf("the root: %v", err)
	}
	picker := []string{"claude", "--resume"}
	if row == "" || row != filepath.Base(row) || row == "." || row == ".." || strings.HasPrefix(row, "-") {
		return root, picker, nil
	}
	if ok, err := g.BranchExists(root, row); err != nil || !ok {
		return root, picker, nil
	}
	wts, err := g.Worktrees(root)
	if err != nil {
		return root, picker, nil
	}
	want := filepath.Join(root, ".claude", "worktrees", row)
	realRoot, err := filepath.EvalSymlinks(root)
	if err != nil {
		return root, picker, nil
	}
	for _, wt := range wts {
		if filepath.Clean(wt.Path) != want {
			continue
		}
		tree, err := filepath.EvalSymlinks(want)
		if err != nil || tree != filepath.Join(realRoot, ".claude", "worktrees", row) {
			return root, picker, nil
		}
		if id := newestTranscript(getenv("HOME"), tree); id != "" {
			return tree, []string{"claude", "--resume", id}, nil
		}
	}
	return root, picker, nil
}

// transcriptID is a Claude Code transcript's stem: a lowercase UUID.
var transcriptID = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

var projectSeparator = regexp.MustCompile(`[^A-Za-z0-9]`)

// newestTranscript is the session id of the newest transcript Claude Code
// keeps for dir under home: <home>/.claude/projects/<dir, each character
// not a letter or digit a '-'>/<uuid>.jsonl, a regular file, the latest
// modified (a tie: the greater name); "" when there is none. A stem that
// is not a UUID is never read as one.
func newestTranscript(home, dir string) string {
	if home == "" {
		return ""
	}
	store := filepath.Join(home, ".claude", "projects", projectSeparator.ReplaceAllString(dir, "-"))
	entries, err := os.ReadDir(store)
	if err != nil {
		return ""
	}
	var best string
	var at time.Time
	for _, e := range entries {
		id, ok := strings.CutSuffix(e.Name(), ".jsonl")
		if !ok || !transcriptID.MatchString(id) || !e.Type().IsRegular() {
			continue
		}
		info, err := e.Info()
		if err != nil {
			continue
		}
		if m := info.ModTime(); best == "" || m.After(at) || (m.Equal(at) && id > best) {
			best, at = id, m
		}
	}
	return best
}
