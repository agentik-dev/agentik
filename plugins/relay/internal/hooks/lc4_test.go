package hooks

import (
	"fmt"
	"reflect"
	"slices"
	"strings"
	"testing"

	"mvdan.cc/sh/v3/syntax"
)

// LC4: a comment ends at its newline, whatever its last character. Every
// line here is text the reader is given; none is ever run by a shell.

// TestLC4_1_GuardsAnswer: a guarded command on the line after such a comment
// gets the answer the plain command gets, in a row and outside one.
func TestLC4_1_GuardsAnswer(t *testing.T) {
	for _, c := range []struct{ cmd, guard string }{
		{"git push origin main", "push"},
		{"git commit --amend", "amend"},
		{"relay run", "nested-run"},
	} {
		for _, inRow := range []bool{true, false} {
			want := hookSays(t, c.cmd, inRow)
			if inRow && want != c.guard {
				t.Errorf("%q alone, in a row: %q, want %q", c.cmd, want, c.guard)
			}
			for _, before := range []string{
				"echo red # blue \\\n",
				"echo red # blue \\\r\n",
				"echo red # blue \\\n# green \\\n",
				"echo red && # blue \\\n",
				"echo red; # blue \\\n",
				"# blue \\\n",
			} {
				lc4Opens(t, before+c.cmd)
				if got := hookSays(t, before+c.cmd, inRow); got != want {
					t.Errorf("%q, in a row %v: %q, the plain command gets %q", before+c.cmd, inRow, got, want)
				}
			}
		}
	}
}

// lc4Counted is fn run with each parse counted, by dialect.
func lc4Counted(fn func()) map[syntax.LangVariant]int {
	n := map[syntax.LangVariant]int{}
	parse := parseTree
	defer func() { parseTree = parse }()
	parseTree = func(cmd string, lang syntax.LangVariant) (*syntax.File, error) {
		n[lang]++
		return parse(cmd, lang)
	}
	fn()
	return n
}

// lc4Reader is the line's second reading, before any of its budget is taken.
func lc4Reader() *lineReader {
	return &lineReader{first: map[source]parsed{}, second: true, left: maxMore}
}

// lc4Opens holds that what the guards are given for line opens with its
// first reading, the one a line had before LC4: so no guard loses an answer.
func lc4Opens(t *testing.T, line string) {
	t.Helper()
	first, got := (&lineReader{first: map[source]parsed{}}).segments(line, 0), treeSegments(line, 0)
	if len(got) < len(first) || !slices.EqualFunc(got[:len(first)], first, slices.Equal[[]string]) {
		t.Errorf("%.300q reads %.600q, which does not open with its first reading, %.600q", line, got, first)
	}
}

// lc4Lacks is a segment of plain's that line's are without; "" when there is
// none. A word that holds a comment may keep its backslash.
func lc4Lacks(line, plain string) string {
	text := func(seg []string) string { return strings.ReplaceAll(fmt.Sprintf("%q", seg), `\\\n`, `\n`) }
	has := map[string]bool{}
	for _, seg := range treeSegments(line, 0) {
		has[text(seg)] = true
	}
	for _, seg := range treeSegments(plain, 0) {
		if !has[text(seg)] {
			return text(seg)
		}
	}
	return ""
}

// lc4Same is why the second reading of line is not plain's, in either
// dialect, or what the guards are given lacks one of plain's segments; ""
// when neither is so.
func lc4Same(line, plain string) string {
	read := func(cmd string, lang syntax.LangVariant) string {
		segs, mark, texts, tail, ok := lc4Reader().readTree(cmd, 0, lang)
		return fmt.Sprintf("%q mark %q texts %q tail %q ok %v", segs, mark, texts, tail, ok)
	}
	for _, lang := range dialects {
		if got, want := read(line, lang), read(plain, lang); got != want {
			return fmt.Sprintf("%v: %s, want %s", lang, got, want)
		}
	}
	if seg := lc4Lacks(line, plain); seg != "" {
		return "the guards are not given " + seg
	}
	return ""
}

