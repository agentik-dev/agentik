package main

import (
	"bytes"
	"errors"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/effects"
	"github.com/agentik-dev/agentik-relay/internal/gate"
	"github.com/agentik-dev/agentik-relay/internal/night"
	"github.com/agentik-dev/agentik-relay/internal/packet"
	"github.com/agentik-dev/agentik-relay/internal/relay"
)

func TestRunGateReportsLostLedger(t *testing.T) {
	fx := effects.Effects{Git: &effects.FakeGit{}, Ledger: &effects.FakeLedger{Err: errors.New("disk full")}}
	var stderr bytes.Buffer
	res, _, _ := runGate(&stderr, fx, &night.Staged{Branch: "row"}, &packet.Packet{}, nil, &gate.ExitFacts{}, gate.Verify{})
	if res != relay.Unrun || stderr.String() != "relay run: gate row: the ledger: disk full\n" {
		t.Fatalf("result %v, stderr %q", res, stderr.String())
	}
}
