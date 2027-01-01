// Command relay drives Claude Code sittings over a queue of packets.
//
// Usage: relay <verb> [--json] [args]. Built: version, doctor, hook, plan
// (the queue, dependencies, the baseline and the spawn lines), gate (§6 by
// hand), clean --merged, run (the night, A8), status, stop, kill, resume and
// report, attach (the night's tmux window, or tail -f the row's log).
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/agentik-dev/cli-base/render"
	"github.com/agentik-dev/cli-base/term"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/gate"
	"github.com/agentik-dev/agentik-relay/internal/hooks"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/packet"
	"github.com/agentik-dev/agentik-relay/internal/queue"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

// version is the binary's version (RV1 R1): the Makefile's build and
// install lines stamp the plugin's through -ldflags "-X main.version=...";
// go run, go test and a bare build keep unstamped.
var version = "unstamped"

// unstamped is version's value when no build line stamped it.
const unstamped = "unstamped"

// Exit codes (design/relay-r1.md §9; D21 moved usage from 1 to 2).
const (
	exitOK       = 0 // ok or green
	exitRed      = 1 // red, or a night that stopped on a failure
	exitUsage    = 2 // usage or a failed pre-check
	exitUnwell   = 2 // doctor found something missing
	exitNotBuilt = 3 // service launcher absent
)

// lookPath finds doctor's binaries; a variable so a test can fake it.
var lookPath = exec.LookPath

// toplevel finds the repo plan reads; a variable so a test can fake it.
var toplevel = func() (string, error) {
	out, err := exec.Command("git", "rev-parse", "--show-toplevel").Output()
	return strings.TrimSpace(string(out)), err
}

type cliDeps struct {
	pinFor      func() (func(), error)
	selfPath    func() (string, error)
	execServe   func(string, []string) error
	lookPath    func(string) (string, error)
	claudeProbe func(string) error
	gitWorktree func(string) error
	bandVersion func(string) (string, error)
	toplevel    func() (string, error)
	getenv      func(string) string
	effectsFor  func(string, string) effects.Effects
	bandFor     func(string, func(string) string) (effects.Band, string)
}

func systemCLI() cliDeps {
	return cliDeps{
		pinFor: pinEnvironment, selfPath: os.Executable,
		execServe: func(bin string, argv []string) error { return syscall.Exec(bin, argv, os.Environ()) },
		lookPath:  lookPath, claudeProbe: probeClaude, gitWorktree: listWorktrees,
		bandVersion: effects.BandVersion, toplevel: toplevel, getenv: getenv,
		effectsFor: effectsFor, bandFor: bandFor,
	}
}

func main() {
	verb := ""
	if len(os.Args) > 1 {
		verb = os.Args[1]
	}
	if note := aliasNote(os.Args[0], verb, stderrTerminal()); note != "" {
		fmt.Fprintln(os.Stderr, note)
	}
	os.Exit(systemCLI().run(os.Args[1:], os.Stdin, os.Stdout, os.Stderr))
}

// aliasNote is the one stderr note of the old name (agentik-r1 §4.1;
// ruling 6): when argv0's base is relay, stderr is a terminal and the verb
// is not hook; "" otherwise, so hooks, pipes and gates see nothing.
func aliasNote(argv0, verb string, tty bool) string {
	if filepath.Base(argv0) != "relay" || !tty || verb == "hook" {
		return ""
	}
	return "relay: renamed; use 'agentik relay …' (ends 2026-12-31)"
}

// stderrTerminal reports stderr a character device (a terminal).
func stderrTerminal() bool {
	fi, err := os.Stderr.Stat()
	return err == nil && fi.Mode()&os.ModeCharDevice != 0
}

