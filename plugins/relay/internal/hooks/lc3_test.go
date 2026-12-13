package hooks

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// lc3File is the suite's file of shell lines (scripts/shell-lines.json,
// placed by agentik-commons' scripts/sync): each line with the commands bash
// and zsh run for it, which that repo's own test proves. A line is only ever
// read here, never run.
type lc3File struct {
	Schema string     `json:"schema"`
	Words  []string   `json:"words"` // the command names the answers are about
	Lines  []lc3Entry `json:"lines"`
}

type lc3Entry struct {
	ID    string     `json:"id"`
	Line  string     `json:"line"`
	Holds [][]string `json:"holds"` // the commands the line runs, each its words
}

const lc3Schema = "agentik.shell-lines/1"

// lc3Known is one line the reader is known to read otherwise than the shells.
type lc3Known struct {
	missed [][]string // held, and not named by the reader
	extra  [][]string // named by the reader, and not held
	unread bool       // the segments carry unreadMark: in a row the guards deny the line
	why    string     // what the reader does, from its code, else "not known"
}

// lc3Differs is every known difference, by the line's id in the file.
var lc3Differs = map[string]lc3Known{
	"redirect-before": {missed: [][]string{{"mimzo", "one"}},
		why: "stmt keeps a redirection where it is written, and commandWord steps over `<`, `<<` and `<<<` but not `>`: the command word is `>`"},
	"heredoc-script": {missed: [][]string{{"mimzo", "one"}, {"quorble", "three"}},
		why: "redir reads a heredoc's body only for its substitutions and reread a shell's -c string alone: the segment is `sh <<`, which stdinShell names"},
	"here-string-script": {missed: [][]string{{"mimzo", "one"}, {"zanby", "two"}},
		why: "redir gives a here-string as one word and reread reads a shell's -c string alone: the segment is `sh <<<` and that word, which stdinShell names"},

	"heredoc-bare":       lc3Heredoc([]string{"mimzo", "one"}),
	"heredoc-quoted":     lc3Heredoc([]string{"mimzo", "one"}),
	"heredoc-dash":       lc3Heredoc([]string{"mimzo", "one"}),
	"heredoc-two":        lc3Heredoc([]string{"mimzo", "one"}, []string{"zanby", "two"}),
	"heredoc-sub-bare":   lc3Heredoc([]string{"mimzo", "one"}),
	"heredoc-sub-quoted": lc3Heredoc([]string{"mimzo", "one"}),
	"heredoc-in-sub":     lc3Heredoc([]string{"mimzo", "one"}),
	"here-string": {missed: [][]string{{"mimzo", "one"}, {"quorble", "three"}},
		extra: [][]string{{"mimzo", "one", "<<<", "zanby two"}, {"quorble", "three", "<<<", "$()"}},
		why:   "redir gives a here-string as `<<<` and its word, a substitution in it as `$()`, and stmt keeps both among the command's words"},
	"redirect-between": {missed: [][]string{{"mimzo", "one", "two", "three"}, {"zanby", "four"}},
		extra: [][]string{{"mimzo", "one", ">", "out", "two", "2>&", "1", "three"}, {"zanby", "four", ">", "out"}},
		why:   lc3Redirects},
	"redirect-after": {missed: [][]string{{"mimzo", "one"}, {"zanby", "two", "3"}},
		extra: [][]string{{"mimzo", "one", "<", "/dev/null", ">>", "out"}, {"zanby", "two", "3", ">", "mimzo four"}},
		why:   lc3Redirects},
}

const lc3Redirects = "redir gives a redirection as its operator and its target, `&>` as `>`, and stmt keeps both among the command's words, in the order written"

// lc3Heredoc is the difference of a line whose commands, each fed by one
// heredoc, are named with `<<` as a last word.
func lc3Heredoc(fed ...[]string) lc3Known {
	k := lc3Known{missed: fed,
		why: "redir gives a heredoc as the word `<<`, its delimiter no word, and stmt keeps it among the command's words"}
	for _, c := range fed {
		k.extra = append(k.extra, append(slices.Clone(c), "<<"))
	}
	return k
}

// lc3Load reads the file's bytes. One that would leave nothing to compare is
// refused: another schema, no entries, no words, or an entry without its id,
// its line or its answer.
func lc3Load(data []byte) (lc3File, error) {
	var f lc3File
	if err := json.Unmarshal(data, &f); err != nil {
		return f, err
	}
	switch {
	case f.Schema != lc3Schema:
		return f, fmt.Errorf("schema %q, want %q", f.Schema, lc3Schema)
	case len(f.Words) == 0:
		return f, fmt.Errorf("no words")
	case len(f.Lines) == 0:
		return f, fmt.Errorf("no entries")
	}
	ids := map[string]bool{}
	for k, e := range f.Lines {
		if e.ID == "" || ids[e.ID] || e.Line == "" || e.Holds == nil {
			return f, fmt.Errorf("entry %d (id %q): an id of its own, a line and holds are each needed", k, e.ID)
		}
		ids[e.ID] = true
	}
	return f, nil
}

