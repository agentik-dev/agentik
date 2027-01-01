package main

import (
	"bytes"
	"io"
	"strings"
	"testing"
)

type brokenPipe struct{}

func (brokenPipe) Write([]byte) (int, error) { return 0, io.ErrClosedPipe }

// TestR2_JSONToAClosedOutputExits2: a --json verb whose stdout refuses the
// write says so on stderr and exits 2, never 0 with nothing written.
func TestR2_JSONToAClosedOutputExits2(t *testing.T) {
	var diag bytes.Buffer
	code := run([]string{"describe", "--json"}, strings.NewReader(""), brokenPipe{}, &diag)
	if code != exitUsage || !strings.Contains(diag.String(), "writing JSON") {
		t.Fatalf("describe --json to a closed output: exit %d, stderr %q", code, diag.String())
	}
}