func (app cliDeps) run(args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	uxFlags, args := splitUXArgs(args)
	if uxFlags.Plain && asksJSON(args) {
		writeRefusal(stderr, term.Flags{Plain: true}, render.Refusal{
			Label:       "relay",
			State:       "refused: --json and --plain are two surfaces; give one",
			Fix:         "agentik relay " + night.Quote(args),
			NextCommand: true,
		})
		return exitUsage
	}
	if len(args) == 0 {
		usage(stderr)
		return exitUsage
	}
	if servePass(args) {
		return app.serveSide(args, stderr)
	}
	verb := args[0]
	// AR22 act 1 (ADV13-2, -3): the pinned env, once at start before any
	// measure or spawn: absolute git, make, sh and ps from dirs the account
	// cannot write, the relay home, and the committer read (Identity);
	// every gate line and runner git runs under it. None is exit 2,
	// unpinned-tool. The hook (inside a session), version, help, and describe
	// (AK8 R2: it starts no process) need none.
	if verb != "version" && verb != "--version" && verb != "-h" && verb != "--help" && verb != "help" && verb != "hook" && verb != "describe" {
		release, err := app.pinFor()
		if err != nil {
			fmt.Fprintf(stderr, "relay %s: %v\n", verb, err)
			return exitUsage
		}
		defer release()
	}
	switch {
	case verb == "version" || verb == "--version":
		fmt.Fprintf(stdout, "relay %s\n", version)
		return exitOK
	case verb == "describe":
		return describeVerb(args[1:], stdout, stderr)
	case verb == "doctor":
		asJSON := doctorJSON(args[1:])
		f, _, err := flagSet(args[1:], valueFlags["doctor"], []string{"--json"}, false)
		if err == nil && f["--line"] != "" && f["--verify"] == "" {
			err = fmt.Errorf("--line needs --verify")
		}
		if err != nil {
			fmt.Fprintf(stderr, "relay doctor: %v\nusage: relay doctor [--verify <dir> [--line <shell line>]] [--plugin-root <dir>] [--json]\n", err)
			return exitUsage
		}
		if dir := f["--verify"]; dir != "" {
			return doctorVerify(dir, f["--line"], asJSON, stdout, stderr)
		}
		return app.doctor(asJSON, f["--plugin-root"], stdout, stderr)
	case verb == "plan":
		return plan(args[1:], stdout, stderr)
	case verb == "run":
		return runVerb(args[1:], stdout, stderr)
	case verb == "status":
		return statusVerb(args[1:], uxFlags, stdout, stderr)
	case verb == "stop" || verb == "kill":
		return controlVerb(verb, args[1:], stdout, stderr)
	case verb == "resume":
		return resumeVerb(args[1:], stdout, stderr)
	case verb == "attach":
		return attachVerb(args[1:], stdout, stderr)
	case verb == "report":
		return reportVerb(args[1:], stdout, stderr)
	case verb == "gate":
		return gateVerb(args[1:], stdout, stderr)
	case verb == "clean":
		return clean(args[1:], stdout, stderr)
	case verb == "hook":
		// The plugin's hooks/run shim lands here; every hook exits 0.
		event := ""
		if len(args) > 1 {
			event = args[1]
		}
		return hooks.Run(event, stdin, stdout, os.Getenv, hooks.OS{AccountDir: night.PidDir})
	case verb == "-h" || verb == "--help" || verb == "help":
		usage(stdout)
		return exitOK
	default:
		fmt.Fprintf(stderr, "relay: unknown verb %q\n", verb)
		usage(stderr)
		return exitUsage
	}
}

// pinEnvironment returns the cleanup for the relay home.
func pinEnvironment() (func(), error) {
	p, err := effects.Pin()
	if err != nil {
		return func() {}, err
	}
	return func() { p.Release() }, nil
}

// getenv is the environment; a variable so a test can fake it.
var getenv = os.Getenv

// effectsFor is the machine's effects for one night; a variable so a test
// can fake them.
var effectsFor = func(state, night string) effects.Effects {
	clock, groups := effects.SystemClock{}, &effects.Groups{}
	return effects.Effects{Git: effects.OSGit{}, Shell: effects.OSShell{Groups: groups}, Clock: clock,
		FS: effects.OSFS{}, Ledger: effects.NewLedger(state, clock, night), Getenv: getenv, Load: effects.OSLoad{}, Idle: effects.OSIdle{}, Procs: effects.OSProcs{},
		Groups: groups}
}

// bandFor is the night's session band under the config's `band` key and
// what the night-open line says of it (band-pacing-r1 §2.1; AR80 ruling
// 2): resolved at the run verb's open, outside PinTools; a variable so a
// test never runs the account's tool.
var bandFor = func(mode string, env func(string) string) (effects.Band, string) {
	return effects.ResolveBand(mode, env)
}

// plan validates the queue and every packet, resolves dependencies,
// snapshots origin, measures the baseline on main in the root, and prints
// each row's spawn line and the stop conditions (§9); it spawns nothing.
// Exit 0 when valid, 2 when invalid, unreadable, or called wrongly.
func plan(args []string, stdout, stderr io.Writer) int {
	asJSON, path, opts := false, "", night.Options{}
	value := func(i *int, a, name string) (string, bool) {
		if v, ok := strings.CutPrefix(a, name+"="); ok {
			return v, true
		}
		if a == name && *i+1 < len(args) {
			*i++
			return args[*i], true
		}
		return "", false
	}
	for i := 0; i < len(args); i++ {
		a := args[i]
		if a == "--json" {
			asJSON = true
		} else if v, ok := value(&i, a, "--queue"); ok {
			path = v
		} else if v, ok := value(&i, a, "--rows"); ok {
			for _, id := range strings.Split(v, ",") {
				if id = strings.TrimSpace(id); id != "" {
					opts.Rows = append(opts.Rows, id)
				}
			}
		} else if v, ok := value(&i, a, "--until"); ok {
			opts.Until = v
		} else if v, ok := value(&i, a, "--measure-seconds"); ok {
			if opts.MeasureSeconds, ok = measureSeconds(v); !ok {
				fmt.Fprintf(stderr, "relay plan: --measure-seconds %q: want a whole number of seconds over 0\n", v)
				return exitUsage
			}
		} else {
			fmt.Fprintf(stderr, "relay plan: unknown argument %q\n", a)
			fmt.Fprintln(stderr, "usage: relay plan [--queue PATH] [--rows a,b] [--until HH:MM] [--measure-seconds N] [--json]")
			return exitUsage
		}
	}
	if recordsRefused(stderr) { // rr6 R2: before the pid file, the ledger and any measure
		return exitUsage
	}
	fail := func(err error) int {
		if asJSON {
			if !writeJSON(stdout, stderr, struct {
				Valid    bool            `json:"valid"`
				Problems []queue.Problem `json:"problems"`
			}{false, []queue.Problem{{Msg: err.Error()}}}) {
				return exitUsage
			}
		} else {
			fmt.Fprintf(stderr, "relay plan: %v\n", err)
		}
		return exitUsage
	}
	// A plan under a measurement measures nothing, so only a plan that
	// would measure holds the pid file (AR17B); inside a row it never
	// does (AR32A act 1).
	if !effects.Nested(getenv) && !night.InRow(getenv) {
		release, code := holdPid("plan", stderr, nil)
		if release == nil {
			return code
		}
		defer release()
	}
	reg := &effects.Groups{}
	ctx, stop := night.Trap(context.Background(), reg)
	defer stop()
	p, _, _, err := loadPlan(ctx, path, opts, reg, stderr, false, false)
	if code, ok := trapped(ctx, "plan", stderr); ok {
		stop()
		return code
	}
	if err != nil {
		return fail(err)
	}
	if asJSON {
		if !writeJSON(stdout, stderr, p) {
			return exitUsage
		}
	} else {
		night.Print(stdout, p)
	}
	return p.Exit() // 2 invalid (exitUsage), else exitOK
}

