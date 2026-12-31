package hooks

import (
	"errors"
	"io/fs"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func (f *Fake) Exists(path string) bool {
	for name := range f.Files {
		if name == path || strings.HasPrefix(name, path+string(filepath.Separator)) {
			return true
		}
	}
	return false
}

func (f *Fake) PidDir() (string, error) { return "", nil }

// Fake is the test Effects: porcelain and head per directory, files by path.
// A directory absent from Porcelain or Heads fails as git would outside a repo.
type Fake struct {
	Porcelain map[string]string
	Heads     map[string]string
	Files     map[string][]byte
	WriteErr  error
	Clock     time.Time
}

var errNotRepo = errors.New("fake: not a git repository")

func (f *Fake) StatusPorcelain(dir string) (string, error) {
	p, ok := f.Porcelain[dir]
	if !ok {
		return "", errNotRepo
	}
	return p, nil
}

func (f *Fake) Head(dir string) (string, error) {
	h, ok := f.Heads[dir]
	if !ok {
		return "", errNotRepo
	}
	return h, nil
}

func (f *Fake) ReadFile(path string) ([]byte, error) {
	b, ok := f.Files[path]
	if !ok {
		return nil, fs.ErrNotExist
	}
	return b, nil
}

func (f *Fake) WriteFile(path string, b []byte) error {
	if f.WriteErr != nil {
		return f.WriteErr
	}
	if f.Files == nil {
		f.Files = map[string][]byte{}
	}
	f.Files[path] = append([]byte(nil), b...)
	return nil
}

func (f *Fake) Now() time.Time { return f.Clock }

func TestInjectedStateRoot(t *testing.T) {
	base := t.TempDir()
	env := func(k string) string {
		if k == "XDG_STATE_HOME" {
			return base
		}
		return ""
	}
	old := filepath.Join(base, stateNames[1])
	file := filepath.Join(old, "sessions", "one", "start.json")
	fx := &Fake{Files: map[string][]byte{file: nil}}
	if got := statePath(env, "one", fx.Exists); got != file {
		t.Fatalf("state path = %q, want fake's %q", got, file)
	}
}
