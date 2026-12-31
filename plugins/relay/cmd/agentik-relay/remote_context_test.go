package main

import (
	"context"
	"errors"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

func TestRemoteContextOnlyCancelsTheSelectedReader(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	dir := t.TempDir()
	fx := effects.Effects{Git: effects.OSGit{}}
	reader := withRemoteContext(ctx, fx).Git
	if _, err := reader.LsRemote(dir, "./missing"); !errors.Is(err, context.Canceled) {
		t.Fatalf("canceled reader: %v", err)
	}
	if _, err := fx.Git.LsRemote(dir, "./missing"); err == nil || errors.Is(err, context.Canceled) {
		t.Fatalf("original reader: %v", err)
	}
	fake := &effects.FakeGit{}
	if withRemoteContext(ctx, effects.Effects{Git: fake}).Git != fake {
		t.Fatal("replaced the injected Git implementation")
	}
}
