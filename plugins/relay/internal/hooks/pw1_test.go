package hooks

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

// pw1Types are the spellings of the type helper-write judges, pw1Others the
// ones it does not. The plugin once had the state root's old name.
var (
	pw1Types  = []string{"relay:adversary", stateNames[1] + ":adversary", "adversary"}
	pw1Others = []string{"builder", "relay:builder", "adversary-x", "x-adversary", "adversary:x", "Adversary", "adversary ", ""}
)

// pw1Env is a hook env of these values and no others.
func pw1Env(kv map[string]string) func(string) string {
	return func(k string) string { return kv[k] }
}

// pw1In is env in a row, as ChildEnv sets it.
func pw1In(env func(string) string) func(string) string {
	return func(k string) string {
		if k == "RELAY_ROW" {
			return "pw1-probe-write"
		}
		return env(k)
	}
}

// pw1Says is the PreToolUse answer for a call of tool with this input, as
// helperSays reads it: the guard's name when it denies, "" when the hook
// prints nothing. An answer that is neither fails, so an allow does. The
// reason of a helper-write must be one sentence.
func pw1Says(t *testing.T, env func(string) string, tool string, input map[string]any, agentID, agentType string) string {
	t.Helper()
	p := map[string]any{"tool_name": tool, "tool_input": input}
	if agentID != "" {
		p["agent_id"] = agentID
	}
	if agentType != "" {
		p["agent_type"] = agentType
	}
	in, err := json.Marshal(p)
	if err != nil {
		t.Fatal(err)
	}
	out := preToolUse(in, env, nil)
	if out == nil {
		return ""
	}
	b, _ := json.Marshal(out)
	var a struct {
		HookSpecificOutput denyOutput `json:"hookSpecificOutput"`
	}
	if err := json.Unmarshal(b, &a); err != nil || a.HookSpecificOutput.PermissionDecision != "deny" {
		t.Fatalf("preToolUse(%s) = %s, %v; want a deny or nothing", in, b, err)
	}
	name, why, ok := strings.Cut(strings.TrimPrefix(a.HookSpecificOutput.PermissionDecisionReason, "relay: "), ": ")
	if !ok {
		t.Fatalf("preToolUse(%s) = %s, want a guard's name and its reason", in, b)
	}
	if name == "helper-write" && (strings.Contains(why, ". ") || !strings.Contains(why, "temp folder") || !strings.Contains(why, "/tmp")) {
		t.Errorf("helper-write's reason %q is not one sentence with the rule and where to write", why)
	}
	return name
}

// pw1Write is pw1Says for a Write to path by a relay:adversary helper.
func pw1Write(t *testing.T, env func(string) string, path string) string {
	t.Helper()
	return pw1Says(t, env, "Write", map[string]any{"file_path": path, "content": "x"}, "a1b2c3d4", "relay:adversary")
}

// pw1Root is one temp root as a test has it: env makes it a root, dir is a
// folder of the test's own under it, and out is a folder outside every root
// of env.
type pw1Root struct {
	name     string
	env      map[string]string
	dir, out string
}