// lc3Less is the commands of a that b lacks, each once, in a's order.
func lc3Less(a, b [][]string) [][]string {
	var out [][]string
	for _, c := range a {
		same := func(d []string) bool { return slices.Equal(c, d) }
		if !slices.ContainsFunc(b, same) && !slices.ContainsFunc(out, same) {
			out = append(out, c)
		}
	}
	return out
}

// lc3Read is what read makes of one line: the commands it names whose name
// is one of words, and whether the line is unread. A command is a segment's
// words from its command word on.
func lc3Read(line string, words []string, read func(string) [][]string) (named [][]string, unread bool) {
	for _, seg := range read(line) {
		unread = unread || slices.Contains(seg, unreadMark)
		if c := commandWord(seg); c < len(seg) && slices.Contains(words, seg[c]) {
			named = append(named, seg[c:])
		}
	}
	return named, unread
}

// lc3Compare reads each line of f through read and gives one problem for
// each entry that breaks the rule: what read names is what the line holds
// and the line is read whole, or the entry is in known, which says exactly
// how it differs. Order and repeats mean nothing.
func lc3Compare(f lc3File, known map[string]lc3Known, read func(string) [][]string) []string {
	var problems []string
	there := map[string]bool{}
	for _, e := range f.Lines {
		there[e.ID] = true
		named, unread := lc3Read(e.Line, f.Words, read)
		missed, extra := lc3Less(e.Holds, named), lc3Less(named, e.Holds)
		differs := len(missed) > 0 || len(extra) > 0 || unread
		k, listed := known[e.ID]
		says := func(what string) {
			problems = append(problems, fmt.Sprintf("%s: %s: line %q: missed %q, extra %q, unread %v",
				e.ID, what, e.Line, missed, extra, unread))
		}
		switch {
		case !listed && differs:
			says("differs and is not listed")
		case listed && !differs:
			says("is listed and reads right")
		case listed && (len(lc3Less(missed, k.missed))+len(lc3Less(k.missed, missed)) > 0 ||
			len(lc3Less(extra, k.extra))+len(lc3Less(k.extra, extra)) > 0 || unread != k.unread):
			says(fmt.Sprintf("differs otherwise than listed (missed %q, extra %q, unread %v)", k.missed, k.extra, k.unread))
		case listed && strings.TrimSpace(k.why) == "":
			says("is listed with no reason")
		}
	}
	var gone []string
	for id := range known {
		if !there[id] {
			gone = append(gone, id+": is listed and the file has no such id")
		}
	}
	slices.Sort(gone)
	return append(problems, gone...)
}

// lc3Placed is the placed file, read through a copy (copyIn).
func lc3Placed(t *testing.T) lc3File {
	t.Helper()
	root := copyIn(t, "../..", "scripts/shell-lines.json")
	data, err := os.ReadFile(filepath.Join(root, "scripts", "shell-lines.json"))
	if err != nil {
		t.Fatal(err)
	}
	f, err := lc3Load(data)
	if err != nil {
		t.Fatalf("scripts/shell-lines.json: %v", err)
	}
	return f
}

// TestLC3_1_LinesRead: Segments reads each line of the suite's file as the
// shells do, but for the differences lc3Differs lists, which are exact.
func TestLC3_1_LinesRead(t *testing.T) {
	f := lc3Placed(t)
	for _, p := range lc3Compare(f, lc3Differs, Segments) {
		t.Error(p)
	}
	if t.Failed() {
		return
	}
	t.Logf("%d entries, %d match, %d listed", len(f.Lines), len(f.Lines)-len(lc3Differs), len(lc3Differs))
}

