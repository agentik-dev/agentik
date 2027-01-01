package main

import (
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/testtime"
)

// slowTop makes w's top note that it started, then sleep 30 s: a read of
// the idle share that a signal must cut.
func slowTop(t *testing.T, w waitWorld) (started string) {
	t.Helper()
	started = filepath.Join(t.TempDir(), "top")
	dir := strings.Split(w.path, string(os.PathListSeparator))[0]
	if err := os.WriteFile(filepath.Join(dir, "top"), []byte("#!/bin/sh\n: > "+started+"\nexec sleep 30\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	return started
}

// TestLoadWait_SignalInIdleRead (row 282, fix 1 item 4; review 1's
// TestRev1_SignalInIdleRead): SIGTERM while the built relay reads the
// machine's idle share, before it says that it waits, ends plan, gate and
// a dry run with exit 1 and the stop line, 2 seconds after the signal at
// most: the read hears the trap too. No measured line starts and nothing
// is stored.
func TestLoadWait_SignalInIdleRead(t *testing.T) {
	for _, args := range [][]string{{"plan", "--rows", "r"}, {"gate", "r"}, {"run", "--dry", "--rows", "r"}} {
		w := newWaitWorld(t, true, args[0] == "gate", readsOK)
		top := slowTop(t, w)
		cmd, stderr, stdout, done := w.start(t, args...)
		for end := time.Now().Add(testtime.Scaled(20 * time.Second)); ; time.Sleep(5 * time.Millisecond) {
			if _, err := os.Stat(top); err == nil {
				break
			}
			select {
			case <-done:
				t.Fatalf("relay %s ended (%v) before it read the idle share; stderr:\n%s", args[0], cmd.ProcessState, stderr())
			default:
			}
			if time.Now().After(end) {
				t.Fatalf("relay %s never read the idle share; stderr:\n%s", args[0], stderr())
			}
		}
		cmd.Process.Signal(syscall.SIGTERM)
		select {
		case <-done:
		case <-time.After(testtime.Scaled(2 * time.Second)):
			t.Fatalf("relay %s is alive %s after SIGTERM in its idle read; stderr:\n%s", args[0], testtime.Scaled(2*time.Second), stderr())
		}
		if code := cmd.ProcessState.ExitCode(); code != 1 || !strings.HasSuffix(stderr(), "relay "+args[0]+": stopped by signal:SIGTERM\n") || stdout.Len() != 0 {
			t.Errorf("relay %s: exit %d, stdout %q, stderr:\n%s", args[0], code, stdout, stderr())
		}
		if b, err := os.ReadFile(w.mark); err == nil {
			t.Errorf("relay %s: make ran %d times after the signal", args[0], len(b))
		}
		if b, err := os.ReadFile(w.memo()); err == nil {
			t.Errorf("relay %s: the memo after the signal: %s", args[0], b)
		}
	}
}
