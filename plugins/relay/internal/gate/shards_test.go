package gate

import (
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"unicode"
	"unicode/utf8"
)

// rl3 R2: the package's tests run as the shards of testdata/shards.txt,
// one go test process a line, all at once, beside internal/night's (the
// Makefile's test rule), as AR84 runs night's. Each shard is its own
// process with its own TestMain (state, HOME, pin), so no test changes.

// TestRL3_2_ShardsPartition (rl3 R3): testdata/shards.txt ends in a newline,
// holds three lines, each opening ^Test with no / and no blank and each
// compiling; every top-level test of the package, and a planted name of
// each shape a new test may take, matches exactly one line.
func TestRL3_2_ShardsPartition(t *testing.T) {
	b, err := os.ReadFile(filepath.Join("testdata", "shards.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if len(b) == 0 || b[len(b)-1] != '\n' {
		t.Fatal("testdata/shards.txt: want each line ending in a newline")
	}
	var res []*regexp.Regexp
	for i, l := range strings.Split(strings.TrimSuffix(string(b), "\n"), "\n") {
		if !strings.HasPrefix(l, "^Test") || strings.Contains(l, "/") || strings.IndexFunc(l, unicode.IsSpace) >= 0 {
			t.Fatalf("testdata/shards.txt:%d: %q: want ^Test first, no / and no blank", i+1, l)
		}
		re, err := regexp.Compile(l)
		if err != nil {
			t.Fatalf("testdata/shards.txt:%d: %v", i+1, err)
		}
		res = append(res, re)
	}
	if len(res) != 3 {
		t.Fatalf("testdata/shards.txt: %d lines, want 3", len(res))
	}
	names := shardTestNames(t)
	if len(names) < 79 {
		t.Fatalf("%d tests in *_test.go, want 79 at least", len(names))
	}
	planted := []string{"TestAR99_1_X", "TestAR100_1_X", "TestAR7Fix_X", "TestAR32C_1_X", "TestZed", "TestAgentikR2_1_X",
		"TestAR1_X", "TestAR3_X", "TestAR6_X", "TestAR8_X"}
	for _, n := range append(append([]string{}, names...), planted...) {
		var in []int
		for i, re := range res {
			if re.MatchString(n) {
				in = append(in, i+1)
			}
		}
		if len(in) != 1 {
			t.Errorf("%s: in shards %v of testdata/shards.txt, want exactly one", n, in)
		}
	}
}

// shardTestNames lists every top-level func TestX(t *testing.T) in the
// package's *_test.go, as go test reads a test's name: Test, then no
// lower-case letter.
func shardTestNames(t *testing.T) []string {
	t.Helper()
	files, err := filepath.Glob("*_test.go")
	if err != nil || len(files) == 0 {
		t.Fatalf("*_test.go: %d files, %v", len(files), err)
	}
	var names []string
	fset := token.NewFileSet()
	for _, f := range files {
		af, err := parser.ParseFile(fset, f, nil, parser.SkipObjectResolution)
		if err != nil {
			t.Fatal(err)
		}
		for _, d := range af.Decls {
			fd, ok := d.(*ast.FuncDecl)
			if !ok || fd.Recv != nil || fd.Type.TypeParams != nil || !strings.HasPrefix(fd.Name.Name, "Test") {
				continue
			}
			if r, _ := utf8.DecodeRuneInString(fd.Name.Name[len("Test"):]); len(fd.Name.Name) > len("Test") && unicode.IsLower(r) {
				continue
			}
			ps := fd.Type.Params.List
			if len(ps) != 1 || len(ps[0].Names) > 1 {
				continue
			}
			if st, ok := ps[0].Type.(*ast.StarExpr); ok {
				if se, ok := st.X.(*ast.SelectorExpr); ok {
					if pkg, ok := se.X.(*ast.Ident); ok && pkg.Name == "testing" && se.Sel.Name == "T" {
						names = append(names, fd.Name.Name)
					}
				}
			}
		}
	}
	return names
}
