package night_test

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/relay"
	"github.com/agentik-dev/agentik-relay/internal/testtime"
)

// Two independent owners publish commands while a reader checks that
// every snapshot extends the previous one by whole records.
func TestControlAcrossProcesses(t *testing.T) {
	const copies = 16
	if len(os.Args) >= 3 && os.Args[len(os.Args)-3] == "--control-child" {
		path, line := os.Args[len(os.Args)-2], os.Args[len(os.Args)-1]
		ready := os.NewFile(3, "ready")
		if _, err := ready.Write([]byte{1}); err != nil {
			t.Fatal(err)
		}
		ready.Close()
		if _, err := io.Copy(io.Discard, os.Stdin); err != nil {
			t.Fatal(err)
		}
		for range copies {
			if err := night.WriteControl(effects.OSFS{}, path, line); err != nil {
				t.Fatal(err)
			}
		}
		return
	}

	w, q, opts, path := saidDuringPlan(t, "stop", time.Minute)
	ctx, cancel := context.WithTimeout(t.Context(), testtime.Scaled(20*time.Second))
	defer cancel()
	pipe := func() (*os.File, *os.File) {
		r, w, err := os.Pipe()
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { r.Close(); w.Close() })
		return r, w
	}
	ready, notify := pipe()
	wait, start := pipe()
	done := make(chan error, 2)
	left := 0
	defer func() {
		cancel()
		for ; left > 0; left-- {
			<-done
		}
	}()
	for _, line := range []string{"kill r1", "stop"} {
		cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestControlAcrossProcesses$", "--", "--control-child", path, line)
		cmd.Stdin, cmd.ExtraFiles = wait, []*os.File{notify}
		var output bytes.Buffer
		cmd.Stdout, cmd.Stderr = &output, &output
		if err := cmd.Start(); err != nil {
			t.Fatal(err)
		}
		left++
		go func() {
			err := cmd.Wait()
			if err != nil {
				err = fmt.Errorf("%w: %s", err, output.String())
			}
			done <- err
		}()
	}
	notify.Close()
	if _, err := io.ReadFull(ready, make([]byte, 2)); err != nil {
		t.Fatal(err)
	}
	start.Close()
	prev := "stop\n"
	for {
		b, err := os.ReadFile(path)
		s := string(b)
		if err != nil || !strings.HasPrefix(s, prev) || !strings.HasSuffix(s, "\n") {
			t.Fatalf("snapshot %q after %q: %v", s, prev, err)
		}
		if left == 0 {
			if strings.Count(s, "stop\n") != copies+1 || strings.Count(s, "kill r1\n") != copies {
				t.Fatalf("lost commands: %q", s)
			}
			break
		}
		prev = s
		select {
		case err := <-done:
			left--
			if err != nil {
				t.Fatal(err)
			}
		case <-time.After(time.Millisecond):
		}
	}
	at := w.fx.Clock.Now().Add(time.Minute)
	if err := os.Chtimes(path, at, at); err != nil {
		t.Fatal(err)
	}
	if n := runNight(t, w, q, opts); n.Reason != relay.OwnerKill || count(w.ledger.Written(), "spawn") != 0 {
		t.Fatalf("combined commands: %s, want owner-kill before spawn", n.Reason)
	}
}
