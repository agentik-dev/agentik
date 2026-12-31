package night_test

import (
	"io"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/night"
)

// Hold the final events until RunRow has reaped and unregistered the child.
// Group is sampled during the post-exit sweep, before RunRow drains stdout.
type lateStream struct {
	effects.FakeSpawner
	effects.FakeProcs
	tree   string
	reader *io.PipeReader
	writer *io.PipeWriter
	once   sync.Once
}

func (s *lateStream) Start(sp effects.Spawn) (effects.Process, io.ReadCloser, error) {
	p, out, err := s.FakeSpawner.Start(sp)
	if err != nil {
		return nil, nil, err
	}
	out.Close()
	return p, s.reader, nil
}

func (s *lateStream) Group(pid int) ([]int, error) {
	if night.LiveChildren()[s.tree] == 0 {
		s.once.Do(func() {
			s.writer.Write(s.Out)
			s.writer.Close()
		})
	}
	return nil, nil
}

func TestLateStreamDoesNotSignalExitedGroup(t *testing.T) {
	w := newWorld(t)
	st, rp := w.stage(t, "a1")
	s := &lateStream{tree: st.Path}
	s.reader, s.writer = io.Pipe()
	defer s.writer.Close()
	defer s.reader.Close()
	var err error
	s.Out, err = os.ReadFile(filepath.Join("..", "effects", "testdata", "fakeclaude", "fixtures", "over.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	w.fx.Procs = s
	night.RunRow(w.fx, s, st, rp, nil, night.RunOptions{Context: 130000, Wall: time.Minute, Transcripts: w.transcripts})
	if lastOf(w.ledger.Written(), "ceiling") == nil {
		t.Fatal("the buffered ceiling event was not processed")
	}
	if got := s.Signals(); len(got) != 0 {
		t.Fatalf("signals after Wait: %v", got)
	}
}