// measureSeconds parses `--measure-seconds` and `--stall-seconds` (§15): a
// whole number over 0.
func measureSeconds(v string) (int, bool) {
	var n int
	if _, err := fmt.Sscanf(v, "%d", &n); err != nil || n <= 0 || fmt.Sprint(n) != strings.TrimSpace(v) {
		return 0, false
	}
	return n, true
}

// planned is what loadPlan found beside the plan: the queue, the repo it
// came from, the state directory and the config; end is the night's
// planning mark's end (AR60 act 1), nil when loadPlan marked nothing.
type planned struct {
	q     *queue.Queue
	repo  string
	state string
	cfg   effects.Config
	end   func(relay.StopReason)
}

// loadPlan is plan's body, shared with run: the config, the queue (path
// relative to the cwd, else the config's relative to the repo), the first
// free night, and BuildPlan over the machine's effects. The repo is the
// root (Git.Root, main's tree), never the cwd's toplevel: a row's
// worktree never supplies its own queue, config or packet (ADV6-10).
// Inside a row the plan is a check that measures and writes nothing, so
// a --queue path's packets resolve in the worktree holding that queue,
// where a row the sitting added has its packet (ar32a review round 1).
// Under run, the measure reads the night's control file, and the owner's
// stop or kill ends it and signals reg's groups (AR34 act 2); plan's never.
// ctx, the verb's trap's, ends its wait for the load, which stderr hears.
// With mark (run, not --dry), the night's status reads `planning` from its
// name on, before the plan's measure (AR60 act 1; night.MarkPlanning), and
// planned.end ends it when no night opens.
func loadPlan(ctx context.Context, path string, opts night.Options, reg *effects.Groups, stderr io.Writer, run, mark bool) (*night.Plan, planned, effects.Effects, error) {
	var pd planned
	repo, state, cfg, err := repoConfig()
	if err != nil {
		return nil, pd, effects.Effects{}, err
	}
	packets := repo
	if path == "" {
		path = cfg.Queue // relative to the repo
	} else if abs, err := filepath.Abs(path); err == nil {
		path = abs // a flag's path is relative to the cwd
		if night.InRow(getenv) {
			if top, err := effectsFor(state, "").Git.Toplevel(filepath.Dir(abs)); err == nil && filepath.IsAbs(top) {
				packets = top
			}
		}
	}
	q, err := queue.Load(packets, path)
	if err != nil {
		return nil, pd, effects.Effects{}, err
	}
	probe := effectsFor(state, "")
	opts.Now = probe.Clock.Now()
	opts.Night = night.NightName(probe.FS, state, opts.Now)
	opts.Repo, opts.State = repo, state
	opts.AllowedTools, opts.Caffeinate = cfg.AllowedTools, cfg.Caffeinate
	opts.VerifyLimit = cfg.VerifyLimit() // the verify baseline's (AR59 act 2)
	if run {
		opts.Control, opts.Groups = night.ControlPath(state, opts.Night), reg
	}
	fx := withTrap(ctx, withGroups(effectsFor(state, opts.Night), reg), stderr)
	if night.InRow(getenv) { // a row checks its queue edit: nothing measured, nothing written (AR32A act 1)
		fx = rowPlanEffects(fx)
	}
	pd = planned{q: q, repo: repo, state: state, cfg: cfg}
	if mark {
		pd.end = night.MarkPlanning(fx, state, opts.Night, repo)
	}
	defer night.WatchGroups(fx, reg, state, opts.Night, repo)() // every measured line on record (AR17C), with the root (AR37 fix)
	p, err := night.BuildPlan(fx, q, opts)
	return p, pd, fx, err
}

// repoConfig is the repo's root, the state directory and the config.
func repoConfig() (repo, state string, cfg effects.Config, err error) {
	repo, err = toplevel()
	if err != nil || repo == "" {
		repo = "."
	}
	state = effects.StateDir(getenv)
	if root, err := effectsFor(state, "").Git.Root(repo); err == nil && root != "" {
		repo = root
	}
	cfg, err = loadConfig(effects.OSFS{}, getenv, repo)
	return repo, state, cfg, err
}

// recordsRefusal is R2's line (packet rr6-relay-records): the relay does
// not plan, run, gate or resume in a repo whose records live outside its
// clone, until it reads them through a resolver.
const recordsRefusal = "relay: this repo keeps its records outside its clone (git config " + effects.RecordsKey + "); the relay does not run in such a repo yet"

