package main

import (
	"context"
	"fmt"
	"io"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/gate"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/packet"
	"github.com/agentik-dev/agentik-relay/internal/queue"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// runReport is one row of `run --json`: its spawn line and hashes, and
// after the night its sitting, log and resume line.
type runReport struct {
	Row        string           `json:"row"`
	Spawn      []string         `json:"spawn"`
	Worktree   string           `json:"worktree"`
	SessionID  string           `json:"session_id"`
	PromptHash string           `json:"prompt_hash"`
	RulesHash  string           `json:"rules_hash"`
	State      relay.State      `json:"state,omitempty"`
	Reason     relay.StopReason `json:"reason,omitempty"`
	Log        string           `json:"log,omitempty"`
	Resume     string           `json:"resume,omitempty"`
}

// runOutput is `run --json`: the night, how it stopped, each row, the
// resume lines.
type runOutput struct {
	Night  string      `json:"night"`
	State  string      `json:"state"`
	Reason string      `json:"reason"`
	Rows   []runReport `json:"rows"`
	Resume []string    `json:"resume"`
	Error  string      `json:"error,omitempty"`
}

// newTmux is the machine's tmux on the relay's own socket under state
// (AR25 act 2; a socket refused leaves tmux absent); a variable so a test
// can fake it.
var newTmux = func(state string) effects.Tmux {
	sock, _ := effects.TmuxSocket(state)
	return effects.OSTmux{LookPath: lookPath, Socket: sock}
}

// runTrap is run's trap, night.Trap; a variable so a test can hand in a
// context already signalled, and no signal is sent (AR60 fix round, N2).
var runTrap = night.Trap

// spawner is the night's; a variable so a test can fake it.
var spawner = func(cfg effects.Config) effects.Spawner { return effects.OSSpawner{Caffeinate: cfg.Caffeinate} }

// flagSet parses args: the names in values take one value (`--x v` or
// `--x=v`), the names in bools none, and at most one positional is allowed
// when positional is true.
func flagSet(args []string, values, bools []string, positional bool) (map[string]string, string, error) {
	got, pos := map[string]string{}, ""
	for i := 0; i < len(args); i++ {
		a := args[i]
		name, v, eq := strings.Cut(a, "=")
		switch {
		case slices.Contains(bools, a):
			got[a] = "true"
		case slices.Contains(values, name) && eq:
			got[name] = v
		case slices.Contains(values, a) && i+1 < len(args):
			i++
			got[a] = args[i]
		case positional && pos == "" && !strings.HasPrefix(a, "-"):
			pos = a
		default:
			return nil, "", fmt.Errorf("unknown argument %q", a)
		}
	}
	return got, pos, nil
}

// runVerb is `agentik-relay run [--rows a,b] [--until HH:MM] [--max-sittings N]
// [--max-usd X] [--parallel N] [--words T] [--measure-seconds N]
// [--stall-seconds N] [--no-tmux] [--no-notify] [--dry] [--json] [--orchestrate]`
// (§9): plan, then with --dry each row's spawn line and the rendered
// prompt's hashes, staging and spawning nothing; else the night (night.Run:
// A6's gate, merge-on-green through gate.MergeIfGreen, the live lines to
// <state>/nights/<night>/<row>.log, tmux windows over them per the config's
// tmux value, --no-tmux forcing never; the notices to the output lines and
// to ntfy when configured), the dashboard and
// every red or failed row's resume line. Exit 0 on queue-empty,
// count-reached, until-reached or owner-stop with no red; 1 otherwise; 2 on
// usage, a plan not valid, or a machine pair refused.
func runVerb(args []string, stdout, stderr io.Writer) int {
	const use = "usage: relay run [--rows a,b] [--until HH:MM] [--max-sittings N] [--max-usd X] [--parallel N] [--words T] [--measure-seconds N] [--stall-seconds N] [--no-tmux] [--no-notify] [--dry] [--json] [--orchestrate]"
	// The run guard (relay-r1 §15, AR11): before any stage, as night.Run.
	if night.Nested(getenv) {
		fmt.Fprintf(stderr, "relay run: %v\n", night.ErrNested)
		return exitUsage
	}
	// AR21 act 0 (ADV12-1): the merge's committer was read at start, by
	// Pin (AR22 act 1), before any measure or spawn, while ~/.gitconfig is
	// still the owner's; the runner reads no global config after.
	f, _, err := flagSet(args, valueFlags["run"],
		[]string{"--no-tmux", "--dry", "--json", "--orchestrate", "--no-notify"}, false)
	if err != nil {
		fmt.Fprintf(stderr, "relay run: %v\n%s\n", err, use)
		return exitUsage
	}
	asJSON := f["--json"] != ""
	no := night.NightOptions{Until: f["--until"], Words: f["--words"], NoTmux: f["--no-tmux"] != ""}
	for _, id := range strings.Split(f["--rows"], ",") {
		if id = strings.TrimSpace(id); id != "" {
			no.Rows = append(no.Rows, id)
		}
	}
	for name, dst := range map[string]*int{"--max-sittings": &no.MaxSittings, "--parallel": &no.Parallel} {
		if v, ok := f[name]; ok {
			if _, err := fmt.Sscanf(v, "%d", dst); err != nil || *dst < 0 {
				fmt.Fprintf(stderr, "relay run: %s %q: want a whole number\n%s\n", name, v, use)
				return exitUsage
			}
		}
	}
	// ADV6-13: more slots than cores is a burst the load breaker reads late.
	if cores := runtime.NumCPU(); no.Parallel > cores {
		fmt.Fprintf(stderr, "relay run: --parallel %d: over the machine's %d cores\n%s\n", no.Parallel, cores, use)
		return exitUsage
	}
	if v, ok := f["--max-usd"]; ok {
		if _, err := fmt.Sscanf(v, "%g", &no.MaxUSD); err != nil || no.MaxUSD < 0 {
			fmt.Fprintf(stderr, "relay run: --max-usd %q: want dollars\n%s\n", v, use)
			return exitUsage
		}
	}
	measure := 0
	if v, ok := f["--measure-seconds"]; ok {
		if measure, ok = measureSeconds(v); !ok {
			fmt.Fprintf(stderr, "relay run: --measure-seconds %q: want a whole number of seconds over 0\n%s\n", v, use)
			return exitUsage
		}
	}
	if v, ok := f["--stall-seconds"]; ok {
		if no.StallSeconds, ok = measureSeconds(v); !ok {
			fmt.Fprintf(stderr, "relay run: --stall-seconds %q: want a whole number of seconds over 0\n%s\n", v, use)
			return exitUsage
		}
	}
	if recordsRefused(stderr) { // rr6 R2: before the lock, the plan and any stage
		return exitUsage
	}
	if f["--orchestrate"] != "" { // AR32A act 5 (orchestrator r1 §8): before the lock and the plan
		why := ""
		switch _, until := f["--until"]; {
		case !until && no.MaxUSD == 0:
			why = "want --max-usd or --until: a standing row needs a bound"
		case no.Parallel > 1:
			why = fmt.Sprintf("--parallel %d: an orchestrated night runs one child at a time", no.Parallel)
		case len(no.Rows) > 0:
			why = "--rows: it takes the orchestrator row and every unparked build row"
		default:
			why = orchestrateRefusalFor(f["--no-notify"] != "")
		}
		if why != "" {
			fmt.Fprintf(stderr, "relay run --orchestrate: %s\n", why)
			return exitUsage
		}
		no.Orchestrate = true
	}
	release, code := holdPid("run", stderr, nil)
	if release == nil {
		return code
	}
	defer release()
	reg := &effects.Groups{}
	ctx, stop := runTrap(context.Background(), reg)
	defer stop()
	out := runOutput{Rows: []runReport{}, Resume: []string{}}
	var problems []string // a plan not valid: one printed line each
	finish := func(code int, err error) int {
		if err != nil {
			out.Error = err.Error()
		}
		if asJSON {
			if !writeJSON(stdout, stderr, out) {
				return exitUsage
			}
			return code
		}
		if err != nil && len(problems) > 0 {
			fmt.Fprintf(stderr, "relay run: the plan is not valid, %d problems (relay plan shows each row):\n", len(problems))
			for _, p := range problems {
				fmt.Fprintf(stderr, "  %s\n", p)
			}
		} else if err != nil {
			fmt.Fprintf(stderr, "relay run: %v\n", err)
		}
		if f["--dry"] != "" && len(out.Rows) > 0 {
			fmt.Fprintf(stdout, "run --dry: night %s, %d row(s); nothing staged, nothing spawned\n", out.Night, len(out.Rows))
			home := getenv("HOME")
			for _, r := range out.Rows {
				fmt.Fprintf(stdout, "row %s:\n%s\n", r.Row, strings.Join(night.WrapSpawn(r.Worktree, r.Spawn, home), "\n"))
				fmt.Fprintf(stdout, "  prompt sha256 %s\n  rules sha256  %s\n", r.PromptHash, r.RulesHash)
			}
		}
		if len(out.Resume) > 0 {
			fmt.Fprintln(stdout, "to resume the red or failed rows:")
			for _, l := range out.Resume {
				fmt.Fprintln(stdout, l)
			}
		}
		return code
	}
	p, pd, fx, err := loadPlan(ctx, "", night.Options{Rows: no.Rows, Until: no.Until, UUID: night.NewUUID, MeasureSeconds: measure, Orchestrate: no.Orchestrate}, reg, stderr, true, f["--dry"] == "")
	// AR60 act 1: the end of the planning mark, unless night.Run returns a
	// Night (its status is the record from the open): a signal during the
	// plan is the owner's kill (Run's reason for one), any other way out
	// before the open a queue that did not load, validate or plan (§1).
	end := pd.end
	defer func() {
		if end != nil {
			why := relay.QueueInvalid
			if night.Signalled(ctx) != "" {
				why = relay.OwnerKill
			}
			end(why)
		}
	}()
	if code, ok := trapped(ctx, "run", stderr); ok {
		stop()
		return code
	}
	if err != nil {
		return finish(exitUsage, err)
	}
	out.Night = p.Night
	words := no.Words
	if words == "" {
		words = pd.q.Words
	}
	rows := map[string]queue.Row{}
	for _, r := range pd.q.Rows {
		rows[r.ID] = r
	}
	if len(p.Rows) == 0 || !p.Valid {
		for _, pr := range p.Problems {
			problems = append(problems, strings.TrimSpace(pr.Row+" "+pr.Msg))
		}
		return finish(exitUsage, fmt.Errorf("the plan is not valid: %s", strings.Join(problems, "; ")))
	}
	// Packets are files in this working tree, else the root: read from disk.
	fx = withRemoteContext(ctx, fx)
	disk := fx
	disk.FS = effects.OSFS{}
	for i := range p.Rows {
		rp := &p.Rows[i]
		rep := runReport{Row: rp.ID, Spawn: rp.Spawn, Worktree: rp.Worktree, SessionID: rp.SessionID}
		if r, ok := rows[rp.ID]; ok && r.Packet != nil {
			if _, rep.RulesHash, rep.PromptHash, err = night.RenderPrompt(disk, p, r, rp, words, pd.repo); err != nil {
				return finish(exitUsage, err)
			}
		}
		out.Rows = append(out.Rows, rep)
	}
	if f["--dry"] != "" {
		return finish(exitOK, nil)
	}
	// Concurrent gates can report an unrecorded failure while the night
	// writes progress to the same stream (in particular with --json).
	var outputMu sync.Mutex
	stderr = runWriter{&outputMu, stderr}
	fx.Stderr = stderr // a wait for the load too
	lines := io.Writer(runWriter{&outputMu, stdout})
	if asJSON {
		lines = stderr
	}
	no.Plan, no.State, no.Out = p, pd.state, lines
	mode, err := pd.cfg.TmuxMode()
	if err != nil {
		return finish(exitUsage, err)
	}
	no.Tmux, no.TmuxMode = newTmux(pd.state), mode
	no.Notify = effects.LogNotify{W: lines}
	if f["--no-notify"] == "" && pd.cfg.Ntfy.URL != "" && pd.cfg.Ntfy.Topic != "" {
		no.Notify = effects.Multi(no.Notify, effects.Ntfy{URL: pd.cfg.Ntfy.URL, Topic: pd.cfg.Ntfy.Topic})
	}
	if no.Orchestrate {
		no.QueuePath = pd.cfg.Queue // clean and repo-relative: LoadConfig made it so
	}
	no.Row = func(r queue.Row, rp *night.RowPlan) ([]byte, night.RunOptions, error) {
		v := gate.Verify{Name: r.Verify, Baseline: p.Verify, Harness: r.Harness, Source: pd.cfg.Packets, QueuePath: no.QueuePath, Limit: pd.cfg.VerifyLimit()}
		pk, ro := r.Packet, night.RunOptions{}
		var stdin []byte
		var err error
		if rp.Sitting != nil { // an orchestrator sitting (AR32A act 5): its prompt, its gate
			stdin, ro.RulesHash, _ = night.RenderSitting(p, r, rp, words)
			ro.Block = p.BlockSource
			v.Orchestrator, v.CopyInSkipped = &gate.Orchestrated{Row: r, Night: pd.q, Began: rp.Sitting.Began}, true
			pk = &packet.Packet{ID: rp.ID}
		} else {
			stdin, _, _, err = night.RenderPrompt(disk, p, r, rp, words, pd.repo)
		}
		ro.Gate = func(st *night.Staged, seen, isError bool, w night.GateWait) (relay.Result, relay.StopReason, relay.Gate) {
			// AR78: the row's kill and the gate lock's mark, on a copy of v.
			v := v
			v.Killed, v.Waiting = w.Killed, w.Waiting
			return runGate(stderr, fx, st, pk, rp.Baseline, &gate.ExitFacts{Seen: seen, IsError: isError}, v)
		}
		return stdin, ro, err
	}
	no.Merge = func(r queue.Row, g relay.Gate) (string, error) {
		return gate.MergeIfGreen(fx, p.Root, g, r.ID, pd.q.Defaults.Verify, p.Verify)
	}
	fx.Band, no.Band = bandFor(pd.cfg.Band, getenv) // the night's only: effectsFor stays bandless (AR80 ruling 2)
	n, err := night.Run(fx, spawner(pd.cfg), pd.q, no)
	if n == nil {
		return finish(exitUsage, err)
	}
	end = nil // the night opened: Run's status replaced the mark
	out.State, out.Reason = string(n.State), string(n.Reason)
	for i := range out.Rows {
		r := &out.Rows[i]
		if s := n.Sittings[r.Row]; s != nil {
			r.State, r.Reason = s.State, s.Reason
			r.Log = filepath.Join(night.NightDir(pd.state, n.ID), r.Row+".log")
			if s.State == relay.Red || s.State == relay.Failed {
				r.Resume = relay.ResumeLine(r.Row)
				out.Resume = append(out.Resume, r.Resume)
			}
		}
	}
	if err != nil {
		return finish(exitUsage, err)
	}
	if !asJSON {
		night.PrintStatus(stdout, night.ReadStatus(effects.OSFS{}, pd.state, n.ID))
		out.Resume = nil // the dashboard printed them
	}
	if n.Reason == relay.LoadOpen { // the breaker still open before a spawn: a pre-check (§15)
		return finish(exitUsage, nil)
	}
	if night.Clean(n) {
		return finish(exitOK, nil)
	}
	return finish(exitRed, nil)
}

type runWriter struct {
	mu *sync.Mutex
	w  io.Writer
}

func (w runWriter) Write(p []byte) (int, error) {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.w.Write(p)
}

func runGate(stderr io.Writer, fx effects.Effects, st *night.Staged, pk *packet.Packet, baseline []relay.Check, exit *gate.ExitFacts, v gate.Verify) (relay.Result, relay.StopReason, relay.Gate) {
	res, why, g, err := gate.Run(fx, st, pk, baseline, exit, v)
	if err != nil {
		fmt.Fprintf(stderr, "relay run: gate %s: %v\n", st.Branch, err)
	}
	return res, why, g
}
