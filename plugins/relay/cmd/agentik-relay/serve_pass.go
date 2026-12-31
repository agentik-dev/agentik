package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

// serveName is the Python side the four service verbs pass to (rl1-serve R9).
const serveName = "agentik-relay-serve"

// servePass is whether a line is the Python side's: serve, ps, say, and
// stop with one positional argument; stop with none stays the night's.
func servePass(args []string) bool {
	switch args[0] {
	case "serve", "ps", "say":
		return true
	case "stop":
		var chain, now, wait bool
		for _, a := range args[1:] {
			switch {
			case a == "--now" && !now:
				now = true
			case (a == "--wait" || strings.HasPrefix(a, "--wait=")) && !wait:
				wait = true
			case !strings.HasPrefix(a, "-") && !chain:
				chain = true
			default:
				return false
			}
		}
		return chain
	}
	return false
}

// serveSide runs agentik-relay-serve with the arguments unchanged: the file
// beside the binary's own resolved path, else the first on PATH; with
// neither, one line naming make install and exit 3.
func (app cliDeps) serveSide(args []string, stderr io.Writer) int {
	bin := ""
	if self, err := app.selfPath(); err == nil {
		if real, err := filepath.EvalSymlinks(self); err == nil {
			if p := filepath.Join(filepath.Dir(real), serveName); isExec(p) {
				bin = p
			}
		}
	}
	if bin == "" {
		if p, err := exec.LookPath(serveName); err == nil {
			bin = p
		}
	}
	if bin == "" {
		fmt.Fprintf(stderr, "relay %s: %s is not installed; nothing started. Run /relay:install-cli or install from the relay checkout:\n    make install\n", args[0], serveName)
		return exitNotBuilt
	}
	err := app.execServe(bin, append([]string{bin}, args...))
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return ee.ExitCode()
	}
	if err != nil {
		fmt.Fprintf(stderr, "relay %s: %v\n", args[0], err)
		return exitUsage
	}
	return exitOK
}

func isExec(p string) bool {
	fi, err := os.Stat(p)
	return err == nil && fi.Mode().IsRegular() && fi.Mode()&0o111 != 0
}