// recordsRoot is the root R1 is asked at: the toplevel's main worktree,
// through the hermetic runner, else the toplevel itself.
func recordsRoot() string {
	repo, err := toplevel()
	if err != nil || repo == "" {
		repo = "."
	}
	return recordsRootOf(repo)
}

// recordsRootOf is recordsRoot for a toplevel already asked (doctor's,
// dr3 R1): repo's main worktree, else repo itself.
func recordsRootOf(repo string) string {
	if root, err := (effects.OSGit{}).Root(repo); err == nil && root != "" {
		return root
	}
	return repo
}

// recordsRefused prints recordsRefusal and reports true when the repo's
// records are out (effects.RecordsOut); it writes nothing else.
func recordsRefused(stderr io.Writer) bool {
	if !effects.RecordsOut(recordsRoot()) {
		return false
	}
	fmt.Fprintln(stderr, recordsRefusal)
	return true
}

// orchestrateRefusal is why `agentik-relay run --orchestrate` refuses before the
// lock and the plan (orchestrator r1 §8, AR32A act 5), "" when it may
// start: no ntfy URL and topic, no orchestrator row, or a red or failed
// sitting of the row today; branch-only defaults start (ar32b act 4). A
// sitting is red by its `sitting` line, by a refused `merge` line (its
// sitting line was written green before the merge), or by a `stop` line
// naming it among the resume ids (ar32a review round 1). The ledger is the
// account's, so a line counts only when it names this root, or names none
// (ar32a review round 2): see lineRoot.
func orchestrateRefusal() string { return orchestrateRefusalFor(false) }

// orchestrateRefusalFor is orchestrateRefusal with --no-notify said or not:
// a run started with it keeps every notice in its log, so it needs no ntfy
// topic (the ledger's entry 7, quiet hours).
func orchestrateRefusalFor(noNotify bool) string {
	repo, state, cfg, err := repoConfig()
	if err != nil {
		return err.Error()
	}
	if !noNotify && (cfg.Ntfy.URL == "" || cfg.Ntfy.Topic == "") {
		return "no ntfy url and topic in the config: an orchestrated night sends its notices there (or start it with --no-notify)"
	}
	q, err := queue.Load(repo, cfg.Queue)
	if err != nil {
		return err.Error()
	}
	r, ok := q.Orchestrator()
	if !ok {
		return "the queue " + cfg.Queue + " has no orchestrator row"
	}
	fx := effectsFor(state, "")
	lines, err := fx.Ledger.Lines()
	if err != nil {
		return "the ledger: " + err.Error()
	}
	now := fx.Clock.Now()
	opened := map[string]string{} // each night's root, from its night-open line
	for _, l := range lines {
		if l["event"] == "night-open" {
			id, _ := l["night"].(string)
			opened[id], _ = l["root"].(string)
		}
	}
	for _, l := range lines {
		ts, _ := l["ts"].(string)
		if at, err := time.Parse(time.RFC3339, ts); err != nil || at.In(now.Location()).Format("2006-01-02") != now.Format("2006-01-02") {
			continue
		}
		if lr := lineRoot(l, opened); lr != "" && filepath.Clean(lr) != filepath.Clean(repo) {
			continue // another repo's line
		}
		for _, red := range redSittings(l) {
			if id := red[0]; strings.HasPrefix(id, r.ID+".") {
				return fmt.Sprintf("the row %s is parked for today: %s was %s (%s)", r.ID, id, red[1], relay.ResumeLine(id))
			}
		}
	}
	return ""
}

// lineRoot is the root a ledger line names: a `merge` or `stop` line's
// root, a `sitting` line's repo, else its night's root from opened; ""
// when it names none, which the refusal counts as this root's.
func lineRoot(l map[string]any, opened map[string]string) string {
	for _, k := range []string{"root", "repo"} {
		if s, _ := l[k].(string); s != "" {
			return s
		}
	}
	id, _ := l["night"].(string)
	return opened[id]
}

// redSittings is each row a ledger line reads red or failed, with how:
// a red or failed `sitting` line, a `merge` line refused with one of
// relay.RefusedMerges, and each id in a `stop` line's resume lines. A
// `sitting` line with `limit: paused` reads none (AR66 ruling 3): the night
// paused on it, so a recovered night parks nothing; a night that then
// stopped names the row in its `stop` line's resume lines, which park it.
func redSittings(l map[string]any) [][2]string {
	id, _ := l["row"].(string)
	switch l["event"] {
	case "sitting":
		if lim, _ := l["limit"].(string); lim == "paused" {
			return nil
		}
		if st, _ := l["state"].(string); st == "red" || st == "failed" {
			return [][2]string{{id, st}}
		}
	case "merge":
		res, _ := l["result"].(string)
		if slices.Contains(relay.RefusedMerges, relay.StopReason(res)) {
			return [][2]string{{id, "red: its merge was refused, " + res}}
		}
	case "stop":
		var lines []string // []any read from the ledger's JSON, []string in memory
		switch v := l["resume"].(type) {
		case []any:
			for _, x := range v {
				if s, ok := x.(string); ok {
					lines = append(lines, s)
				}
			}
		case []string:
			lines = v
		}
		var out [][2]string
		for _, s := range lines {
			if id, ok := relay.ResumeRow(s); ok {
				out = append(out, [2]string{id, "red or failed at the night's stop"})
			}
		}
		return out
	}
	return nil
}

