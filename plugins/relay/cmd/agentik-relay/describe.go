package main

// describe.go is the suite's two reads of this tool (AK8 R2 to R8): what
// the tool is (`describe --json`) and its settings, each with the layer,
// file and line that set it (`describe config --json [KEY]`). Neither
// takes the pin: no git, make, sh or ps runs, no process starts, nothing
// is written.

import (
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/yaml"
)

// describeCwd is where describe looks for the repo; a variable so a test
// can fake it.
var describeCwd = os.Getwd

// describeFS is the file system the config read reads; a variable so a
// test can watch what it asks.
var describeFS effects.FS = effects.OSFS{}

// modulePath is this repo's Go module; its tail is the public repo.
const modulePath = "github.com/agentik-dev/agentik-relay"

const describeUse = "relay describe: want describe --json, or describe config --json [KEY]"

// describeVerb is `describe --json` and `describe config --json [KEY]`;
// anything else exits 2 naming describe --json.
func describeVerb(args []string, stdout, stderr io.Writer) int {
	asJSON, words := false, []string{}
	for _, a := range args {
		if a == "--json" {
			asJSON = true
		} else {
			words = append(words, a)
		}
	}
	switch {
	case !asJSON:
	case len(words) == 0:
		if !writeJSON(stdout, stderr, describeAnswer()) {
			return exitUsage
		}
		return exitOK
	case words[0] == "config" && len(words) <= 2:
		key := ""
		if len(words) == 2 {
			key = words[1]
		}
		return configRead(key, stdout, stderr)
	}
	fmt.Fprintln(stderr, describeUse)
	return exitUsage
}

type needRow struct {
	Name     string `json:"name"`
	Kind     string `json:"kind"`
	Why      string `json:"why"`
	Optional bool   `json:"optional"`
}

type verbRow struct {
	Name    string `json:"name"`
	Summary string `json:"summary"`
	Top     bool   `json:"top"`
}

// readRow is one of describe's reads; WallS, above 0, is its wall in place
// of the suite's 1 s (commons GUIDE §11), and is left out when 0.
type readRow struct {
	Kind  string   `json:"kind"`
	Name  string   `json:"name"`
	Argv  []string `json:"argv"`
	WallS float64  `json:"wall_s,omitempty"`
}

type describeOut struct {
	Schema  string    `json:"schema"`
	OK      bool      `json:"ok"`
	Tool    string    `json:"tool"`
	Version string    `json:"version"`
	Summary string    `json:"summary"`
	Repo    string    `json:"repo"`
	Plugin  string    `json:"plugin"`
	Needs   []needRow `json:"needs"`
	Verbs   []verbRow `json:"verbs"`
	Reads   []readRow `json:"reads"`
}

func describeAnswer() describeOut {
	return describeOut{
		Schema: "agentik.describe/1", OK: true, Tool: "relay", Version: version,
		Summary: "Runs a queue of rows unattended, each in its own worktree and branch.",
		Repo:    strings.TrimPrefix(modulePath, "github.com/"), Plugin: "relay@agentik",
		Needs: []needRow{
			{"claude", "program", "runs each row's session, and must accept --max-turns 1 --version", false},
			{"git", "program", "makes each row's worktree and branch, and reads the repo's root", false},
			{"go", "toolchain", "builds the binary", false},
			{"tmux", "program", "opens a run's windows; without it a run writes file windows", true},
			{"caffeinate", "program", "keeps the machine awake while a run works; the config may turn it off", true},
		},
		Verbs: usageVerbs(),
		Reads: []readRow{
			{Kind: "config", Name: "settings", Argv: []string{"describe", "config", "--json"}},
			{Kind: "doctor", Name: "doctor", Argv: []string{"doctor", "--json"}},
			{Kind: "status", Name: "run", Argv: []string{"status", "--json"}, WallS: 2.5},
		},
	}
}