// TestLC4_2_AsWithoutTheBackslash: each form reads, in both dialects, as the
// same line with the backslashes that end its comments taken out. An `@` is
// such a backslash; every other backslash stays.
func TestLC4_2_AsWithoutTheBackslash(t *testing.T) {
	forms := []string{
		// one, several, and one on a line of its own
		"echo red # blue @\nmimzo one",
		"echo red #@\nmimzo one",
		"echo red # blue @\r\nmimzo one",
		"echo red # blue @\n  mimzo one",
		"echo red # blue @\n\nmimzo one",
		"echo red # blue @\n",
		"# blue @\nmimzo one",
		"echo red\n# blue @\nmimzo one",
		"echo red # blue @\n# green @\n  # pink @\nmimzo one",
		"echo red # blue @\nmimzo one # green @\r\nquorble two # pink @\nzanby three",
		// after an operator
		"echo red && # blue @\nmimzo one",
		"echo red || # blue @\nmimzo one",
		"echo red | # blue @\nmimzo one",
		"echo red; # blue @\nmimzo one",
		"echo red & # blue @\nmimzo one",
		// in a block, a function body and the other compound commands; where
		// the joined line is one the parser rejects, see TestLC4_6
		"{ echo red # blue @\nmimzo one; }",
		"{ # blue @\nmimzo one\n}",
		"(echo red # blue @\n)\nmimzo one",
		"f() # blue @\n{ mimzo one; }",
		"case x in\na) echo red ;; # blue @\n# green @\n  # pink @\nb) mimzo one;;\nesac",
		// beside what is no comment
		"echo \"# red \\\n\" # blue @\nmimzo one",
		"echo a#b \\\n  red # blue @\nmimzo one",
		"echo red # 'blue @\nmimzo one # don't @\nquorble two",
		"echo red # blue \\\\\nmimzo one # green @\nquorble two",
		// in a substitution, unread with the backslash and without it
		"echo $(echo red # blue @\nmimzo one)",
		// accepted, and rejected once the comment is put right
		"echo red # it's @\nthen\nmimzo 'one'",
		"echo \"$(echo red # blue @\n)\" # green @\nmimzo one",
		"echo `echo red # blue @\nmimzo one`",
		"echo ${x:-$(echo red # 'blue @\nmimzo one)} # don't @\nquorble two",
	}
	for _, form := range forms {
		line, plain := strings.ReplaceAll(form, "@", "\\"), strings.ReplaceAll(form, "@", "")
		lc4Opens(t, line)
		if why := lc4Same(line, plain); why != "" {
			t.Errorf("%q: %s", line, why)
		}
	}
	// a string read again, at every depth: each string's own words keep the
	// backslash, and what is read from it does not
	reread := func(line, plain string) {
		lc4Opens(t, line)
		if seg := lc4Lacks(line, plain); seg != "" {
			t.Errorf("%q: the guards are not given %s", line, seg)
		}
		if got := fmt.Sprintf("%q", treeSegments(line, 0)); !strings.Contains(got, `["mimzo" "one"]`) {
			t.Errorf("%q: %s", line, got)
		}
	}
	quote := func(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }
	nested := "echo red # blue @\nmimzo one # green @\n"
	for depth := 1; depth <= maxDepth; depth++ {
		nested = "echo red # blue @\nsh -c " + quote(nested)
		line, plain := strings.ReplaceAll(nested, "@", "\\"), strings.ReplaceAll(nested, "@", "")
		reread(line, plain)
	}
	for _, form := range []string{
		"eval 'echo red # blue @\nmimzo one'",
		"env -S 'echo red # blue @\nmimzo one'",
		"find . -exec sh -c 'echo red # blue @\nmimzo one' ';'",
	} {
		line, plain := strings.ReplaceAll(form, "@", "\\"), strings.ReplaceAll(form, "@", "")
		reread(line, plain)
	}
	// in backquotes two backslashes are one
	for _, lang := range dialects {
		got, _, _, _, _ := lc4Reader().readTree("echo `echo red # blue \\\\\nmimzo one`", 0, lang)
		if want := [][]string{{"echo", "red"}, {"mimzo", "one"}, {"echo", "$()"}}; !reflect.DeepEqual(got, want) {
			t.Errorf("in backquotes, %v: %q, want %q", lang, got, want)
		}
	}
	// the comparison can fail
	if lc4Same("mimzo one", "mimzo two") == "" {
		t.Error("two different lines read the same")
	}
	// and the form that began this names both commands, read whole, after
	// each dialect's first reading
	if got, want := Segments("echo red # blue \\\nmimzo one"), [][]string{{"echo", "red", "mimzo", "one"}, {"echo", "redmimzo", "one"}, {"echo", "red"}, {"mimzo", "one"}}; !reflect.DeepEqual(got, want) {
		t.Errorf("got %q, want %q", got, want)
	}
}

// TestLC4_3_Unread: a line past the budget, one the parser rejects, and one where a comment may have
// ended so and the tree cannot show it, carry unreadMark, and in a row the
// guards deny them, harmless or not.
func TestLC4_3_Unread(t *testing.T) {
	comments := func(n int) string { return strings.Repeat("echo red # blue \\\n", n) }
	inside := comments(15) + "mimzo one"
	lc4Opens(t, inside)
	if why := lc4Same(inside, strings.ReplaceAll(inside, "\\", "")); why != "" {
		t.Errorf("fifteen comments: %s", why)
	}
	for _, c := range []struct{ name, before, after string }{
		{"past the budget", comments(1000), ""},
		{"rejected", "echo red # blue \\\n", " )"},
		{"rejected, in a block", "{ echo red # blue \\\n", " ) }"},
		{"a comment the parser drops", "time # blue \\\n\n", ""},
		{"a comment the parser drops, in a substitution", "echo ${x:-$(time # blue \\\n\n)}\n", ""},
		{"a comment the parser drops, in backquotes", "echo `time # blue \\\\\n\n`\n", ""},
		{"a comment the parser drops, in a block", "{ echo red # blue \\\ntime # green \\\n\n", "\n}"},
	} {
		line := c.before + "mimzo one" + c.after
		lc4Opens(t, line)
		if segs := Segments(line); !slices.ContainsFunc(segs, func(s []string) bool { return slices.Equal(s, []string{unreadMark}) }) {
			t.Errorf("%s: %q has no unreadMark: %q", c.name, line, segs)
		}
		if got := hookSays(t, line, true); got != "unreadable" {
			t.Errorf("%s: %q in a row: %q, want unreadable", c.name, line, got)
		}
		for _, cmd := range []string{"git push origin main", "git commit --amend", "relay run"} {
			lc4Opens(t, c.before+cmd+c.after)
			if got := hookSays(t, c.before+cmd+c.after, true); got == "" {
				t.Errorf("%s: %q in a row is allowed", c.name, c.before+cmd+c.after)
			}
		}
		// outside a row nothing reads the mark: the loose reading answers
		if line := c.before + "git commit --amend" + c.after; hookSays(t, line, false) != "amend" {
			t.Errorf("%s: %q outside a row is not denied", c.name, line)
		}
	}
}

