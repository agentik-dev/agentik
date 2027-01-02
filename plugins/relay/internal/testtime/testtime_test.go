package testtime

import (
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// TestScaled holds the same cases as the root's tests/test_timing_helper.py.
func TestScaled(t *testing.T) {
	const name = "AGENTIK_TEST_TIME_FACTOR"
	for _, tc := range []struct {
		value    string
		in, want time.Duration
	}{
		{"", 5 * time.Second, 15 * time.Second},
		{"1", 5 * time.Second, 5 * time.Second},
		{"1", 250 * time.Millisecond, 250 * time.Millisecond},
		{"1.5", 10 * time.Second, 15 * time.Second},
		{"10", 2 * time.Second, 20 * time.Second},
		{"0", 5 * time.Second, 15 * time.Second},
		{"0.99", 5 * time.Second, 15 * time.Second},
		{"-2", 5 * time.Second, 15 * time.Second},
		{"fast", 5 * time.Second, 15 * time.Second},
		{"3x", 5 * time.Second, 15 * time.Second},
		{"nan", 5 * time.Second, 15 * time.Second},
		{"inf", 5 * time.Second, 15 * time.Second},
	} {
		t.Setenv(name, tc.value)
		if got := Scaled(tc.in); got != tc.want {
			t.Errorf("%s=%q: Scaled(%v) = %v, want %v", name, tc.value, tc.in, got, tc.want)
		}
	}
	os.Unsetenv(name) // t.Setenv restores the caller's value
	if got := Scaled(5 * time.Second); got != 15*time.Second {
		t.Errorf("%s unset: Scaled(5s) = %v, want 15s", name, got)
	}
}

// TestImportedByTestsAlone: no file of the binaries imports this package
// or testport.
func TestImportedByTestsAlone(t *testing.T) {
	read := 0
	err := filepath.WalkDir(filepath.Join("..", ".."), func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") ||
			strings.Contains(path, "testdata") {
			return err
		}
		f, err := parser.ParseFile(token.NewFileSet(), path, nil, parser.ImportsOnly)
		if err != nil {
			return err
		}
		read++
		for _, im := range f.Imports {
			for _, name := range []string{"internal/testtime", "internal/testport"} {
				if strings.HasSuffix(im.Path.Value, "/"+name+"\"") {
					t.Errorf("%s imports %s", path, name)
				}
			}
		}
		return nil
	})
	if err != nil || read < 20 {
		t.Fatalf("read %d files: %v", read, err)
	}
}
