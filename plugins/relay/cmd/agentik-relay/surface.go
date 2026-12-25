package main

import (
	"fmt"
	"io"
	"os"

	"github.com/agentik-dev/cli-base/render"
	"github.com/agentik-dev/cli-base/term"
)

// splitUXArgs extracts global Cross-Project CLI Style Guide flags while leaving
// --json in rest so every verb's existing flagSet keeps parsing --json.
func splitUXArgs(args []string) (term.Flags, []string) {
	var f term.Flags
	rest := make([]string, 0, len(args))
	afterDash := false
	for _, a := range args {
		if afterDash {
			rest = append(rest, a)
			continue
		}
		if a == "--" {
			afterDash = true
			rest = append(rest, a)
			continue
		}
		switch a {
		case "--json":
			f.JSON = true
			rest = append(rest, a)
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
			rest = append(rest, a)
		}
	}
	return f, rest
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