// TestLC4_4_NotAComment: what is no such comment reads as it did before LC4
// (each want is that reader's answer), with one parse a dialect. The last lines are
// ones the parser rejects, and what is in their quotes has the shape of such
// a comment: after today's segments they have those of the loose reading
// that ends it.
func TestLC4_4_NotAComment(t *testing.T) {
	for _, c := range []struct {
		line string
		want [][]string
	}{
		{"echo \"# blue \\\nmimzo one\"", [][]string{{"echo", "# blue mimzo one"}}},
		{"echo '# blue \\\nmimzo one'", [][]string{{"echo", "# blue \\\nmimzo one"}}},
		{"echo $'# blue \\\nmimzo one'", [][]string{{"echo", "# blue \\\nmimzo one"}}},
		{"echo a#b \\\n  mimzo one", [][]string{{"echo", "a#b", "mimzo", "one"}}},
		{"echo a\\\n#b \\\n  mimzo one", [][]string{{"echo", "a#b", "mimzo", "one"}}},
		{"echo \\# blue \\\n  mimzo one", [][]string{{"echo", "#", "blue", "mimzo", "one"}}},
		{"echo \"$x\"#b \\\n  mimzo one", [][]string{{"echo", "$x#b", "mimzo", "one"}}},
		{"echo \"#\" \\\n  mimzo one", [][]string{{"echo", "#", "mimzo", "one"}}},
		{"cat <<E\n# blue \\\nmore\nE\nmimzo one", [][]string{{"cat", "<<"}, {"mimzo", "one"}}},
		{"cat <<'E'\n# blue \\\nE\nmimzo one", [][]string{{"cat", "<<"}, {"mimzo", "one"}}},
		{"cat <<-E\n\t# blue \\\n\tmore\n\tE\nmimzo one", [][]string{{"cat", "<<"}, {"mimzo", "one"}}},
		{"cat <<E\nred $x # blue \\\nmore\nE\nmimzo one", [][]string{{"cat", "<<"}, {"mimzo", "one"}}},
		{"echo ${#x} \\\n  mimzo one", [][]string{{"echo", "${#x}", "mimzo", "one"}}},
		{"echo ${x#y} \\\n  mimzo one", [][]string{{"echo", "${x#y}", "mimzo", "one"}}},
		{"echo \"${x##*/}\" ${x/#a/b} \\\n  mimzo one", [][]string{{"echo", "${x##*/}", "${x/#a/b}", "mimzo", "one"}}},
		{"echo $# \\\n  mimzo one", [][]string{{"echo", "$#", "mimzo", "one"}}},
		{"echo $((16#ff)) \\\n  mimzo one", [][]string{{"echo", "$((16#ff))", "mimzo", "one"}}},
		{"(( x = 16#ff )) \\\n  && mimzo one", [][]string{{"((", "x=16#ff", "))"}, {"mimzo", "one"}}},
		{"let x=16#ff \\\n  y=2", [][]string{{"let", "x=16#ff", "y=2"}}},
		{"[[ a == x#b ]] \\\n  && mimzo one", [][]string{{"[[", "a", "x#b", "]]"}, {"mimzo", "one"}}},
		{"[[ a =~ #b ]] \\\n  && mimzo one", [][]string{{"[[", "a", "#b", "]]"}, {"mimzo", "one"}}},
		{"x=(a#b \"# c\" \\\n  d) mimzo one", [][]string{{"x="}, {"a#b", "# c", "d"}, {"mimzo", "one"}, {"x="}, {"a#b", "#", "c", "d"}, {"mimzo", "one"}, {unreadMark}}},
		{"echo red \\\n  mimzo one", [][]string{{"echo", "red", "mimzo", "one"}}},
		{"echo red && \\\n  mimzo one", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo red \\\r\n  mimzo one", [][]string{{"echo", "red", "mimzo", "one"}}},
		{"echo red \\\n# blue\nmimzo one", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo red # blue\nmimzo one", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo red # blue \\\\\nmimzo one", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo red # blue \\ \nmimzo one", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo red # blue \\", [][]string{{"echo", "red"}}},
		{"{ echo red # blue\nmimzo one\n}", [][]string{{"echo", "red"}, {"mimzo", "one"}}},
		{"echo $(echo red # blue\nmimzo one)", [][]string{{"echo", "red"}, {"mimzo", "one"}, {"echo", "$()"}, {unreadMark}, {"echo"}, {"echo", "red", "#", "blue"}, {"mimzo", "one"}}},
		{"echo red \\\n  mimzo one )", [][]string{{"echo", "red", "mimzo", "one"}, {unreadMark}}},
		{"echo a#b \\\n  mimzo one )", [][]string{{"echo", "a#b", "mimzo", "one"}, {unreadMark}}},
		{"echo red # blue\nmimzo one )", [][]string{{"echo", "red"}, {"#", "blue"}, {"mimzo", "one"}, {unreadMark}, {"echo", "red", "#", "blue"}, {"mimzo", "one"}}},
		// one more loose reading
		{"echo \" # red \\\n\" )", [][]string{{"echo", " # red \\\n"}, {"echo", "", "#", "red", ""}, {unreadMark}, {"echo", " # red  \n"}, {"echo", "", "#", "red"}, {""}}},
		{"echo red \" # blue \\\n && mimzo one\" )", [][]string{{"echo", "red", " # blue \\\n && mimzo one"}, {"echo", "red", "", "#", "blue"}, {"mimzo", "one"}, {unreadMark}, {"echo", "red", " # blue  \n && mimzo one"}, {"echo", "red", "", "#", "blue"}, {"mimzo", "one"}}},
	} {
		lc4Opens(t, c.line)
		var got [][]string
		n := lc4Counted(func() { got = treeSegments(c.line, 0) })
		if !reflect.DeepEqual(got, c.want) {
			t.Errorf("%q: %q, want %q", c.line, got, c.want)
		}
		for _, lang := range dialects {
			if n[lang] != 1 {
				t.Errorf("%q: %d parses under %v, want 1", c.line, n[lang], lang)
			}
		}
	}
}

// TestLC4_5_APanicInALaterParse: a panic in any parse after the first is
// under readTree's recover as the first's is, and gives boundMark.
func TestLC4_5_APanicInALaterParse(t *testing.T) {
	parse := parseTree
	defer func() { parseTree = parse }()
	for _, c := range []struct {
		line string
		at   int
	}{
		{"echo red # blue \\\nmimzo one", 2},
		{"echo red # blue \\\necho red # green \\\nmimzo one", 3},
	} {
		parseTree = parse
		lc4Opens(t, c.line)
		for _, lang := range dialects {
			n := 0
			parseTree = func(cmd string, l syntax.LangVariant) (*syntax.File, error) {
				if n++; n == c.at {
					panic("boom")
				}
				return parse(cmd, l)
			}
			if _, mark, _, _, ok := lc4Reader().readTree(c.line, 0, lang); mark != boundMark || ok {
				t.Errorf("%q under %v: mark %q, ok %v, want boundMark and false", c.line, lang, mark, ok)
			}
			if n != c.at {
				t.Errorf("%q under %v: %d parses, want %d", c.line, lang, n, c.at)
			}
		}
		n := 0
		parseTree = func(cmd string, l syntax.LangVariant) (*syntax.File, error) {
			if n++; n == c.at {
				panic("boom")
			}
			return parse(cmd, l)
		}
		if segs := treeSegments(c.line, 0); !slices.ContainsFunc(segs, func(s []string) bool { return slices.Equal(s, []string{boundMark}) }) {
			t.Errorf("%q: %q has no boundMark", c.line, segs)
		}
	}
}

// lc4Has is whether segs holds the one-word segment mark.
func lc4Has(segs [][]string, mark string) bool {
	return slices.ContainsFunc(segs, func(s []string) bool { return len(s) == 1 && s[0] == mark })
}

// TestLC4_6_Rejected: no tree is asked on a line the parser rejects. It is
// read loosely with each comment that may be joined ended at its newline, so
// outside a row it gets the plain line's answer, and in one it is denied. An
// `@` is a backslash the plain line is without.
func TestLC4_6_Rejected(t *testing.T) {
	var starts []string // each thing a comment could start after
	for _, c := range "\n \t\r;&|()<>`\x00" {
		starts = append(starts, "{ echo red"+string(c)+"#blue @\nCMD ) }")
	}
	for _, form := range append(starts,
		// what is quoted has the same shape, before the comment or after it
		"{ echo \"a # b\" \\\n && echo c # blue @\nCMD # x @\n}",
		"f() { echo \"a # b\" \\\n  | cat # blue @\nCMD # x @\n}; f",
		"if true # blue @\nthen CMD\nfi\ngrep -E \"(^| )# x\" f \\\n  | wc -l",
		// the block is whole, and what follows it is rejected
		"{ echo a # x @\nCMD # y @\n}\n)",
		"f() { echo a # x @\nCMD # y @\n}; f\n)",
		"if true # x @\nthen CMD\nfi\n)",
		"{ echo a # x @\nCMD # y @\n}\necho 'un",
		// the parser drops the comment
		"if time # x @\nthen CMD\nfi",
		"while time # x @\ndo CMD\ndone",
		"{ time # x @\n} # y @\nCMD",
		"while true; do time # x @\ndone # y @\nCMD",
		// rejected without its backslash too
		"let x=1 # y @\nCMD",
		"{ echo red # blue @\nCMD ) }",
		"{ echo red # blue @\r\nCMD ) }",
		// each form of a compound command whose joined line is rejected
		"{\necho red # blue @\nCMD # green @\n}\nquorble two",
		"f() { echo red # blue @\nCMD # green @\n}",
		"function f { # blue @\nCMD # green @\n}",
		"if true # blue @\nthen CMD # green @\nelse # pink @\nquorble two # grey @\nfi # red @\nzanby three",
		"while true # blue @\ndo # green @\nCMD # pink @\ndone",
		"for x in a b # blue @\ndo CMD # green @\ndone",
		"case x # blue @\nin # green @\na) # pink @\nCMD # grey @\n;; # red @\n# one @\n# two @\nb) quorble two;;\nesac",
		"x=( # blue @\na # green @\n# pink @\nb # grey @\n) # red @\nCMD",
		"[[ a == b && # blue @\nc ]] # green @\nCMD",
		"[[ a # blue @\n== b ]]; CMD",
		"{ echo red # blue @\n} > out # green @\nCMD",
		"{ echo \" # red \\\n\" 'x # y \\\n' # blue @\nCMD # green @\n}",
		"echo red # blue @\n{ echo \" # red \\\n\" && echo \"a #\" \\\n  b # green @\n}\nCMD",
		"echo \"a #\" \\\n  && echo b # blue @\nzanby three\n{ echo red # green @\n}\nCMD",
		"cat <<E # blue @\n# text \\\nmore\nE\nCMD",
		"cat <<'E' && # blue @\n# text \\\nE\nCMD",
		"echo red # blue @\nCMD\n{ quorble 'two",
		"echo red # blue @\nCMD\nquorble two )",
		"echo red # blue @\nCMD\nzanby three\n{ quorble 'two",
		"echo red # blue @\nCMD\nzanby three\nquorble two )",
		"echo red # 'blue @\nCMD\nzanby three\nquorble `two # don't \\\n)",
		// in backquotes two backslashes are one, and the first must not be
		// left to join the lines: put right, the second line is rejected
		"echo `echo red # blue @@\nthen CMD`",
		"echo `{ echo red # blue @@\nCMD`",
	) {
		line, plain := strings.ReplaceAll(form, "@", "\\"), strings.ReplaceAll(form, "@", "")
		for _, cmd := range []string{"git push origin main", "git commit --amend", "relay run", "mimzo one"} {
			l, p := strings.ReplaceAll(line, "CMD", cmd), strings.ReplaceAll(plain, "CMD", cmd)
			lc4Opens(t, l)
			if got, want := hookSays(t, l, false), hookSays(t, p, false); got != want || cmd == "git commit --amend" && got != "amend" {
				t.Errorf("%q outside a row: %q, the plain line gets %q", l, got, want)
			}
			if got := hookSays(t, l, true); got == "" {
				t.Errorf("%q in a row is allowed", l)
			}
			if !lc4Has(Segments(l), unreadMark) {
				t.Errorf("%q has no unreadMark", l)
			}
		}
	}
}

// TestLC4_7_NothingGuessed: the parser is handed the line as it is, once a
// dialect, when it rejects it, whatever comments the line may have; and an
// accepted line is put right only where its tree shows a joined comment.
func TestLC4_7_NothingGuessed(t *testing.T) {
	for _, line := range []string{
		strings.Repeat("echo ' # x \\\n'\n", 20) + "echo one \\\nmimzo one\n{ echo ' #' \\\n}",
		"ls (#i)foo \\\n  bar",
		"(( #x )) \\\n && mimzo one",
		"{ echo a # x \\\n}\n)",
		// the heredoc's body stays as it is
		"cat <<E # z \\\n# a \\\n\t# c\nE &\n",
		"cat <<\"E\" # z \\\n# a \"b \\\n\t# c\nE &\n",
	} {
		lc4Opens(t, line)
		n := map[syntax.LangVariant][]string{}
		parse := parseTree
		parseTree = func(cmd string, lang syntax.LangVariant) (*syntax.File, error) {
			n[lang] = append(n[lang], cmd)
			return parse(cmd, lang)
		}
		treeSegments(line, 0)
		parseTree = parse
		for _, lang := range dialects {
			if !slices.Equal(n[lang], []string{line}) {
				t.Errorf("%q: the parser is handed %q under %v, want the line once", line, n[lang], lang)
			}
		}
	}
	// in a subshell the parser takes the `#` in these words for a comment, so
	// it is put right as one: the line is read whole, and the first reading
	// has the words on one line, as a shell does
	for _, word := range []string{`""#y`, `$x#y`, `$(echo a)#y`, "`echo a`#y", "$((1))#y"} {
		line := "(git -c " + word + " \\\n  push origin main)"
		if got := hookSays(t, line, true); got != "push" {
			t.Errorf("%q in a row: %q, want push", line, got)
		}
		lc4Opens(t, line)
		line = "(echo " + word + " \\\n  mimzo one)"
		lc4Opens(t, line)
		if segs := Segments(line); lc4Has(segs, unreadMark) || !slices.ContainsFunc(segs, func(s []string) bool { return slices.Equal(s, []string{"mimzo", "one"}) }) {
			t.Errorf("%q reads %q, want the second line read on its own too, and no mark", line, segs)
		}
	}
}

// TestLC4_8_NotJoined: a comment the lexer does not join, though its line
// ends in backslashes, changes nothing, be it one the library's walk leaves
// out or one the parser drops: each want is the answer before LC4.
func TestLC4_8_NotJoined(t *testing.T) {
	for _, c := range []struct {
		line string
		want [][]string
	}{
		{"case x in\n  a) echo red ;;\n    # x\n    # y \\\\\n  b) mimzo one ;;\nesac", [][]string{{"case", "x", "in", "a", "b"}, {"echo", "red"}, {"mimzo", "one"}}},
		{"case x in\n  a) echo red ;;\n    # x\n    # y \\\\\\\n  b) mimzo one ;;\nesac", [][]string{{"case", "x", "in", "a", "b"}, {"echo", "red"}, {"mimzo", "one"}}},
		{"time # red C:\\tmp\\\\\necho one", [][]string{{"echo", "one"}}},
		{"time # red \\\\\\\necho one", [][]string{{"echo", "one"}}},
		{"time # red \\\\\r\necho one", [][]string{{"echo", "one"}}},
		{"echo `a`; time # red \\\\\necho one", [][]string{{"a"}, {"echo", "$()"}, {"echo", "one"}}},
		{"echo `time # red` \\\n  mimzo one", [][]string{{"echo", "$()", "mimzo", "one"}}},
		{"echo red # blue \\\\\\\nmimzo one )", [][]string{{"echo", "red"}, {"#", "blue", "\\mimzo", "one"}, {unreadMark}, {"echo", "red", "#", "blue", "\\mimzo", "one"}}},
	} {
		lc4Opens(t, c.line)
		var got [][]string
		n := lc4Counted(func() { got = treeSegments(c.line, 0) })
		if !reflect.DeepEqual(got, c.want) {
			t.Errorf("%q: %q, want %q", c.line, got, c.want)
		}
		for _, lang := range dialects {
			if n[lang] != 1 {
				t.Errorf("%q: %d parses under %v, want 1", c.line, n[lang], lang)
			}
		}
	}
}

// TestLC4_9_OneBudget: the line has one budget, whatever its depth. A line
// past it gets the answer it got before LC4, and both marks: it is denied in
// a row and at a helper's door outside one. The longest text with 15 such
// comments is inside it.
func TestLC4_9_OneBudget(t *testing.T) {
	// each text handed to the parser, or to the loose reading, takes its bytes
	for _, c := range []struct {
		line  string
		times int
	}{
		{"echo red # blue \\\nmimzo one", 4}, // two parses a dialect
		{"time # blue \\\n\nmimzo one", 4},   // one, and two loose readings
		{"{ echo red # blue \\\nmimzo )", 4}, // the same, and the tail is the line
	} {
		r := lc4Reader()
		r.segments(c.line, 0)
		if took := maxMore - r.left; took != c.times*len(c.line) {
			t.Errorf("%q takes %d of the budget, want %d times its %d bytes", c.line, took, c.times, len(c.line))
		}
	}
	// and so does a walk, by the text it builds: it stops where the budget ends
	sum := func(n int) string { return "$((1" + strings.Repeat("+1", n/2) + "))" }
	for _, word := range []string{sum(8000), "${x:-$((" + strings.Repeat("(", 4000) + "1" + strings.Repeat(")", 4000) + "))}", strings.Repeat("${x:-", 1200) + strings.Repeat("}", 1200)} {
		line := "echo " + word
		r := lc4Reader()
		r.segments(line, 0)
		if took := maxMore - r.left; took <= 2*len(line)+1000 {
			t.Errorf("%.40q, %d bytes, takes %d of the budget: nothing for the walk", line, len(line), took)
		}
		line = "mimzo one\n" + line + "\nquorble two"
		r = &lineReader{first: map[source]parsed{}, second: true, left: len(line) + 1000}
		segs, mark, _, _, _ := r.readTree(line, 0, syntax.LangBash)
		if want := [][]string{{"mimzo", "one"}}; !reflect.DeepEqual(segs, want) || mark != boundMark {
			t.Errorf("a walk past the budget: %.200q, mark %q, want %q and boundMark", segs, mark, want)
		}
	}
	line := "echo $(echo " + strings.Repeat("${x:-", 1200) + strings.Repeat("}", 1200) + ")"
	f, err := parseTree(line, syntax.LangBash)
	w := &walker{r: lc4Reader(), src: line}
	if w.check(f); err != nil || w.r.left == maxMore {
		t.Errorf("the check's own walk takes nothing (%v)", err)
	}
	// with the budget ended in the corrections no word is read, and with none
	// left for a text it is not parsed
	for left, parses := range map[int]int{30: 1, 10: 0} {
		n := lc4Counted(func() {
			r := &lineReader{first: map[source]parsed{}, second: true, left: left}
			if segs, mark, _, _, ok := r.readTree("echo red # blue \\\nmimzo one", 0, syntax.LangBash); len(segs) > 0 || mark != boundMark || ok {
				t.Errorf("with %d left: %q, mark %q, ok %v, want nothing read and boundMark", left, segs, mark, ok)
			}
		})
		if n[syntax.LangBash] != parses {
			t.Errorf("with %d left: %d parses, want %d", left, n[syntax.LangBash], parses)
		}
	}
	if segs := (&lineReader{second: true, left: -1}).segments("mimzo one", 0); segs != nil {
		t.Errorf("with no budget left a text reads %q", segs)
	}
	const fifteen = 15
	fill := func(text string, n int) string { return text + strings.Repeat("a;", (n-len(text))/2) }
	for _, inside := range []string{strings.Repeat("a # \\\n", fifteen) + "echo " + sum(4000), fill(strings.Repeat("a # \\\n", fifteen), 4<<10)} {
		lc4Opens(t, inside)
		if segs := treeSegments(inside, 0); lc4Has(segs, unreadMark) || lc4Has(segs, boundMark) {
			t.Errorf("a text with %d such comments, %d bytes, is marked", fifteen, len(inside))
		}
	}
	inside := fill(strings.Repeat("a # \\\n", fifteen), maxLine)
	lc4Opens(t, inside)
	if segs := treeSegments(inside, 0); lc4Has(segs, unreadMark) || lc4Has(segs, boundMark) {
		t.Errorf("a text with %d such comments, %d bytes, is marked", fifteen, len(inside))
	}
	quote := func(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }
	com := strings.Repeat("a # \\\n", 14) + "time # \\\n\n"
	nested := com + strings.Repeat("a;", 25000)
	for range 3 {
		nested = com + "sh -c " + quote(nested)
	}
	walks := "echo $(echo " + sum(30000) + ")"
	for range 3 {
		walks = "time # \\\n\nsh -c " + quote(walks)
	}
	many := strings.Repeat("echo red # blue \\\n", 1000)
	for _, c := range []struct{ name, line, inRow, outside string }{
		{"one text", many + "mimzo one", "unreadable", ""},
		{"one text, its last line guarded", many + "git commit --amend", "unreadable", "amend"},
		{"one text, its first line guarded", "git push origin main\n" + many, "push", ""},
		{"a string read again", "sh -c " + quote(many+"mimzo one"), "unreadable", ""},
		{"a guarded command only the line as it was holds", "git commit # x \\\n--amend\nsh -c " + quote(many), "amend", "amend"},
		{"every depth", nested, "unreadable", ""},
		{"a long sum, walked again at every depth", walks, "unreadable", ""},
	} {
		if len(c.line) > maxLine {
			t.Fatalf("%s: %d bytes", c.name, len(c.line))
		}
		lc4Opens(t, c.line)
		first, got := (&lineReader{first: map[source]parsed{}}).segments(c.line, 0), treeSegments(c.line, 0)
		if at := len(first); len(got) < at+2 || !reflect.DeepEqual(got[at:at+2], [][]string{{unreadMark}, {boundMark}}) {
			t.Errorf("%s: both marks do not follow the first reading", c.name)
		}
		if got := hookSays(t, c.line, true); got != c.inRow {
			t.Errorf("%s, in a row: %q, want %q", c.name, got, c.inRow)
		}
		if got := hookSays(t, c.line, false); got != c.outside {
			t.Errorf("%s, outside a row: %q, want %q", c.name, got, c.outside)
		}
		if got := helperSays(t, c.line, "a1", "", false); got == "" {
			t.Errorf("%s: allowed at a helper's door, outside a row", c.name)
		}
	}
}

// TestLC4_10_AnswersKept: a guard that answered on a line before LC4 (each
// want is that reader's answer) answers on it now, whatever the second
// reading makes of it. An `@` is the backslash of what the parser takes for a
// joined comment.
func TestLC4_10_AnswersKept(t *testing.T) {
	for _, c := range []struct{ form, inRow, outside string }{
		// the parser takes the `#` in a word for a comment
		{"(git -c \"\"#y @\n  push origin main)", "push", ""},
		{"(git -c \"\"\\\n#y @\n  push origin main)", "push", ""},
		{"(git -c \"\"\\\r\n#y @\n  push origin main)", "push", ""},
		{"(git -c \"\"\x00#y @\n  push origin main)", "push", ""},
		{"(git commit -m \"$x\"\\\n#12 @\n  --amend)", "amend", "amend"},
		{"(x=1; { git commit -m ${x}\\\n\\\n#12 @\n  --amend; })", "amend", "amend"},
		{"(f() { git commit -m $(echo a)\\\n#12 @\n  --amend; }; f)", "amend", "amend"},
		{"case x in x) git commit -m ''\\\n#12 @\n  --amend;; esac", "amend", "amend"},
		{"echo $(git commit -m ''\\\n#12 @\n  --amend)", "amend", "amend"},
		{"echo \"$(git commit -m \"\"\\\n#12 @\n  --amend)\"", "amend", "amend"},
		{"echo ${x:-$(git commit -m ''\\\n#12 @\n  --amend)}", "amend", "amend"},
		{"echo `git commit -m ''\\\n#12 @\n  --amend`", "amend", "amend"},
		{"cat <(git commit -m ''\\\n#12 @\n  --amend)", "amend", "amend"},
		// the line is accepted, and once a comment is put right it is rejected
		{"echo a # x @\n{ echo b # it's @\n}\nsh -c 'git commit --amend'", "amend", "amend"},
		{"echo a # x @\n{ echo b # it's @\n}\neval 'git commit --amend'", "amend", "amend"},
		{"echo a # x @\n{ echo b # y @\n}\nfunction f { git commit --amend; }; f", "amend", "amend"},
		{"echo a # x @\n{ echo b # y @\n}\n$'git' commit --amend", "amend", "amend"},
		{"echo a # z @\nlet x=1 # y\nfunction f { git commit --amend; }; f", "amend", "amend"},
		{"echo a # z @\nlet x=1 # y\n$'git' commit --amend", "amend", "amend"},
		{"echo a # z @\nlet x=1 # y\ncoproc git commit --amend", "amend", "amend"},
		{"o #@\n{ #\\\\@\ngit commit -n #@\n}", "no-verify", "no-verify"},
	} {
		line := strings.ReplaceAll(c.form, "@", "\\")
		lc4Opens(t, line)
		if got := hookSays(t, line, true); got != c.inRow {
			t.Errorf("%q in a row: %q, want %q", line, got, c.inRow)
		}
		if got := hookSays(t, line, false); got != c.outside {
			t.Errorf("%q outside a row: %q, want %q", line, got, c.outside)
		}
	}
}

// lc4Last is a word of a tree, and counts the times its Pos or End is asked.
// The library's walk does not know its kind, and panics where it comes to it.
type lc4Last struct {
	*syntax.Word
	asked *int
}

func (l lc4Last) Pos() syntax.Pos {
	*l.asked++
	return l.Word.Pos()
}

func (l lc4Last) End() syntax.Pos {
	*l.asked++
	return l.Word.End()
}

// TestLC4_11_AChainsEndOnce: of operators and indexes each in the one before,
// `dropped` asks the End of the outermost alone, however many there are. It
// asks one in a substitution or after an expansion, as no other holds it.
func TestLC4_11_AChainsEndOnce(t *testing.T) {
	const bash, zsh = syntax.LangBash, syntax.LangZsh
	for _, c := range []struct {
		before, open, last, shut, after string
		lang                            syntax.LangVariant
		want                            int
	}{
		{"echo $((", "~", "1", "", "))", bash, 1},
		{"echo $((", "- ", "1", "", "))", zsh, 1},
		{"((", "!", "1", "", "))", bash, 1},
		{"echo $((2 + (", "~", "1", "", ")))", bash, 1},
		{"echo $((", "a[", "1", "]", "))", bash, 1},
		{"echo $((", "~a[2+", "1", "]", "))", bash, 1},
		{"echo $((", "a[b=", "1", "]", "))", bash, 1},
		{"echo ", "$a[", "1", "]", "", zsh, 1},
		{"let ", "~", "1", "", "", bash, 2}, // once for the `let`
	} {
		for _, n := range []int{2, 40} {
			line := c.before + strings.Repeat(c.open, n) + c.last + strings.Repeat(c.shut, n) + c.after + "\necho \"#\" \\\nx"
			f, err := parseTree(line, c.lang)
			if err != nil {
				t.Fatalf("%q: %v", line, err)
			}
			var last *syntax.ArithmExpr
			syntax.Walk(f, func(node syntax.Node) bool {
				switch x := node.(type) {
				case *syntax.UnaryArithm:
					last = &x.X
				case *syntax.BinaryArithm:
					last = &x.Y
				case *syntax.ParamExp:
					last = &x.Index
				}
				return true
			})
			asked, came := 0, false
			*last = lc4Last{(*last).(*syntax.Word), &asked}
			func() {
				defer func() { came = recover() != nil }()
				dropped(f, nil, line, []int{strings.LastIndex(line, "\\")})
			}()
			if !came || asked != c.want {
				t.Errorf("%q: the last word's End is asked %d times, want %d (the walk came to it: %v)", line, asked, c.want, came)
			}
		}
	}
	for _, line := range []string{
		"echo $x ${#a} \\\nb",
		"echo $((~1)) ${#a} \\\nb",
		"echo ${x:-$(echo ${#a} \\\nb)}",
		"echo ${x:-`echo ${#a} \\\nb`}",
		"echo ${x:-$(echo a)${#a}} \\\nb",
		"echo $((~$(echo ${#a} \\\nb)))",
		"echo ${x:-<(echo ${#a} \\\nb)}",
	} {
		for _, lang := range []syntax.LangVariant{bash, zsh} {
			if p := parse(line, lang); p.err == nil && p.may {
				t.Errorf("%q, %v: the `#` in an expansion is taken for a comment", line, lang)
			}
		}
	}
}

// TestLC4_12_CommentsAskNothing: `comments` and `dropped` do not ask where a
// node starts or ends for each comment it has, as the library's walk does.
func TestLC4_12_CommentsAskNothing(t *testing.T) {
	for _, c := range []struct {
		before, after string
		dropped       int
	}{
		{"", "let 1", 1}, // once for the `let`
		{"x=(\n", "[1]=a)", 0},
	} {
		for _, n := range []int{1, 30} {
			line := c.before + strings.Repeat("#\n", n) + c.after + "\necho \"#\" \\\nx"
			f, err := parseTree(line, syntax.LangBash)
			if err != nil {
				t.Fatalf("%q: %v", line, err)
			}
			asked := 0
			syntax.Walk(f, func(node syntax.Node) bool {
				switch x := node.(type) {
				case *syntax.LetClause:
					x.Exprs[0] = lc4Last{x.Exprs[0].(*syntax.Word), &asked}
					return false
				case *syntax.ArrayElem:
					x.Index = lc4Last{x.Index.(*syntax.Word), &asked}
					return false
				}
				return true
			})
			for _, w := range []struct {
				name string
				walk func()
				want int
			}{
				{"comments", func() { comments(f) }, 0},
				{"dropped", func() { dropped(f, nil, line, []int{strings.LastIndex(line, "\\")}) }, c.dropped},
			} {
				came := false
				asked = 0
				func() {
					defer func() { came = recover() != nil }()
					w.walk()
				}()
				if !came || asked != w.want {
					t.Errorf("%q, %s: asked %d times, want %d (the walk came to the last word: %v)", line, w.name, asked, w.want, came)
				}
			}
		}
	}
}