// rowPlanEffects is fx for a plan inside a row (orchestrator r1 §6): its
// environment reads as under a measurement, so nothing is measured, and
// its ledger reads and never writes.
func rowPlanEffects(fx effects.Effects) effects.Effects {
	env := fx.Getenv
	fx.Getenv = func(k string) string {
		if k == effects.MeasureDepthVar {
			return "1"
		}
		if env == nil {
			return ""
		}
		return env(k)
	}
	fx.Ledger = readOnlyLedger{fx.Ledger}
	return fx
}

// readOnlyLedger reads the ledger and drops every Append.
type readOnlyLedger struct{ effects.Ledger }

func (readOnlyLedger) Append(string, map[string]any) error { return nil }

// Use the signal context for remote reads without changing injected Git implementations.
func withRemoteContext(ctx context.Context, fx effects.Effects) effects.Effects {
	if g, ok := fx.Git.(effects.OSGit); ok {
		fx.Git = g.WithRemoteContext(ctx)
	}
	return fx
}

// withGroups is fx with reg as its group registry, the one the verb's trap
// kills (AR17C, ADV10-5): its Groups and, when it is the machine's shell,
// the shell's, so every measured line registers before it starts.
func withGroups(fx effects.Effects, reg *effects.Groups) effects.Effects {
	if reg == nil {
		return fx
	}
	fx.Groups = reg
	if sh, ok := fx.Shell.(effects.OSShell); ok {
		sh.Groups = reg
		fx.Shell = sh
	}
	return fx
}

// withTrap is fx whose measured lines' waits for the load end with ctx, the
// verb's trap's, as does the machine's idle read, and are said on stderr.
func withTrap(ctx context.Context, fx effects.Effects, stderr io.Writer) effects.Effects {
	fx.Ctx, fx.Stderr = ctx, stderr
	if _, ok := fx.Idle.(effects.OSIdle); ok {
		fx.Idle = effects.OSIdle{Ctx: ctx}
	}
	return fx
}

// trapped is a measuring verb's exit after its trap fired (AR17C): the
// line naming the signal, then 1, once every group it started is reaped.
func trapped(ctx context.Context, verb string, stderr io.Writer) (int, bool) {
	sig := night.Signalled(ctx)
	if sig == "" {
		return 0, false
	}
	fmt.Fprintf(stderr, "relay %s: stopped by %s\n", verb, sig)
	return exitRed, true
}

func writeJSON(w, stderr io.Writer, v any) bool {
	if err := json.NewEncoder(w).Encode(v); err != nil {
		fmt.Fprintf(stderr, "relay: writing JSON: %v\n", err)
		return false
	}
	return true
}

// usage names the verbs a morning starts with first: status, then the
// resume door. Every verb takes --json.
func usage(w io.Writer) {
	fmt.Fprint(w, `usage: relay <verb> [--json] [args]
  status  [--night D]                 the night once: state, rows, burn, resume lines
  resume  [<row>]                     reopen a red or failed row's session (claude --resume)
  report  [--night D] [--write PATH]  the morning read, in markdown
  attach  [<row>] [--print]           watch the night: its tmux window, or tail -f a row's log
  plan    [--rows a,b] [--until HH:MM]  what a night would run, and whether it is valid
  run     [--rows a,b] [--until HH:MM] [--dry]  the night
          [--max-sittings N] [--max-usd X] [--parallel N] [--words T] [--no-tmux]
  stop                                ask the night to stop after the running sessions
  serve   <checkout> --profile service --foreground  run a checkout's service session
  ps      [--json]                    the service sessions, one row per chain
  say     <chain> <text>              leave the owner's message for a chain's service session
  stop    <chain> [--now] [--wait[=SECONDS]]  ask a chain's service session to stop
  kill    [<row>]                     stop a row now
  gate    <row>                       the gate by hand
  clean   --merged                    remove the worktrees of merged rows
  clean   --stale                     remove dead relays' locks and their untouched worktrees
  doctor  [--plugin-root <dir>]       check claude, git, tmux, the state directory, the config
  describe  [config [KEY]] --json     the tool, or its settings and the file and line of each
  version                             print the version as text, even with --json
Use --json for machine-readable output on supported verbs.
`)
}

// gateReport is `gate --json`: the gate's facts, its result and reason, and
// what stopped it short.
type gateReport struct {
	relay.Gate
	Row    string           `json:"row"`
	Result relay.Result     `json:"result"`
	Reason relay.StopReason `json:"reason"`
	Error  string           `json:"error,omitempty"`
}