// TestLC3_2_CompareReports: on made-up entries, through the comparison the
// placed file gets, each way to break the rule is one problem that names the
// entry, and an entry that keeps it is none.
func TestLC3_2_CompareReports(t *testing.T) {
	one, two := []string{"mimzo", "one"}, []string{"zanby", "two"}
	entry := func(line string, holds ...[]string) lc3Entry {
		return lc3Entry{ID: "made-up", Line: line, Holds: holds}
	}
	listed := func(k lc3Known) map[string]lc3Known { return map[string]lc3Known{"made-up": k} }
	for _, c := range []struct {
		name  string
		entry lc3Entry
		known map[string]lc3Known
		want  string // what the one problem says; "" for none
	}{
		{"right", entry("mimzo one; zanby two", one, two), nil, ""},
		{"order and repeats", entry("mimzo one; zanby two; mimzo one", two, one), nil, ""},
		{"another name", entry("echo mimzo; COLOUR=red mimzo one", one), nil, ""},
		{"no command word", entry("COLOUR=red"), nil, ""},
		{"missed", entry("mimzo one", one, two), nil,
			`differs and is not listed: line "mimzo one": missed [["zanby" "two"]], extra [], unread false`},
		{"extra", entry("mimzo one; zanby two", one), nil,
			`differs and is not listed: line "mimzo one; zanby two": missed [], extra [["zanby" "two"]], unread false`},
		{"fewer words", entry("mimzo", one), nil, `missed [["mimzo" "one"]], extra [["mimzo"]], unread false`},
		{"joined words", entry("mimzo 'one two'", []string{"mimzo", "one", "two"}), nil,
			`missed [["mimzo" "one" "two"]], extra [["mimzo" "one two"]], unread false`},
		{"unread, its commands right", entry(`echo "$(`), nil, `differs and is not listed: line "echo \"$(": missed [], extra [], unread true`},

		{"listed, exact", entry("mimzo one", two), listed(lc3Known{missed: [][]string{two}, extra: [][]string{one}, why: "made up"}), ""},
		{"listed, unread", entry(`echo "$(`), listed(lc3Known{unread: true, why: "made up"}), ""},
		{"listed, reads right", entry("mimzo one", one), listed(lc3Known{missed: [][]string{one}, why: "made up"}), "is listed and reads right"},
		{"listed as unread, reads right", entry("mimzo one", one), listed(lc3Known{unread: true, why: "made up"}), "is listed and reads right"},
		{"listed, misses more", entry("echo red", one, two), listed(lc3Known{missed: [][]string{one}, why: "made up"}), "differs otherwise than listed"},
		{"listed, misses less", entry("mimzo one", one, two), listed(lc3Known{missed: [][]string{one, two}, why: "made up"}), "differs otherwise than listed"},
		{"listed, names more", entry("mimzo one", two), listed(lc3Known{missed: [][]string{two}, why: "made up"}), "differs otherwise than listed"},
		{"listed, names less", entry("echo red", two), listed(lc3Known{missed: [][]string{two}, extra: [][]string{one}, why: "made up"}), "differs otherwise than listed"},
		{"listed, unread and not said", entry(`echo "$(`, one), listed(lc3Known{missed: [][]string{one}, why: "made up"}), "differs otherwise than listed"},
		{"listed, said unread and read whole", entry("echo red", one), listed(lc3Known{missed: [][]string{one}, unread: true, why: "made up"}), "differs otherwise than listed"},
		{"listed, no reason", entry("echo red", one), listed(lc3Known{missed: [][]string{one}}), "is listed with no reason"},
		{"listed, not in the file", entry("mimzo one", one), map[string]lc3Known{"gone": {missed: [][]string{one}, why: "made up"}},
			"gone: is listed and the file has no such id"},
	} {
		f := lc3File{Schema: lc3Schema, Words: []string{"mimzo", "zanby"}, Lines: []lc3Entry{c.entry}}
		got := lc3Compare(f, c.known, Segments)
		switch {
		case c.want == "" && len(got) != 0:
			t.Errorf("%s: %q, want no problem", c.name, got)
		case c.want != "" && (len(got) != 1 || !strings.Contains(got[0], c.want)):
			t.Errorf("%s: %q, want one problem that says %q", c.name, got, c.want)
		}
	}
}

// TestLC3_3_FileRefused: a file that would leave nothing to compare is
// refused, and a key the test does not know is ignored.
func TestLC3_3_FileRefused(t *testing.T) {
	const whole = `{"schema": "agentik.shell-lines/1", "later": 1, "words": ["mimzo"],
		"lines": [{"id": "a", "later": [], "line": "mimzo", "holds": [["mimzo"]]}, {"id": "b", "line": "true", "holds": []}]}`
	if f, err := lc3Load([]byte(whole)); err != nil || len(f.Lines) != 2 {
		t.Fatalf("a whole file: %d entries, %v", len(f.Lines), err)
	}
	for _, c := range []struct{ name, old, new, want string }{
		{"another schema", "shell-lines/1", "shell-lines/2", "schema"},
		{"no schema", `"schema"`, `"scheme"`, "schema"},
		{"no entries", `"lines": [`, `"lines": [], "other": [`, "no entries"},
		{"no lines", `"lines"`, `"other"`, "no entries"},
		{"no words", `"words"`, `"other"`, "no words"},
		{"an entry with no line", `"line": "true"`, `"text": "true"`, "entry 1"},
		{"an entry with no holds", `"holds": []`, `"runs": []`, "entry 1"},
		{"an entry with no id", `"id": "b"`, `"name": "b"`, "entry 1"},
		{"an id twice", `"id": "b"`, `"id": "a"`, "entry 1"},
	} {
		data := strings.ReplaceAll(whole, c.old, c.new)
		if data == whole {
			t.Fatalf("%s: nothing changed", c.name)
		}
		if _, err := lc3Load([]byte(data)); err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%s: %v, want an error that says %q", c.name, err, c.want)
		}
	}
	for _, data := range []string{"", whole[:len(whole)-2]} {
		if _, err := lc3Load([]byte(data)); err == nil {
			t.Errorf("an empty file, or one cut short, is not refused: %q", data)
		}
	}
}