// usageVerbs is each verb of usage but version, in its order, with
// usage's own words for it: a verb on two lines once, its words joined.
func usageVerbs() []verbRow {
	var b strings.Builder
	usage(&b)
	gap := regexp.MustCompile(`\s{2,}`)
	var rows []verbRow
	at := map[string]int{}
	for _, l := range strings.Split(b.String(), "\n") {
		if !strings.HasPrefix(l, "  ") || strings.HasPrefix(l, "   ") {
			continue
		}
		parts := gap.Split(strings.TrimSpace(l), -1)
		if len(parts) < 2 || parts[0] == "version" {
			continue
		}
		name, words := parts[0], parts[len(parts)-1]
		if i, ok := at[name]; ok {
			rows[i].Summary += "; " + words
			continue
		}
		at[name] = len(rows)
		rows = append(rows, verbRow{name, words, false})
	}
	return rows
}

type layerRow struct {
	Name    string  `json:"name"`
	Path    *string `json:"path"`
	Present bool    `json:"present"`
	Travels bool    `json:"travels"`
}

type sourceRow struct {
	Layer string  `json:"layer"`
	Path  *string `json:"path"`
	Line  *int    `json:"line"`
}

type changeRow struct {
	Kind    string  `json:"kind"`
	Command *string `json:"command"`
	Path    *string `json:"path"`
	Block   *string `json:"block"`
	Note    *string `json:"note"`
}

type valueRow struct {
	Layer string  `json:"layer"`
	Value any     `json:"value"`
	Path  *string `json:"path,omitempty"`
	Line  *int    `json:"line,omitempty"`
}

type settingRow struct {
	Key     string     `json:"key"`
	Value   any        `json:"value"`
	Default any        `json:"default"`
	Type    string     `json:"type"`
	Choices []string   `json:"choices"`
	Summary string     `json:"summary"`
	Source  sourceRow  `json:"source"`
	Change  changeRow  `json:"change"`
	Live    bool       `json:"live"`
	Values  []valueRow `json:"values"`
}

type warningRow struct {
	Key    string `json:"key"`
	Reason string `json:"reason"`
	Value  any    `json:"value"`
	Path   string `json:"path"`
	Line   int    `json:"line"`
}

type configOut struct {
	Schema   string       `json:"schema"`
	OK       bool         `json:"ok"`
	Tool     string       `json:"tool"`
	Layers   []layerRow   `json:"layers"`
	Settings []settingRow `json:"settings"`
	Warnings []warningRow `json:"warnings"`
}

type readError struct {
	Code    string  `json:"code"`
	Message string  `json:"message"`
	Remedy  *string `json:"remedy"`
}

type configFailed struct {
	Schema string    `json:"schema"`
	OK     bool      `json:"ok"`
	Tool   string    `json:"tool"`
	Error  readError `json:"error"`
}

// setting is one of the eleven keys (R6, R8; RV1 R4 added enabled): its type, choices, summary,
// its value in a Config, and a layer's written text as that type.
type setting struct {
	key, typ, summary string
	choices           []string
	value             func(effects.Config) any
	written           func(string) any
}

