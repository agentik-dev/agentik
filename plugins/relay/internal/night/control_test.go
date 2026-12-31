package night

import (
	"errors"
	"reflect"
	"testing"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

func TestReadControl(t *testing.T) {
	fs := &effects.FakeFS{}
	p := ControlPath("/s", "2026-09-22-1")
	if stop, kills := ReadControl(fs, p); stop || kills != nil {
		t.Fatalf("no file: %v %v", stop, kills)
	}
	for _, l := range []string{"kill a8", "junk line here", "stop", "kill"} {
		if err := WriteControl(fs, p, l); err != nil {
			t.Fatal(err)
		}
	}
	stop, kills := ReadControl(fs, p)
	if !stop || !reflect.DeepEqual(kills, []string{"a8", "*"}) {
		t.Fatalf("got %v %v", stop, kills)
	}
}

func TestControlReadFailurePreservesCommands(t *testing.T) {
	path := ControlPath("/state", "night")
	want := errors.New("unreadable")
	fs := &effects.FakeFS{Files: map[string][]byte{path: []byte("stop\n")}, Err: map[string]error{path: want}}
	if err := WriteControl(fs, path, "kill"); !errors.Is(err, want) {
		t.Fatal(err)
	}
	if len(fs.Files) != 1 || string(fs.Files[path]) != "stop\n" {
		t.Fatal(fs.Files)
	}
}

func TestControlAgeUsesInjectedClock(t *testing.T) {
	path := ControlPath("/state", "night")
	at := time.Unix(42, 0)
	fs := &effects.FakeFS{Files: map[string][]byte{path: []byte("stop\n")}, Modified: map[string]time.Time{path: at}}
	if stop, _, err := OpenControl(fs, path, at); !stop || err != nil {
		t.Fatalf("at plan start: %v, %v", stop, err)
	}
	if stop, _, err := OpenControl(fs, path, at.Add(time.Second)); stop || err != nil || fs.Exists(path) {
		t.Fatalf("leftover: %v, %v", stop, err)
	}
}

// A short read can end just before a row name. It must never be treated
// as a complete "kill" targeting all rows, or replace the existing command.
type partialControlFS struct{ effects.FS }

func (partialControlFS) ReadFile(string) ([]byte, error) {
	return []byte("kill"), errors.New("short read")
}

func TestControlPartialReadIsNotACommand(t *testing.T) {
	path := ControlPath("/state", "night")
	fs := &effects.FakeFS{Files: map[string][]byte{path: []byte("kill one\n")}}
	broken := partialControlFS{fs}
	if stop, kills := ReadControl(broken, path); stop || len(kills) != 0 {
		t.Errorf("incomplete command: stop=%t kills=%v", stop, kills)
	}
	err := WriteControl(broken, path, "stop")
	if got := string(fs.Files[path]); err == nil || got != "kill one\n" {
		t.Fatalf("failed read replaced the control file: %q, %v", got, err)
	}
}

type failedControlRename struct{ effects.FS }

func (failedControlRename) Rename(string, string) error {
	return errors.New("rename failed")
}

func TestControlFailedPublicationKeepsPriorCommand(t *testing.T) {
	path := ControlPath("/state", "night")
	fs := &effects.FakeFS{Files: map[string][]byte{path: []byte("stop\n")}}
	if err := WriteControl(failedControlRename{fs}, path, "kill one"); err == nil {
		t.Fatal("failed publication reported success")
	}
	if len(fs.Files) != 1 || string(fs.Files[path]) != "stop\n" {
		t.Fatal(fs.Files)
	}
}
