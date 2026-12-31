package main

import (
	"fmt"
	"io"
	"os"
	"slices"

	"github.com/agentik-dev/cli-base/render"
	"github.com/agentik-dev/cli-base/term"
)

// valueFlags holds, for each verb that reads --json, its flags that take the
// next argument. The verbs' own parsers read them here (plan names its own
// four as it reads them), so an argument that is a value is one for both.
var valueFlags = map[string][]string{
	"clean":    nil,
	"describe": nil,
	"doctor":   {"--verify", "--line", "--plugin-root"},
	"gate":     nil,
	"kill":     nil,
	"plan":     {"--queue", "--rows", "--until", "--measure-seconds"},
	"report":   {"--night", "--write"},
	"resume":   nil,
	"run":      {"--rows", "--until", "--max-sittings", "--max-usd", "--parallel", "--words", "--measure-seconds", "--stall-seconds"},
	"status":   {"--night", "--watch"},
	"stop":     nil,
}

// takeUXFlag sets the surface flag a names in f; false when a is none.
func takeUXFlag(f *term.Flags, a string) bool {
	switch a {
	case "--plain":
		f.Plain = true
	case "--accessible":
		f.Accessible = true
	case "--no-input":
		f.NoInput = true
	case "--color":
		f.Color = true
	case "--ascii":
		f.ASCII = true
	case "--no-color":
		f.Color = false
	default:
		return false
	}
	return true
}

// splitUXArgs takes the Cross-Project CLI Style Guide's surface flags off args
// in the two places they are relay's: in front of the verb, and among the
// arguments of status, the one verb that reads them, before `--` and never as
// a flag's value. Every other argument stays as it was given, so a verb's
// flag keeps its value, a verb refuses what it does not know, and say, serve
// and hook pass theirs on whole. --json is never taken: each verb reads it.
func splitUXArgs(args []string) (term.Flags, []string) {
	var f term.Flags
	for len(args) > 0 && takeUXFlag(&f, args[0]) {
		args = args[1:]
	}
	if len(args) == 0 || args[0] != "status" {
		return f, args
	}
	rest := []string{"status"}
	for i := 1; i < len(args); i++ {
		a := args[i]
		if a == "--" {
			return f, append(rest, args[i:]...)
		}
		if slices.Contains(valueFlags["status"], a) && i+1 < len(args) {
			rest = append(rest, a, args[i+1])
			i++
		} else if !takeUXFlag(&f, a) {
			rest = append(rest, a)
		}
	}
	return f, rest
}

// asksJSON is whether args, a verb and its arguments, hold the verb's own
// --json: before `--`, no flag's value, and on a verb that reads it itself.
func asksJSON(args []string) bool {
	if len(args) == 0 || servePass(args) {
		return false
	}
	values, ok := valueFlags[args[0]]
	if !ok {
		return false
	}
	for i := 1; i < len(args) && args[i] != "--"; i++ {
		if args[i] == "--json" {
			return true
		}
		if slices.Contains(values, args[i]) {
			i++
		}
	}
	return false
}

func isTTYWriter(w io.Writer) bool {
	f, ok := w.(*os.File)
	if !ok {
		return false
	}
	fi, err := f.Stat()
	return err == nil && fi.Mode()&os.ModeCharDevice != 0
}

// relayMode resolves the terminal surface mode for w under global flags f.
// For --watch on non-file test buffers (where watch tests capture Screen redraw
// frames into a bytes.Buffer), watchTTY allows Screen mode unless --plain,
// TERM=dumb, CI, or accessible environment variables disable redraws.
func relayMode(f term.Flags, w io.Writer, watchTTY bool) (term.Mode, error) {
	_, isFile := w.(*os.File)
	stdoutTTY := isTTYWriter(w)
	if watchTTY && !isFile {
		stdoutTTY = true
	}
	env := getenv
	if env == nil {
		env = os.Getenv
	}
	return term.ChooseWith(f, term.Ends{Stdout: stdoutTTY, Stdin: false}, env, term.ChooseOpts{
		AccessibleEnv: "AGENTIK_ACCESSIBLE",
	})
}

func writeRefusal(w io.Writer, f term.Flags, r render.Refusal) {
	m, err := relayMode(f, w, false)
	if err != nil {
		m = term.Mode{Surface: term.Plain}
	}
	width := term.DefaultWidth
	var lines []string
	if m.Surface == term.Screen {
		lines = r.CardWith(m, width, render.RefusalCatalog{})
	} else {
		lines = r.LinesWith(term.Glyphs.For(m), width, render.RefusalCatalog{})
	}
	for _, ln := range lines {
		fmt.Fprintln(w, ln)
	}
}

// doctorJSON keeps the original doctor scan, including a --json past --.
func doctorJSON(args []string) bool { return slices.Contains(args, "--json") }