// gateVerb is `agentik-relay gate <row> [--json]`: §6 by hand, the night's own code
// (gate.Hand). The queue, the config and the row's packet are read in the
// root (Git.Root), never the cwd's toplevel: from a row's worktree, the
// child's own packet never judges it (ADV6-10). Exit 0 green, 1 red or failed, 2 unrun
// or called wrongly.
func gateVerb(args []string, stdout, stderr io.Writer) int {
	var id string
	asJSON := false
	for _, a := range args {
		switch {
		case a == "--json":
			asJSON = true
		case id == "" && !strings.HasPrefix(a, "-"):
			id = a
		default:
			fmt.Fprintf(stderr, "relay gate: unknown argument %q\nusage: relay gate <row> [--json]\n", a)
			return exitUsage
		}
	}
	rep := gateReport{Row: id, Result: relay.Unrun}
	finish := func(err error) int {
		if err != nil {
			rep.Error = err.Error()
		}
		if asJSON {
			if !writeJSON(stdout, stderr, rep) {
				return exitUsage
			}
		} else {
			printGate(stdout, rep)
		}
		switch rep.Result {
		case relay.GreenResult:
			return exitOK
		case relay.RedResult, relay.FailedResult:
			return exitRed
		}
		return exitUsage
	}
	if id == "" {
		fmt.Fprintln(stderr, "usage: relay gate <row> [--json]")
		return exitUsage
	}
	// The hand gate runs branch code: the account's one relay while it
	// runs (AR22 act 2, ADV13-14).
	release, code := holdPid("gate", stderr, nil)
	if release == nil {
		return code
	}
	defer release()
	// rr6 R2, under the lock: ADV13-14's gate reads no root while another
	// relay holds it. A refusal releases the lock and leaves its pid file
	// removed; nothing else is read or written.
	if recordsRefused(stderr) {
		return exitUsage
	}
	repo, err := toplevel()
	if err != nil || repo == "" {
		repo = "."
	}
	state := effects.StateDir(getenv)
	reg := &effects.Groups{}
	ctx, stop := night.Trap(context.Background(), reg)
	defer stop()
	fx := withRemoteContext(ctx, withTrap(ctx, withGroups(effectsFor(state, "hand"), reg), stderr))
	defer night.WatchGroups(fx, reg, state, "hand", "")()
	root, err := fx.Git.Root(repo)
	if err != nil {
		return finish(fmt.Errorf("the root: %w", err))
	}
	cfg, err := loadConfig(effects.OSFS{}, getenv, root)
	if err != nil {
		return finish(err)
	}
	q, err := queue.Load(root, cfg.Queue)
	if err != nil {
		return finish(err)
	}
	var row *queue.Row
	for i := range q.Rows {
		if q.Rows[i].ID == id {
			row = &q.Rows[i]
		}
	}
	if row == nil {
		return finish(fmt.Errorf("row %s: not in the queue", id))
	}
	if row.Packet == nil && row.PacketPath != "" {
		p := filepath.Join(root, row.PacketPath)
		if src, err := fx.FS.ReadFile(p); err == nil {
			row.Packet, err = packet.Parse(p, src)
			if err != nil {
				return finish(err)
			}
		}
	}
	res, why, g, err := gate.Hand(fx, root, gate.Verify{Source: cfg.Packets, Limit: cfg.VerifyLimit()}, *row, q)
	if code, ok := trapped(ctx, "gate", stderr); ok {
		stop()
		return code
	}
	rep.Gate, rep.Result, rep.Reason = g, res, why
	return finish(err)
}

// printGate is `agentik-relay gate`'s text: a check that kept its log names it
// (AR31 act 2), and a gate stopped after its lines ran names theirs under
// its error.
func printGate(w io.Writer, r gateReport) {
	if r.Error != "" {
		fmt.Fprintf(w, "gate %s: %s: %s\n", r.Row, r.Result, r.Error)
		for _, l := range r.Gate.Logs() {
			fmt.Fprintf(w, "  log: %s\n", l)
		}
		return
	}
	logged := func(c relay.Check) string {
		if c.BranchLog == "" {
			return ""
		}
		return "; log: " + c.BranchLog
	}
	g := r.Gate
	fmt.Fprintf(w, "gate %s: %s %s\n", r.Row, r.Result, r.Reason)
	fact := func(name string, ok bool) string {
		for _, s := range g.Skipped {
			if s == name {
				return "skipped"
			}
		}
		return fmt.Sprint(ok)
	}
	fmt.Fprintf(w, "  exit %s, commit %v, clean %v, origin %s, outside %v\n",
		fact("exit", g.ResultSeen && g.ExitOK), g.Commit, g.Clean, fact("origin", g.OriginSame), g.Outside)
	for i, c := range g.Lines {
		fmt.Fprintf(w, "  %d. %s: exit %d, last %q; want %s%s\n", i+1, c.Status, c.BranchExit, c.BranchLast, c.Expect, logged(c))
	}
	if c := g.Verify; c != nil && c.Status != relay.CheckSkipped {
		fmt.Fprintf(w, "  verify %s: exit %d, last %q; %s%s\n", c.Name, c.BranchExit, c.BranchLast, c.Status, logged(*c))
	}
}

// stateAndNight is the state directory and the night a verb reads: --night
// when given, else the latest ("" when there is none).
func stateAndNight(f map[string]string) (string, string) {
	state := effects.StateDir(getenv)
	if n := f["--night"]; n != "" {
		return state, n
	}
	return state, night.Latest(effects.OSFS{}, state)
}

