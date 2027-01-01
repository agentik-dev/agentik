package effects

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/testtime"
)

// TestLoadWait_TrapEndsIdleRead: OSIdle's Ctx ends its read, which takes a
// second or more and up to idleWait: here a `top` that sleeps 30 s.
func TestLoadWait_TrapEndsIdleRead(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "top"), []byte("#!/bin/sh\nexec sleep 30\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir+string(os.PathListSeparator)+os.Getenv("PATH"))
	ctx, cancel := context.WithCancel(context.Background())
	time.AfterFunc(50*time.Millisecond, cancel)
	start := time.Now()
	if share, err := (OSIdle{Ctx: ctx}).Idle(); err == nil {
		t.Errorf("a read its context ended gave %v", share)
	}
	if took := time.Since(start); took > testtime.Scaled(2*time.Second) {
		t.Errorf("the read ended %s after its start, want at once", took)
	}
}
