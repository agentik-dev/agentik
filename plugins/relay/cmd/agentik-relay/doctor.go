package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/prompt"
	"github.com/agentik-dev/agentik-relay/internal/queue"
)

type check struct {
	Name   string `json:"name"`
	OK     bool   `json:"ok"`
	Warn   bool   `json:"warn"`
	Detail string `json:"detail"`
	// Status and Remedy are the plug contract's (AK8 R9): fail when not
	// OK, else warn or ok; Remedy the one command a detail names, or null.
	Status string  `json:"status"`
	Remedy *string `json:"remedy"`
}

// planRemedy is the queue check's remedy when the queue has problems.
const planRemedy = "agentik relay plan"

// probeClaude runs `claude --max-turns 1 --version` and reads exit 0: the
// flag the spawn leans on is accepted even where --help hides it (2.1.280).
// The probe is not a sitting: it runs under effects.DropSitting's env, no
// CLAUDE* and no RELAY_ROW of a sitting doctor was run from (AR24 act 3,
// ADV14-5).
func probeClaude(path string) error {
	cmd := exec.Command(path, "--max-turns", "1", "--version")
	cmd.Env = effects.DropSitting(os.Environ())
	return cmd.Run()
}

// noRepoAnswer is whether toplevel's error is git's own answer that no
// folder from the cwd up is a git repository: "not a git repository (or any
// of the parent directories)", or "(or any parent up to mount point ...)".
// Every other failure, git missing, an unsafe-directory refusal, a corrupt
// config, a .git file that points nowhere ("not a git repository: <path>"),
// a bare repo or a folder inside .git, is no answer that the folder is
// outside one, so the doctor reads it as at the pin (dr3 brief 2, R1).
func noRepoAnswer(err error) bool {
	var exit *exec.ExitError
	if !errors.As(err, &exit) {
		return false
	}
	return strings.Contains(strings.ToLower(string(exit.Stderr)), "not a git repository (or any")
}

func listWorktrees(repo string) error {
	return exec.Command("git", "-C", repo, "worktree", "list").Run()
}