// statusVerb is `agentik-relay status [--night D] [--json] [--watch N [--hold]]`:
// the night's status.json, printed as the dashboard once; with no night, an
// empty one. --watch N redraws it in-process every N seconds (N from 1 to
// maxWatch) until the night stops or its relay is gone, prints it once more and
// exits 0; --hold then waits for a signal so the pane keeps the last table
// (AR33 act 1, the session's first window).
func statusVerb(args []string, uxFlags term.Flags, stdout, stderr io.Writer) int {
	const use = "usage: relay status [--night D] [--json] [--watch N [--hold]]"
	f, _, err := flagSet(args, valueFlags["status"], []string{"--json", "--hold"}, false)
	every := 0
	if err == nil {
		switch w, watching := f["--watch"]; {
		case watching:
			if every, err = strconv.Atoi(w); err != nil || every < 1 || every > maxWatch {
				err = fmt.Errorf("--watch %q: want seconds, 1 to %d", w, maxWatch)
			} else if f["--json"] != "" {
				err = fmt.Errorf("--watch prints the dashboard, not --json")
			}
		case f["--hold"] != "":
			err = fmt.Errorf("--hold needs --watch")
		}
	}
	if err != nil {
		fmt.Fprintf(stderr, "relay status: %v\n%s\n", err, use)
		return exitUsage
	}
	state, n := stateAndNight(f)
	if every > 0 {
		m, _ := relayMode(uxFlags, stdout, true)
		night.WatchWith(stdout, effects.OSFS{}, state, n, time.Duration(every)*time.Second, watchSleep, watchLive(), m)
		if f["--hold"] != "" {
			watchHold()
		}
		return exitOK
	}
	st := night.ReadStatus(effects.OSFS{}, state, n)
	// AR56 ruling 2: a row merged by hand after the night reads merged at
	// git's sha, with no resume line; a ledger it cannot read leaves it.
	if lines, err := effects.NewLedger(state, effects.SystemClock{}, "").Lines(); err == nil {
		st.TakeMerges(night.HandMerges(effects.OSGit{}, lines, n))
	}
	if f["--json"] != "" { // AK8 R11: the plug contract's status read, the run's
		if !writeJSON(stdout, stderr, struct {
			Schema string `json:"schema"`
			OK     bool   `json:"ok"`
			night.Status
		}{"agentik.relay.run/1", true, st}) {
			return exitUsage
		}
	} else {
		night.PrintStatus(stdout, st)
	}
	return exitOK
}

// maxWatch is --watch's ceiling in seconds, a day: above about 9.2e9
// seconds time.Duration overflows to a negative sleep and the watch would
// spin a core (AR33 fix 2).
const maxWatch = 86400

// The watch's effects (AR33 act 1), a test's to replace: the sleep between
// redraws, the night's relay's liveness (night.Liveness), and --hold's wait
// for a signal, which uses no CPU.
var (
	watchSleep = time.Sleep
	watchLive  = night.Liveness
	watchHold  = func() {
		c := make(chan os.Signal, 1)
		signal.Notify(c, syscall.SIGHUP, syscall.SIGINT, syscall.SIGTERM)
		<-c
	}
)

// controlVerb is `agentik-relay stop` and `agentik-relay kill [<row>]`: one line appended
// to the latest night's control file, read by the night's loop after every
// event; a night with no status.json yet, or one reading `planning` (its
// plan's mark, AR60 act 2), is still measuring, and its
// measure reads the file within a poll and no row starts (AR34 act 2). The
// line names the night's root from its status (ReadStatus: status.json's,
// else groups.json's, else the ledger's; AR37 fix), and a cwd in another
// repo, by git common directory, adds a note (AR37 act 2 and fix). Exit 2
// when there is no night.
func controlVerb(verb string, args []string, stdout, stderr io.Writer) int {
	positional := verb == "kill"
	f, row, err := flagSet(args, nil, []string{"--json"}, positional)
	if err != nil {
		fmt.Fprintf(stderr, "relay %s: %v\nusage: relay stop | relay kill [<row>]\n", verb, err)
		return exitUsage
	}
	state, n := stateAndNight(f)
	if n == "" {
		fmt.Fprintf(stderr, "relay %s: no night under %s\n", verb, state)
		return exitUsage
	}
	line := strings.TrimSpace(verb + " " + row)
	if err := night.WriteControl(effects.OSFS{}, night.ControlPath(state, n), line); err != nil {
		fmt.Fprintf(stderr, "relay %s: %v\n", verb, err)
		return exitUsage
	}
	// AR37 act 2: the account holds every repo's nights (§8), so the line
	// names the night's root when its status does, and a cwd in another
	// repo gets a note; the file is written all the same.
	st := night.ReadStatus(effects.OSFS{}, state, n)
	root := st.Root
	in := ""
	if root != "" {
		in = " in " + night.ShowRoot(root)
	}
	if f["--json"] != "" {
		if !writeJSON(stdout, stderr, map[string]string{"night": n, "control": line}) {
			return exitUsage
		}
		return exitOK
	}
	// A status.json that does not parse is an open night's half write
	// (AR37 fix), so only a missing file reads as measuring, not "".
	if st.State == string(relay.Planning) || !(effects.OSFS{}).Exists(filepath.Join(night.NightDir(state, n), "status.json")) {
		fmt.Fprintf(stdout, "relay %s: night %s%s: %q written; the night is still measuring: it stops within a few seconds, before any row starts\n", verb, n, in, line)
	} else {
		fmt.Fprintf(stdout, "relay %s: night %s%s: %q written; the loop reads it after its next event\n", verb, n, in, line)
	}
	if top, err := toplevel(); root != "" && err == nil && top != "" && !sameRepo(top, root) {
		fmt.Fprintf(stdout, "note: this night runs in %s, not in this repo\n", night.ShowRoot(root))
	}
	return exitOK
}