// pw1Dirs makes the test's own folder under /tmp, removed at its end, and
// gives it as its real path beside the two roots. Under /tmp itself the home
// is a folder of the system's, which nothing here writes to. Under TMPDIR
// the home is in the test's folder: /tmp holds it and so is no root, and
// only TMPDIR can let a path pass.
func pw1Dirs(t *testing.T) (base string, roots []pw1Root) {
	t.Helper()
	made, err := os.MkdirTemp("/tmp", "pw1-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(made) })
	if base, err = filepath.EvalSymlinks(made); err != nil {
		t.Fatal(err)
	}
	const system = "/usr/share"
	for _, d := range []string{"home", "t/own", "own"} {
		pw1Must(t, os.MkdirAll(filepath.Join(base, d), 0o755))
	}
	return base, []pw1Root{
		{"/tmp", map[string]string{"HOME": system}, filepath.Join(base, "own"), system},
		{"TMPDIR", map[string]string{"HOME": base + "/home", "TMPDIR": base + "/t/"}, filepath.Join(base, "t/own"), base + "/home"},
	}
}

func pw1Must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

func pw1File(t *testing.T, path string) {
	t.Helper()
	pw1Must(t, os.WriteFile(path, []byte("x"), 0o644))
}

// TestPW1_1_AdversaryHeldFromTheHome (acceptance 1): a Write by the type, in
// each spelling, to a file in a made-up home is helper-write's, in a row and
// outside one, with an agent_id and without.
func TestPW1_1_AdversaryHeldFromTheHome(t *testing.T) {
	base, _ := pw1Dirs(t)
	env := pw1Env(map[string]string{"HOME": base + "/home", "TMPDIR": base + "/t"})
	for _, typ := range pw1Types {
		for _, id := range []string{"a1b2c3d4", ""} {
			for where, e := range map[string]func(string) string{"outside a row": env, "in a row": pw1In(env)} {
				in := map[string]any{"file_path": base + "/home/alice", "content": "x"}
				if got := pw1Says(t, e, "Write", in, id, typ); got != "helper-write" {
					t.Errorf("%s, agent_id %q, agent_type %q = %q, want helper-write", where, id, typ, got)
				}
			}
		}
	}
}

// TestPW1_2_TempPasses (acceptance 2; R3): under each root, the paths that
// pass, in a row and outside one, and in each spelling of /tmp.
func TestPW1_2_TempPasses(t *testing.T) {
	base, roots := pw1Dirs(t)
	for _, r := range roots {
		pw1File(t, r.dir+"/old")
		pw1Must(t, os.MkdirAll(r.dir+"/sub/deep", 0o755))
		pw1Must(t, os.Symlink(r.dir+"/sub/deep", r.dir+"/in"))
		pw1Must(t, os.Symlink("sub", r.dir+"/rel"))
		env := pw1Env(r.env)
		for _, c := range []struct{ name, path string }{
			{"a new file", "/new"},
			{"a new file two new folders deep", "/a/b/new"},
			{"an existing file of one link", "/old"},
			{"a name that opens with two dots", "/..new"},
			{"a .. that stays in", "/sub/../new"},
			{"a .. past a new folder", "/a/../new"},
			{"a folder that is a link within", "/in/new"},
			{"a folder that is a relative link within", "/rel/deep/new"},
			{"a .. past a link within", "/in/../new"},
		} {
			paths := []string{r.dir + c.path}
			if real, err := filepath.EvalSymlinks("/tmp"); err == nil && real != "/tmp" {
				paths = append(paths, "/tmp"+strings.TrimPrefix(r.dir+c.path, real))
			}
			for _, p := range paths {
				for where, e := range map[string]func(string) string{"outside a row": env, "in a row": pw1In(env)} {
					if got := pw1Write(t, e, p); got != "" {
						t.Errorf("%s, %s, %s: %q denied by %s", r.name, c.name, where, p, got)
					}
				}
			}
		}
	}
	// A link from outside the roots into one: its real path is what counts.
	tmpdir := roots[1]
	pw1Must(t, os.Symlink(tmpdir.dir, tmpdir.out+"/into"))
	if got := pw1Write(t, pw1Env(tmpdir.env), tmpdir.out+"/into/new"); got != "" {
		t.Errorf("a link into TMPDIR from %s denied by %s", base, got)
	}
}

// TestPW1_3_TheRestDenied (acceptance 3; R4): under each root, the paths
// that are denied.
func TestPW1_3_TheRestDenied(t *testing.T) {
	base, roots := pw1Dirs(t)
	for _, r := range roots {
		d := r.dir
		pw1File(t, d+"/old")
		pw1File(t, d+"/one")
		pw1Must(t, os.Link(d+"/one", d+"/two"))
		pw1Must(t, syscall.Mkfifo(d+"/fifo", 0o600))
		pw1Must(t, os.MkdirAll(d+"/sub/deep", 0o755))
		for link, to := range map[string]string{
			"link": d + "/old", "dangling": d + "/none", "out": r.out, "outnew": r.out + "/pw1-none",
			"loop": d + "/loop", "up": "../../../../..",
		} {
			pw1Must(t, os.Symlink(to, d+"/"+link))
		}
		pw1Must(t, os.Mkdir(d+"/shut", 0))
		t.Cleanup(func() { os.Chmod(d+"/shut", 0o700) })
		ups := strings.Repeat("/..", strings.Count(d, "/"))
		rows := []struct{ name, path string }{
			{"an empty path", ""},
			{"a relative path", "new"},
			{"a relative path by dots", "./new"},
			{"a relative path up and back", "../../../../../../../../../.." + d + "/new"},
			{"the home by ~", "~"},
			{"a path under ~", "~/new"},
			{"a path that opens with ~", "~" + d + "/new"},
			{"a file outside", r.out + "/pw1-none"},
			{"a .. that leads out", d + ups + r.out + "/pw1-none"},
			{"a .. past new folders that leads out", d + "/a/b/../.." + ups + r.out + "/pw1-none"},
			{"a .. past a new folder, then a link out", d + "/a/../out/pw1-none"},
			{"a folder that is a link out", d + "/out/pw1-none"},
			{"a new folder past a link out", d + "/out/pw1-none/a/new"},
			{"a folder that is a dangling link out", d + "/outnew/new"},
			{"a link up and out", d + "/up" + r.out + "/pw1-none"},
			{"a .. past a link out, which by its text stays in", d + "/out/../new"},
			{"a target that is a link", d + "/link"},
			{"a target that is a link, with a slash", d + "/link/"},
			{"a target that is a link, with a dot", d + "/link/."},
			{"a target that is a link, by a .. from below it", d + "/link/a/.."},
			{"a target that is a dangling link", d + "/dangling"},
			{"a target that is a link to itself", d + "/loop"},
			{"a folder that is a link to itself", d + "/loop/new"},
			{"a target of two links", d + "/two"},
			{"a target that is a folder", d + "/sub"},
			{"a target that is a folder, by a ..", d + "/sub/deep/.."},
			{"a target that is a fifo", d + "/fifo"},
			{"a folder that is a file", d + "/old/new"},
			{"a .. past a file", d + "/old/../new"},
			{"a name too long", d + "/" + strings.Repeat("n", 300)},
			{"a .. past a name too long", d + "/" + strings.Repeat("n", 300) + "/../new"},
			{"a name with a NUL", d + "/n\x00"},
			{"/tmpx", "/tmpx/f"},
			{"/tmp itself", "/tmp"},
			{"/tmp itself, with a slash", "/tmp/"},
			{"/tmp itself, by a ..", "/tmp/pw1-none/.."},
			{"/tmp's real path", filepath.Dir(base)},
			{"the root folder", "/"},
		}
		if os.Getuid() != 0 {
			rows = append(rows, struct{ name, path string }{"a folder it may not look in", d + "/shut/new"})
		}
		for _, c := range rows {
			if got := pw1Write(t, pw1Env(r.env), c.path); got != "helper-write" {
				t.Errorf("%s, %s: %q = %q, want helper-write", r.name, c.name, c.path, got)
			}
		}
		if got := pw1Says(t, pw1Env(r.env), "Write", map[string]any{"content": "x"}, "a1b2c3d4", "relay:adversary"); got != "helper-write" {
			t.Errorf("%s, a missing path = %q, want helper-write", r.name, got)
		}
		for tool, field := range map[string]string{
			"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path",
		} {
			if got := pw1Says(t, pw1Env(r.env), tool, map[string]any{field: []string{d + "/new"}}, "a1b2c3d4", "relay:adversary"); got != "helper-write" {
				t.Errorf("%s, %s, a path that is no string = %q, want helper-write", r.name, tool, got)
			}
		}
	}
	tmpdir := roots[1]
	pw1Must(t, os.Symlink(tmpdir.dir+"/sub", tmpdir.out+"/into"))
	for name, p := range map[string]string{
		"TMPDIR itself": base + "/t",
		"a sibling whose name opens with TMPDIR's":       base + "/tx/new",
		"a file under /tmp, which holds the home":        base + "/new",
		"a .. past a link in, which by its text is out":  tmpdir.out + "/into/../new",
		"TMPDIR itself, by a .. past a folder not there": base + "/t/none/..",
	} {
		if got := pw1Write(t, pw1Env(tmpdir.env), p); got != "helper-write" {
			t.Errorf("%s: %q = %q, want helper-write", name, p, got)
		}
	}
}

// TestPW1_4_RootsThatDoNotCount (acceptance 3; R3): a TMPDIR that is no temp
// root lets nothing under it pass, and neither does /tmp, by the same rule.
func TestPW1_4_RootsThatDoNotCount(t *testing.T) {
	base, _ := pw1Dirs(t)
	home := base + "/home"
	pw1Must(t, os.Mkdir(home+"/t", 0o755))
	pw1File(t, base+"/file")
	pw1Must(t, os.Symlink(home, base+"/tohome"))
	pw1Must(t, os.Symlink(base+"/t", base+"/tot"))
	t.Chdir(base)
	type row struct{ name, home, tmpdir, path, want string }
	rows := []row{
		{"a folder beside the home", home, base + "/t", base + "/t/new", ""},
		{"a link to it", home, base + "/tot", base + "/t/new", ""},
		{"a folder in the home", home, home + "/t", home + "/t/new", ""},
		{"/", home, "/", base + "/t/new", "helper-write"},
		{"/ by a ..", home, "/usr/..", base + "/t/new", "helper-write"},
		{"the home", home, home, home + "/new", "helper-write"},
		{"a link to the home", home, base + "/tohome", home + "/new", "helper-write"},
		{"the home, itself a link", base + "/tohome", home, home + "/new", "helper-write"},
		{"a parent of the home", home, base, base + "/new", "helper-write"},
		{"a parent of a home that is a link", base + "/tohome", base, base + "/new", "helper-write"},
		{"relative", home, "t", base + "/t/new", "helper-write"},
		{"missing", home, base + "/none", base + "/none/new", "helper-write"},
		{"a file", home, base + "/file", base + "/file/new", "helper-write"},
		{"empty", home, "", base + "/t/new", "helper-write"},
		{"set, the home unset", "", base + "/t", base + "/t/new", "helper-write"},
		{"set, the home missing", base + "/nohome", base + "/t", base + "/t/new", "helper-write"},
		{"set, the home relative", "home", base + "/t", base + "/t/new", "helper-write"},
		{"unset, the home unset", "", "", "/tmp/pw1-none", "helper-write"},
		{"unset, the home in /tmp", home, "", "/tmp/pw1-none", "helper-write"},
		{"unset, the home /tmp itself", "/tmp", "", "/tmp/pw1-none", "helper-write"},
	}
	if _, err := os.Stat(base + "/HOME"); err == nil { // a file system that folds case
		rows = append(rows, row{"the home in another case", home, base + "/HOME", base + "/HOME/bob", "helper-write"})
	}
	// macOS's data volume holds the home under its own name, which no link
	// leads to. The path is in the made-up home, and nothing is written there.
	const data = "/System/Volumes/Data"
	at, err := os.Stat(home)
	pw1Must(t, err)
	if there, err := os.Stat(data + home); err != nil || !os.SameFile(at, there) {
		t.Logf("the rows of %s are skipped: it has no such name of the home (%v)", data, err)
	} else {
		for _, dir := range []string{data, filepath.Dir(data)} {
			rows = append(rows, row{dir, home, dir, data + home + "/new", "helper-write"})
		}
	}
	for _, r := range rows {
		env := pw1Env(map[string]string{"HOME": r.home, "TMPDIR": r.tmpdir})
		if got := pw1Write(t, env, r.path); got != r.want {
			t.Errorf("TMPDIR %s: %q = %q, want %q", r.name, r.path, got, r.want)
		}
	}
}

// TestPW1_5_OthersAndEachTool (acceptance 4; R2): every other type, and a
// call with none, has the answer it had, and nothing of the new guard is
// read for it; each tool is judged by its own path field; the type's other
// tools are not judged.
func TestPW1_5_OthersAndEachTool(t *testing.T) {
	base, _ := pw1Dirs(t)
	kv := map[string]string{"HOME": base + "/home", "TMPDIR": base + "/t"}
	env := pw1Env(kv)
	noRead := func(k string) string {
		if k == "TMPDIR" {
			panic("the new guard was reached")
		}
		return kv[k]
	}
	good, bad, git := base+"/t/new", base+"/home/bob", base+"/t/.git/config"
	for _, typ := range pw1Others {
		for _, id := range []string{"a1b2c3d4", ""} {
			for _, tool := range []string{"Write", "Edit", "MultiEdit", "NotebookEdit"} {
				for _, p := range []string{good, bad, git, "", "new", "~/new", "/tmpx/f"} {
					in := map[string]any{"file_path": p, "notebook_path": p}
					if got := pw1Says(t, noRead, tool, in, id, typ); got != "" {
						t.Errorf("%s by %q outside a row, %q denied by %s", tool, typ, p, got)
					}
					want := ""
					if p == git {
						want = "git-dir"
					}
					if got := pw1Says(t, pw1In(noRead), tool, in, id, typ); got != want {
						t.Errorf("%s by %q in a row, %q = %q, want %q", tool, typ, p, got, want)
					}
				}
			}
			if got := pw1Says(t, noRead, "Write", map[string]any{"file_path": 7}, id, typ); got != "" {
				t.Errorf("a path that is no string, by %q, denied by %s", typ, got)
			}
		}
	}
	for tool, field := range map[string]string{
		"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path",
	} {
		other := map[string]string{"file_path": "notebook_path", "notebook_path": "file_path"}[field]
		for _, typ := range pw1Types {
			for p, want := range map[string]string{good: "", bad: "helper-write"} {
				q := map[string]string{good: bad, bad: good}[p]
				if got := pw1Says(t, env, tool, map[string]any{field: p, other: q}, "a1b2c3d4", typ); got != want {
					t.Errorf("%s by %s, %s %q and %s %q = %q, want %q", tool, typ, field, p, other, q, got, want)
				}
			}
			if got := pw1Says(t, env, tool, map[string]any{other: good}, "", typ); got != "helper-write" {
				t.Errorf("%s by %s with no %s = %q, want helper-write", tool, typ, field, got)
			}
		}
	}
	for _, tool := range []string{"Read", "Bash", "Agent"} {
		for where, e := range map[string]func(string) string{"outside a row": noRead, "in a row": pw1In(noRead)} {
			if got := pw1Says(t, e, tool, map[string]any{"file_path": bad, "command": "ls"}, "a1b2c3d4", "relay:adversary"); got != "" {
				t.Errorf("%s by the type %s denied by %s", tool, where, got)
			}
		}
	}
}

// TestPW1_6_OrderAndPanic (acceptance 5; R4, R5): in a row the door answers
// first, so what it denies keeps its name for the type; a panic on the way,
// in the guard's read or in the door's, denies for the type.
func TestPW1_6_OrderAndPanic(t *testing.T) {
	base, _ := pw1Dirs(t)
	kv := map[string]string{"HOME": base + "/home", "TMPDIR": base + "/t", "XDG_STATE_HOME": base + "/t/state"}
	row := pw1In(pw1Env(kv))
	for p, want := range map[string]string{
		base + "/t/.git/config":                   "git-dir",
		base + "/home/.git/config":                "git-dir",
		base + "/t/.claude/settings.json":         "claude-config",
		base + "/home/.claude/settings.json":      "claude-config",
		base + "/t/state/" + stateNames[1] + "/x": "state-root",
		"~/.git/config":                           "git-dir",
	} {
		if got := pw1Write(t, row, p); got != want {
			t.Errorf("in a row, %q = %q, want %q", p, got, want)
		}
	}
	panics := func(key string) func(string) string {
		return func(k string) string {
			if k == key {
				panic("forced")
			}
			return kv[k]
		}
	}
	good := base + "/t/new"
	for where, e := range map[string]func(string) string{
		"in the guard's read, outside a row": panics("TMPDIR"),
		"in the guard's read, in a row":      pw1In(panics("TMPDIR")),
		"in the door's read":                 pw1In(panics("XDG_STATE_HOME")),
	} {
		for _, typ := range pw1Types {
			if got := pw1Says(t, e, "Write", map[string]any{"file_path": good}, "a1b2c3d4", typ); got != "helper-write" {
				t.Errorf("a panic %s, by %s = %q, want helper-write", where, typ, got)
			}
		}
	}
	for _, typ := range pw1Others {
		for where, e := range map[string]func(string) string{"outside a row": panics("TMPDIR"), "in a row": pw1In(panics("TMPDIR"))} {
			if got := pw1Says(t, e, "Write", map[string]any{"file_path": good}, "a1b2c3d4", typ); got != "" {
				t.Errorf("%s, by %q denied by %s", where, typ, got)
			}
		}
	}
}