// doctor runs §9's checks in order. A warning is ok with warn set (tmux
// absent: file windows, D16); unknown is never a pass. Exit 0 when no check
// is not ok, 2 otherwise. pluginRoot is --plugin-root's dir, "" when none
// was given (the binary row's, RV1 R3). Outside a git checkout, toplevel's
// one answer when git says so (noRepoAnswer), each check that reads the
// checkout is a note, the config the user's layer alone (packet
// dr3-relay-doctor-folder, R1, R2).
func (app cliDeps) doctor(asJSON bool, pluginRoot string, stdout, stderr io.Writer) int {
	var checks []check
	add := func(name string, ok, warn bool, format string, a ...any) {
		status := "ok"
		if !ok {
			status = "fail"
		} else if warn {
			status = "warn"
		}
		checks = append(checks, check{name, ok, warn, fmt.Sprintf(format, a...), status, nil})
	}
	// note is the contract's fourth status (dr3 R3): ok, no warning, and
	// counted in neither failed nor warned.
	note := func(name, detail string) {
		checks = append(checks, check{name, true, false, detail, "note", nil})
	}
	repo, err := app.toplevel()
	inRepo := !noRepoAnswer(err)
	if err != nil || repo == "" {
		repo = "."
	}
	cfg, cfgErr := loadConfig(effects.OSFS{}, app.getenv, repo)
	if !inRepo {
		cfg, cfgErr = loadUserConfig(effects.OSFS{}, app.getenv)
	}

	if p, err := app.lookPath("claude"); err != nil {
		add("claude", false, false, "not on PATH")
	} else if err := app.claudeProbe(p); err != nil {
		add("claude", false, false, "%s --max-turns 1 --version: %v", p, err)
	} else {
		add("claude", true, false, "%s; accepts --max-turns 1 --version", p)
	}
	if p, err := app.lookPath("git"); err != nil {
		add("git", false, false, "not on PATH")
	} else {
		add("git", true, false, "%s", p)
	}
	if !inRepo {
		note("git worktree", "the folder is no git checkout, so no worktree list was asked")
	} else if err := app.gitWorktree(repo); err != nil {
		add("git worktree", false, false, "git worktree list in %s: %v", repo, err)
	} else {
		add("git worktree", true, false, "git worktree list runs in %s", repo)
	}
	if p, err := app.lookPath("caffeinate"); err == nil {
		add("caffeinate", true, false, "%s", p)
	} else if cfgErr == nil && !cfg.Caffeinate {
		add("caffeinate", true, true, "not on PATH; the config turns it off")
	} else {
		add("caffeinate", false, false, "not on PATH")
	}
	// AR81 ruling 6: the session band, never asked (an ask writes a
	// verdict line); a broken plugin warns, as the night fails open.
	bandMode := cfg.Band
	if cfgErr != nil {
		bandMode = effects.BandPace
	}
	switch _, file := app.bandFor(bandMode, app.getenv); file {
	case effects.BandOff:
		add("band", true, false, "off: the config turns pacing off")
	case "absent", "":
		add("band", true, true, "absent: %s not on PATH; spawns unpaced", effects.BandTool)
	default:
		shown := file
		if home := app.getenv("HOME"); home != "" && strings.HasPrefix(file, home+"/") {
			shown = "~" + strings.TrimPrefix(file, home)
		}
		if v, err := app.bandVersion(file); err != nil {
			add("band", true, true, "%s --version: %v; spawns unchecked", shown, err)
		} else {
			add("band", true, false, "%s: %s", shown, v)
		}
	}
	mode, modeErr := cfg.TmuxMode()
	switch p, err := app.lookPath("tmux"); {
	case mode == "never":
		add("tmux", true, false, "never: the night writes file windows (attach tails the log)")
	case err != nil && mode == "required":
		add("tmux", false, false, "not on PATH, and the config requires it")
	case err != nil:
		add("tmux", true, true, "not on PATH: the night writes file windows (attach tails the log)")
	default:
		add("tmux", true, false, "%s (%s)", p, mode)
	}
	if cfg.Ntfy.URL != "" && cfg.Ntfy.Topic != "" {
		add("ntfy", true, false, "configured (topic set)") // the topic is a secret: never printed (AK8 review 1, R1-F2)
	} else {
		add("ntfy", true, false, "unset: notices go to the log")
	}
	state := effects.StateDir(app.getenv)
	fx := app.effectsFor(state, "")
	if err := writable(fx.FS, state); err != nil {
		add("state", false, false, "%s: %v", state, err)
	} else {
		add("state", true, false, "%s writable", state)
	}
	qpath := filepath.Join(repo, effects.DefaultQueue)
	if cfgErr == nil { // the config's queue path is under the repo (ar32a review round 2)
		qpath = filepath.Join(repo, cfg.Queue)
	}
	if !inRepo {
		note("queue", "the folder is no git checkout, so no queue was read")
	} else if !fx.FS.Exists(qpath) {
		add("queue", true, false, "none at %s", qpath)
	} else if q, err := queue.Load(repo, qpath); err != nil {
		add("queue", false, false, "%v", err)
	} else if ps := q.Validate(); len(ps) > 0 {
		add("queue", true, true, "%s parses, %d rows; %d problems (relay plan names them)", qpath, len(q.Rows), len(ps))
		remedy := planRemedy
		checks[len(checks)-1].Remedy = &remedy
	} else {
		add("queue", true, false, "%s parses, %d rows, valid", qpath, len(q.Rows))
	}
	if !inRepo {
		note("root", "the folder is no git checkout, so no root was checked for clean and on main")
	} else if root, err := fx.Git.Root(repo); err != nil {
		add("root", false, false, "the root is unknown: %v", err)
	} else if status, err := fx.Git.RootStatus(root); err != nil {
		add("root", false, false, "%s: status unknown: %v", root, err)
	} else if len(status) > 0 {
		add("root", false, false, "%s is dirty (%d paths): the baseline and the merge need it clean", root, len(status))
	} else if branch, err := fx.Git.Branch(root); err != nil || branch != "main" {
		add("root", true, true, "%s is clean but on %q, not main: the baseline will be unrun", root, branch)
	} else {
		add("root", true, false, "%s clean, on main", root)
	}
	// rr6 R3: whether the relay runs here at all (R1's one question).
	if !inRepo {
		note("records", "the folder is no git checkout, so where its records live was not checked")
	} else if effects.RecordsOut(recordsRootOf(repo)) {
		add("records", true, true, "outside the clone: the relay does not run here (git config %s)", effects.RecordsKey)
	} else {
		add("records", true, false, "in the repo")
	}
	// AR29 act 4 (ADV17-4): what the breaker reads a helper's executable
	// by; with neither /proc nor a pinned lsof it counts a claude by its
	// comm alone, a warning, never a fail.
	pinned, _ := effects.Current()
	if r := effects.ExeReader(pinned, "/proc"); r != "" {
		add("breaker", true, false, "a helper's executable read by %s", r)
	} else {
		add("breaker", true, true, "no /proc and no pinned lsof: the breaker counts a claude by its comm alone")
	}
	// AR49 act 2: a pinned python3 that does not honor the bytecode prefix
	// keeps its cache files counted: a warning, and no row otherwise.
	if note := effects.PycacheNote(pinned); note != "" {
		add("python3", true, true, "%s", note)
	}
	// RV1 R3: the running binary against the plugin that execs it.
	{
		ok, warn, detail, remedy := binaryRow(version, pluginVersion(pluginRootOf(pluginRoot, app.getenv)))
		add("binary", ok, warn, "%s", detail)
		checks[len(checks)-1].Remedy = remedy
	}
	add("template", true, false, "sha256 %s", prompt.TemplateHash())
	switch {
	case cfgErr != nil:
		add("config", false, false, "%s", quotesNoValue(cfgErr))
	case len(cfg.Unknown) > 0 || modeErr != nil:
		unknown := cfg.Unknown
		if modeErr != nil {
			unknown = append(unknown, modeErr.Error())
		}
		add("config", true, true, "unknown keys or values: %s", strings.Join(append(unknown, cfg.Warnings...), "; "))
	case len(cfg.Warnings) > 0: // agentik-r1 §6.3 c4, c6, session-layer-r1 §2.3: an old name or an unread session layer warns, never fails
		add("config", true, true, "%d files read, warnings: %s", len(cfg.Sources), strings.Join(cfg.Warnings, "; "))
	case !inRepo:
		add("config", true, false, "%d files read, no unknown keys; the folder is no git checkout, so the user's layer alone", len(cfg.Sources))
	default:
		add("config", true, false, "%d files read, no unknown keys", len(cfg.Sources))
	}

	failed, warned := 0, 0
	for _, c := range checks {
		if !c.OK {
			failed++
		} else if c.Warn {
			warned++
		}
	}
	if asJSON { // AK8 R9: ok is that the read ran; no check failed is failed == 0
		if !writeJSON(stdout, stderr, struct {
			Schema string  `json:"schema"`
			OK     bool    `json:"ok"`
			Tool   string  `json:"tool"`
			Failed int     `json:"failed"`
			Warned int     `json:"warned"`
			Checks []check `json:"checks"`
		}{"agentik.doctor/1", true, "relay", failed, warned, checks}) {
			return exitUsage
		}
	} else {
		verdict := fmt.Sprintf("all %d checks ok", len(checks))
		if failed > 0 {
			verdict = fmt.Sprintf("%d of %d checks failed", failed, len(checks))
		}
		if warned > 0 {
			verdict += fmt.Sprintf(", %d with a warning", warned)
		}
		fmt.Fprintf(stdout, "doctor: %s\n", verdict)
		home := app.getenv("HOME")
		for _, c := range checks {
			mark := "ok"
			if !c.OK {
				mark = "FAIL"
			} else if c.Warn {
				mark = "warn"
			} else if c.Status == "note" {
				mark = "note"
			}
			detail := c.Detail
			if home != "" {
				detail = strings.ReplaceAll(detail, home+"/", "~/")
			}
			for i, l := range wrapWords(detail, 99-18) {
				if i == 0 {
					fmt.Fprintf(stdout, "%-4s %-12s %s\n", mark, c.Name, l)
				} else {
					fmt.Fprintf(stdout, "%18s%s\n", "", l)
				}
			}
		}
	}
	if failed > 0 {
		return exitUnwell
	}
	return exitOK
}

