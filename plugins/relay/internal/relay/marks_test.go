package relay

import (
	"slices"
	"testing"
)

func TestGateCauseUsesCallerHome(t *testing.T) {
	g := Gate{Gathered: true, ResultSeen: true, ExitOK: true, Commit: true, Clean: true,
		OriginSame: true, Outside: []string{"/home/test/file"}}
	if got := g.RedChecks(); !slices.Equal(got, []string{"touch"}) {
		t.Fatalf("red checks = %v", got)
	}
	if got := g.Cause("/home/test"); got != "touch: ~/file outside may touch" {
		t.Fatalf("cause = %q", got)
	}
}
