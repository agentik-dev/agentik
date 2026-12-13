package packet

import (
	"path/filepath"
	"strings"
	"testing"
)

// TestPW1_7_AdversaryPage (PW1 R1): the adversary's tools are exactly these,
// and its page says what Write is for, where it writes, and that text
// holding probe lines never goes through a shell line.
func TestPW1_7_AdversaryPage(t *testing.T) {
	dir := filepath.Join(copyIn(t, "../..", "plugin/agents"), "plugin", "agents")
	fm, bullets := ar72Agent(t, dir, "adversary")
	var tools string
	if v, ok := fm.Get("tools"); ok {
		tools, _ = v.String()
	}
	if want := "Read, Grep, Glob, Bash, Write, TaskStop"; tools != want {
		t.Errorf("adversary.md: tools %q, want %q", tools, want)
	}
	body := strings.Join(bullets, "\n")
	for _, say := range []string{
		"with `Write`, to an absolute path under a temp folder",
		"never goes through a heredoc or any other shell line",
		"With no file named, the report is your last message.",
	} {
		if !strings.Contains(body, say) {
			t.Errorf("adversary.md: no bullet says %q", say)
		}
	}
}
