package night

import (
	"errors"
	"strings"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

// The two ways make says that it has no rule for `check` itself: GNU make
// 3.81's quoting and make 4's.
const (
	noRule381 = "make: *** No rule to make target `check'.  Stop."
	noRule4   = "make: *** No rule to make target 'check'.  Stop."
)

// TestProbe_NoneIsShown (row 282, fix 1 item 1): `verify: auto` has three
// answers. `make check` where the probe exits 0; none where the root holds
// no makefile or make says it has no rule for `check` itself, in either
// quoting; every other end is an error naming the exit and make's last
// line, never a repository without a verify line. The line with no
// `  Stop.` is a make that kept a makefile's -k (review 2's F1) and
// may have gone on past a missing include: no answer.
func TestProbe_NoneIsShown(t *testing.T) {
	for _, c := range []struct {
		name, last string
		exit       int
		err        error
		line, want string // want: a piece of the error; "" for an answer
	}{
		{name: "exit 0", line: "make check"},
		{name: "exit 0 with a warning", last: "Makefile:3: warning: overriding commands for target `x'", line: "make check"},
		{name: "no rule for check, make 3.81", exit: 2, last: noRule381},
		{name: "no rule for check, make 4", exit: 2, last: noRule4},
		{name: "no rule for check, gmake", exit: 2, last: "gmake: *** No rule to make target 'check'.  Stop."},
		{name: "no rule for check with no Stop., make 3.81", exit: 2, last: "make: *** No rule to make target `check'.", want: "exit 2: make: *** No rule to make target `check'."},
		{name: "no rule for check with no Stop., make 4", exit: 2, last: "make: *** No rule to make target 'check'.", want: "exit 2: make: *** No rule to make target 'check'."},
		{name: "more words after check's full stop", exit: 2, last: "make: *** No rule to make target 'check'. Remade.", want: "exit 2"},
		{name: "more words after Stop", exit: 2, last: "make: *** No rule to make target `check'.  Stop.  Again.", want: "exit 2"},
		{name: "a prerequisite of check under -k", exit: 2, last: "make: *** No rule to make target `gen.txt', needed by `check'.", want: "exit 2: make: *** No rule to make target `gen.txt', needed by `check'."},
		{name: "no makefile", exit: 3, last: "relay: no makefile"},
		{name: "a prerequisite of check, make 3.81", exit: 2, last: "make: *** No rule to make target `gen.txt', needed by `check'.  Stop.", want: "exit 2: make: *** No rule to make target `gen.txt', needed by `check'"},
		{name: "a prerequisite of check, make 4", exit: 2, last: "make: *** No rule to make target 'gen.txt', needed by 'check'.  Stop.", want: "exit 2: make: *** No rule to make target 'gen.txt', needed by 'check'"},
		{name: "a missing include", exit: 2, last: "make: *** No rule to make target 'local.mk'.  Stop.", want: "exit 2: make: *** No rule to make target 'local.mk'"},
		{name: "a target named check2", exit: 2, last: "make: *** No rule to make target 'check2'.  Stop.", want: "exit 2"},
		{name: "spaces for a tab", exit: 2, last: "Makefile:2: *** missing separator.  Stop.", want: "exit 2: Makefile:2: *** missing separator."},
		{name: "an error call", exit: 2, last: "Makefile:2: *** set REV_FOO.  Stop.", want: "exit 2: Makefile:2: *** set REV_FOO."},
		{name: "a makefile that is a directory", exit: 2, last: "make: *** Makefile: Is a directory.  Stop.", want: "exit 2"},
		{name: "a makefile that cannot be read", exit: 3, last: "relay: Makefile cannot be read", want: "exit 3: relay: Makefile cannot be read"},
		{name: "exit 2 with no words", exit: 2, want: "exit 2: no output"},
		{name: "the no-rule words under exit 1", exit: 1, last: noRule4, want: "exit 1"},
		{name: "the no-makefile words under exit 2", exit: 2, last: "relay: no makefile", want: "exit 2"},
		{name: "Apple's stub", exit: 1, last: "xcrun: error: invalid active developer path (/nonexistent)", want: "exit 1: xcrun: error"},
		{name: "126", exit: 126, last: "sh: make: Permission denied", want: "exit 126: sh: make: Permission denied"},
		{name: "127", exit: 127, last: "sh: make: command not found", want: "exit 127: sh: make: command not found"},
		{name: "128", exit: 128, want: "exit 128"},
		{name: "cut", exit: effects.CutExit, last: noRule4, want: "did not finish: exit 124"},
		{name: "killed", exit: -1, want: "did not finish: exit -1"},
		{name: "killed under sh", exit: 143, want: "did not finish: exit 143"},
		{name: "cannot start", exit: -1, err: errors.New("the probe could not start"), want: "the probe could not start"},
	} {
		t.Run(c.name, func(t *testing.T) {
			sh := &effects.FakeShell{Results: map[string]effects.ShellResult{verifyProbe: {Exit: c.exit, Last: c.last, Err: c.err}}}
			line, err := verifyLine(sh, "/root", "auto")
			switch {
			case c.want == "" && (err != nil || line != c.line):
				t.Errorf("verifyLine = %q, %v; want %q, no error", line, err, c.line)
			case c.want != "" && (err == nil || line != "" || !strings.Contains(err.Error(), c.want)):
				t.Errorf("verifyLine = %q, %v; want an error with %q", line, err, c.want)
			}
		})
	}
}

// TestProbe_TheLine: the probe is another line than the one a relay before
// this change stored, so the memo holds no old answer to it (fix 1 item
// 2); make's words are read in the C locale.
func TestProbe_TheLine(t *testing.T) {
	if verifyProbe == "make -n check >/dev/null 2>&1" {
		t.Fatal("the probe is the old line, so the memo's old answers are answers to it")
	}
	if !strings.Contains(verifyProbe, "LC_ALL=C make -n MAKEFLAGS=n check") {
		t.Errorf("the probe %q does not run make in the C locale with a command-line MAKEFLAGS", verifyProbe)
	}
}