// sameRepo is two trees of one repo (AR37 fix): the same git common
// directory, so a linked worktree of the night's root is its repo; when
// git cannot read either, the two paths are compared (samePath).
func sameRepo(a, b string) bool {
	ca, errA := commonDir(a)
	cb, errB := commonDir(b)
	if errA == nil && errB == nil {
		return ca == cb
	}
	return samePath(a, b)
}

// commonDir is the git common directory of the tree at dir, absolute,
// cleaned and its symlinks resolved.
func commonDir(dir string) (string, error) {
	out, err := exec.Command("git", "-C", dir, "rev-parse", "--path-format=absolute", "--git-common-dir").Output()
	if err != nil {
		return "", err
	}
	d := strings.TrimSpace(string(out))
	if d == "" {
		return "", fmt.Errorf("git rev-parse --git-common-dir in %s: empty", dir)
	}
	if !filepath.IsAbs(d) {
		d = filepath.Join(dir, d)
	}
	if r, err := filepath.EvalSymlinks(d); err == nil {
		return r, nil
	}
	return filepath.Clean(d), nil
}

// samePath is two directories that are one: equal once cleaned, or once
// their symlinks resolve (git's top level is resolved, a root may not be).
func samePath(a, b string) bool {
	if filepath.Clean(a) == filepath.Clean(b) {
		return true
	}
	ra, errA := filepath.EvalSymlinks(a)
	rb, errB := filepath.EvalSymlinks(b)
	return errA == nil && errB == nil && ra == rb
}

// execResume replaces the process with argv in dir; a variable so a test
// can fake it.
var execResume = func(dir string, argv []string) error {
	bin, err := lookPath(argv[0])
	if err != nil {
		return err
	}
	if err := os.Chdir(dir); err != nil {
		return err
	}
	// The account's lock outlives the exec (AR21 act 2, AR22 act 2): the
	// resumed sitting is the account's one relay until it exits.
	return night.ExecHolding(bin, argv, os.Environ())
}

// execAttach replaces the process with argv; a variable so a test can fake
// it.
var execAttach = func(argv []string) error {
	bin, err := lookPath(argv[0])
	if err != nil {
		return err
	}
	return syscall.Exec(bin, argv, os.Environ())
}

// attachVerb is `agentik-relay attach [<row>] [--night D] [--print]` (§9, D16): with
// the night's tmux session alive, `tmux attach` to it or to the row's
// window; without, `tail -f` the row's log (no row: every row's). The line
// is printed, then run by exec; --print stops after printing. Exit 2 for no
// night or a row the night does not hold.
func attachVerb(args []string, stdout, stderr io.Writer) int {
	f, row, err := flagSet(args, []string{"--night"}, []string{"--print"}, true)
	if err != nil {
		fmt.Fprintf(stderr, "relay attach: %v\nusage: relay attach [<row>] [--night D] [--print]\n", err)
		return exitUsage
	}
	state, n := stateAndNight(f)
	if n == "" {
		fmt.Fprintln(stderr, "relay attach: no night")
		return exitUsage
	}
	st := night.ReadStatus(effects.OSFS{}, state, n)
	st.Night = n
	argv, err := night.Attach(newTmux(state), st, state, row)
	if err != nil {
		fmt.Fprintf(stderr, "relay attach: %v\n", err)
		return exitUsage
	}
	fmt.Fprintln(stdout, night.TildeQuote(argv, getenv("HOME")))
	if f["--print"] != "" {
		return exitOK
	}
	if err := execAttach(argv); err != nil {
		fmt.Fprintf(stderr, "relay attach: %v\n", err)
		return exitUsage
	}
	return exitOK
}

// holdPid is the account's lock (relay-r1 §8, §15; AR17B, AR21 act 2,
// AR22 act 2; ADV10-6, ADV11-9, ADV12-3, ADV13-4, -14): run, a measuring
// plan, resume and gate hold night.PidFile, the loopback port fixed from
// the uid, with relay.pid at night.PidDir (a fixed path from the account's
// home, never the environment) naming the holder, and refuse, exit 2,
// naming a live holder's pid or none, while the port is held, ancestor or
// not, however the environment was changed. There is no bypass flag: --parallel is the concurrency door.
// refused, when set, runs before a live holder's refusal is printed. A
// state root that is not absolute (no HOME, no XDG_STATE_HOME) is refused.
func holdPid(verb string, stderr io.Writer, refused func()) (release func(), code int) {
	if state := effects.StateDir(getenv); !filepath.IsAbs(state) {
		fmt.Fprintf(stderr, "relay %s: the state root %q is not absolute (set HOME or XDG_STATE_HOME)\n", verb, state)
		return nil, exitUsage
	}
	dir, err := night.PidDir()
	if err != nil {
		fmt.Fprintf(stderr, "relay %s: the pid file: %v\n", verb, err)
		return nil, exitUsage
	}
	release, err = night.PidFile(dir)
	if err != nil {
		if ne := (night.NestedError{}); errors.As(err, &ne) && refused != nil {
			refused()
		}
		fmt.Fprintf(stderr, "relay %s: %v\n", verb, err)
		return nil, exitUsage
	}
	return release, exitOK
}