// reinstallRemedy is the binary row's remedy when the binary is not the
// plugin's (RV1 R3).
const reinstallRemedy = "make install"

// pluginRootOf is the plugin's root the binary row reads (RV1 R3, review 1
// F2): doctor's --plugin-root, which /relay:doctor fills, since the Bash
// tool's shell holds no CLAUDE_PLUGIN_ROOT; else that variable, as a hook
// gets it. An empty flag reads as none given.
func pluginRootOf(flag string, getenv func(string) string) string {
	if flag != "" {
		return flag
	}
	return getenv("CLAUDE_PLUGIN_ROOT")
}

// pluginVersion is the version in <root>/.claude-plugin/plugin.json (RV1
// R3); "" when root is empty, or the file does not read or holds no version.
func pluginVersion(root string) string {
	if root == "" {
		return ""
	}
	b, err := os.ReadFile(filepath.Join(root, ".claude-plugin", "plugin.json"))
	if err != nil {
		return ""
	}
	var m struct {
		Version string `json:"version"`
	}
	if json.Unmarshal(b, &m) != nil {
		return ""
	}
	return m.Version
}

// binaryRow is the doctor's binary row (RV1 R3, as review 1's F3 rules it):
// ok with the version alone when no plugin version is known, ok when it
// equals bin; an unstamped bin beside a plugin version is ok too, saying a
// go install build carries no version and make install stamps it, since no
// reader of the README's go install line could clear a warning; a stamped bin
// that differs warns, naming both versions and both ways to reinstall.
func binaryRow(bin, plugin string) (ok, warn bool, detail string, remedy *string) {
	switch plugin {
	case "":
		return true, false, "relay " + bin, nil
	case bin:
		return true, false, "relay " + bin + ", the plugin's", nil
	}
	if bin == unstamped {
		return true, false, fmt.Sprintf("relay %s, the plugin %s: a go install build carries no version; %s from a clone stamps it", bin, plugin, reinstallRemedy), nil
	}
	r := reinstallRemedy
	return true, true, fmt.Sprintf("relay %s, the plugin %s: reinstall the binary (%s in a clone, or the README's go install line)", bin, plugin, r), &r
}

// wrapWords is s broken at spaces into lines of at most n runes; a word
// longer than n stays whole on its own line.
func wrapWords(s string, n int) []string {
	var out []string
	line := ""
	for _, w := range strings.Fields(s) {
		switch {
		case line == "":
			line = w
		case len([]rune(line))+1+len([]rune(w)) <= n:
			line += " " + w
		default:
			out = append(out, line)
			line = w
		}
	}
	return append(out, line)
}

// writable proves the state directory takes a file.
func writable(fs effects.FS, state string) error {
	if err := fs.MkdirAll(state, 0o700); err != nil {
		return err
	}
	return fs.WriteFile(filepath.Join(state, ".doctor"), []byte("ok\n"), 0o600)
}