func orNull(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func asWritten(s string) any { return s }

func secret(s string) any {
	if s == "" {
		return nil
	}
	return "(set)"
}

// settings are the eleven, in the order a person meets them. Every default is
// what LoadConfig gives with no file (shipped), never typed here.
var settings = []setting{
	{"tmux", "string", "Whether a run opens tmux windows: when tmux is there, never, or always.",
		[]string{"auto", "never", "required"}, tmuxRead, asWritten},
	{"allowed_tools", "string", "The tools a row's session may use without asking, passed to Claude Code as written.",
		nil, toolsRead, asWritten},
	{"caffeinate", "boolean", "Whether a run keeps the machine awake while it works.",
		nil, func(c effects.Config) any { return c.Caffeinate }, func(s string) any {
			if b, ok := (yaml.Node{Kind: yaml.Scalar, Str: s}).Bool(); ok {
				return b
			}
			return s
		}},
	{"band", "string", "Whether a run paces its spawns by the session tool's usage band or runs unpaced.",
		[]string{effects.BandPace, effects.BandOff}, func(c effects.Config) any { return c.Band }, asWritten},
	{"queue", "path", "The queue file a run reads, as a path inside the repo.",
		nil, func(c effects.Config) any { return c.Queue }, asWritten},
	{"merge", "string", "Not read by this tool: each row's own merge decides how its branch lands.",
		nil, func(c effects.Config) any { return orNull(c.Merge) }, asWritten},
	{"enabled", "string", "The session tool's key, read by it, whether a session expects a relay; the relay reads none.",
		effects.EnabledChoices, func(c effects.Config) any { return orNull(c.Enabled) }, asWritten},
	{"packets", "path", "A folder of packets the gate compares each row's committed packet against.",
		nil, func(c effects.Config) any { return orNull(c.Packets) }, asWritten},
	{"verify_seconds", "integer", "The seconds a row's verify line may run before it is cut and read red.",
		nil, func(c effects.Config) any { return int(c.VerifyLimit() / time.Second) }, func(s string) any {
			if n, ok := (yaml.Node{Kind: yaml.Scalar, Str: s}).Int(); ok {
				return n
			}
			return s
		}},
	{"ntfy.url", "string", "The server a run's notices are sent to; unset, they go to the log.",
		nil, func(c effects.Config) any { return orNull(c.Ntfy.URL) }, asWritten},
	{"ntfy.topic", "secret", "The topic a run's notices are sent to.",
		nil, func(c effects.Config) any { return secret(c.Ntfy.Topic) }, secret},
}

// tmuxRead is tmux as the run reads it, TmuxMode's answer (an empty value
// is auto); a value TmuxMode refuses reads as written, with its choice
// warning (AK8 review 1, R1-F1).
func tmuxRead(c effects.Config) any {
	if mode, err := c.TmuxMode(); err == nil {
		return mode
	}
	return c.Tmux
}

// toolsRead is allowed_tools as the run passes it: an empty value is
// DefaultAllowedTools, as plan and the orchestrator read it (R1-F1).
func toolsRead(c effects.Config) any {
	if c.AllowedTools == "" {
		return effects.DefaultAllowedTools
	}
	return c.AllowedTools
}

const changeNote = "A run that is going keeps what it started with; the next run reads the change."

// noFiles is a file system holding nothing: LoadConfig over it gives what
// ships.
type noFiles struct{ effects.FS }

func (noFiles) Exists(string) bool { return false }

// absOnly answers a relative path as absent: outside a repo, LoadConfig's
// repo files are relative names and are never read under the cwd (R2).
type absOnly struct{ effects.FS }

func (f absOnly) Exists(p string) bool { return filepath.IsAbs(p) && f.FS.Exists(p) }
func (f absOnly) ReadFile(p string) ([]byte, error) {
	if !filepath.IsAbs(p) {
		return nil, fs.ErrNotExist
	}
	return f.FS.ReadFile(p)
}

// repoAbove is the first folder from dir up holding `.git`, a folder or a
// file; "" when none does.
func repoAbove(dir string) string {
	dir = filepath.Clean(dir)
	for {
		if _, err := os.Lstat(filepath.Join(dir, ".git")); err == nil {
			return dir
		}
		up := filepath.Dir(dir)
		if up == dir {
			return ""
		}
		dir = up
	}
}

// configRead is `describe config --json [KEY]`: the layers, the settings
// (KEY's alone, or none when no setting is KEY) and the warnings.
func configRead(key string, stdout, stderr io.Writer) int {
	repo := ""
	if cwd, err := describeCwd(); err == nil && filepath.IsAbs(cwd) {
		repo = repoAbove(cwd)
	}
	fsys := describeFS
	if repo == "" {
		fsys = absOnly{fsys}
	}
	cfg, err := loadConfig(fsys, getenv, repo)
	if err != nil {
		if !writeJSON(stdout, stderr, configFailed{"agentik.config/1", false, "relay",
			readError{"bad_file", strings.Join(strings.Fields(quotesNoValue(err)), " "), nil}}) {
			return exitUsage
		}
		return exitUsage
	}
	shipped, err := effects.LoadConfig(noFiles{}, func(string) string { return "" }, "")
	if err != nil { // what ships always loads; a failure here is a bug
		if !writeJSON(stdout, stderr, configFailed{"agentik.config/1", false, "relay", readError{"internal", err.Error(), nil}}) {
			return exitUsage
		}
		return exitUsage
	}
	paths := effects.ConfigPaths(fsys, getenv, repo)
	names := map[string]string{paths[0]: "user"}
	layers := []layerRow{{"default", nil, true, false}, {"user", &paths[0], fsys.Exists(paths[0]), true}}
	if repo != "" {
		names[paths[1]], names[paths[2]] = "repo", "local"
		layers = append(layers, layerRow{"repo", &paths[1], fsys.Exists(paths[1]), false},
			layerRow{"local", &paths[2], fsys.Exists(paths[2]), false})
	}
	if len(paths) > 3 {
		read := false
		for _, s := range cfg.Sources {
			read = read || s == paths[3]
		}
		names[paths[3]] = "session"
		layers = append(layers, layerRow{"session", &paths[3], read, false})
	}
	out := configOut{"agentik.config/1", true, "relay", layers, []settingRow{}, []warningRow{}}
	for _, s := range settings {
		row := settingRow{Key: s.key, Value: s.value(cfg), Default: s.value(shipped), Type: s.typ, Choices: s.choices,
			Summary: s.summary, Source: sourceRow{Layer: "default"}, Live: true}
		if row.Default != nil {
			row.Values = append(row.Values, valueRow{Layer: "default", Value: row.Default})
		}
		for _, kl := range cfg.Lines {
			if kl.Known && kl.Key == s.key {
				path, line := kl.Path, kl.Line
				row.Values = append(row.Values, valueRow{names[path], s.written(kl.Value), &path, &line})
				row.Source = sourceRow{names[path], &path, &line}
			}
		}
		if row.Values == nil {
			row.Values = []valueRow{}
		}
		row.Change = editFor(s, row, paths[0], func(p string) string { return fileSection(fsys, p) })
		if key == "" || key == s.key {
			out.Settings = append(out.Settings, row)
		}
	}
	for _, kl := range cfg.Lines {
		if !kl.Known {
			out.Warnings = append(out.Warnings, warningRow{kl.Key, "unknown", nil, kl.Path, kl.Line})
		}
	}
	if _, err := cfg.TmuxMode(); err != nil { // the line in force holds the value refused
		for _, row := range settingRows(cfg, "tmux") {
			out.Warnings = append(out.Warnings, warningRow{"tmux", "choice", cfg.Tmux, row.Path, row.Line})
		}
	}
	if !writeJSON(stdout, stderr, out) {
		return exitUsage
	}
	return exitOK
}

// settingRows is the one line in force of a known key, none when no layer
// sets it.
func settingRows(cfg effects.Config, key string) []effects.KeyLine {
	var last []effects.KeyLine
	for _, kl := range cfg.Lines {
		if kl.Known && kl.Key == key {
			last = []effects.KeyLine{kl}
		}
	}
	return last
}

// editFor is the edit that sets s (R6): the file of the layer in force
// when a person edits it (user, repo, local), else the user's; the block
// at the top level of the user's file, in a repo's under the section that
// file uses (sectionOf; AK8 review 1, N1).
func editFor(s setting, row settingRow, userFile string, sectionOf func(string) string) changeRow {
	path := userFile
	switch row.Source.Layer {
	case "user", "repo", "local":
		path = *row.Source.Path
	}
	indent, block := "", []string{}
	if path != userFile {
		block, indent = append(block, sectionOf(path)+":"), "  "
	}
	segs := strings.Split(s.key, ".")
	for i, seg := range segs[:len(segs)-1] {
		block = append(block, indent+strings.Repeat("  ", i)+seg+":")
	}
	block = append(block, indent+strings.Repeat("  ", len(segs)-1)+segs[len(segs)-1]+": "+blockValue(s, row.Value))
	text, note := strings.Join(block, "\n"), changeNote
	return changeRow{Kind: "edit", Path: &path, Block: &text, Note: &note}
}

// fileSection is the section of a repo, local or session file that
// LoadConfig reads: `relay`, else the old `agent-relay` when the file holds
// that one alone, so a pasted block never gives the file a second section
// (AK8 review 1, N1).
func fileSection(fsys effects.FS, path string) string {
	if src, err := fsys.ReadFile(path); err == nil {
		if root, err := yaml.Parse(src); err == nil {
			_, nw := root.Get("relay")
			_, old := root.Get("agent-relay")
			if old && !nw {
				return "agent-relay"
			}
		}
	}
	return "relay"
}

// blockValue is v as it would stand in a YAML file: VALUE for a secret or
// an unset key, a string quoted where the plain form would read otherwise.
func blockValue(s setting, v any) string {
	switch x := v.(type) {
	case bool:
		return strconv.FormatBool(x)
	case int:
		return strconv.Itoa(x)
	case string:
		if s.typ == "secret" {
			break
		}
		if x == "" || x != strings.TrimSpace(x) || strings.ContainsAny(x, ":#{}[],&*!|>'\"%@`\\") || strings.HasPrefix(x, "-") || strings.HasPrefix(x, "?") {
			return strconv.Quote(x)
		}
		return x
	}
	return "VALUE"
}

// quotesNoValue is a config error as describe and doctor print it: a parse
// refusal that quotes a character of a value (yaml's reserved indicator and
// unsupported escape) names its file, line and fault and not the character,
// since the value may be the ntfy topic (AK8 review 1, N4). Every other
// error reads as LoadConfig wrote it.
// loadConfig is effects.LoadConfig as every verb reads it: a refusal comes
// back as quotesNoValue prints it, so plan, run, gate, run --orchestrate's
// refusal, describe and doctor print no character of a value, the ntfy
// topic among them (AK8 review 2, R2-F1). LoadConfig's own answer stands
// (the packet's R1); the masked error wraps nothing, so no caller reaches
// the value through it. describe's read of what ships is the one other call.
func loadConfig(fsys effects.FS, env func(string) string, repo string) (effects.Config, error) {
	return maskConfig(effects.LoadConfig(fsys, env, repo))
}

// loadUserConfig is effects.LoadUserConfig, its refusal masked as
// loadConfig's: doctor's read where no repo stands (packet
// dr3-relay-doctor-folder, R2).
func loadUserConfig(fsys effects.FS, env func(string) string) (effects.Config, error) {
	return maskConfig(effects.LoadUserConfig(fsys, env))
}

// maskConfig is a config read with its error as quotesNoValue prints it.
func maskConfig(cfg effects.Config, err error) (effects.Config, error) {
	if err != nil {
		if s := quotesNoValue(err); s != err.Error() {
			err = errors.New(s)
		}
	}
	return cfg, err
}

func quotesNoValue(err error) string {
	s := err.Error()
	var ye *yaml.Error
	if errors.As(err, &ye) {
		for _, fault := range []string{"reserved indicator", "unsupported escape"} {
			if strings.HasPrefix(ye.Msg, fault+" ") && strings.HasSuffix(s, ye.Msg) {
				return strings.TrimSuffix(s, ye.Msg) + fault
			}
		}
	}
	return s
}
