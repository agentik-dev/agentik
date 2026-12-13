package packet

import (
	"os"
	"path/filepath"
	"testing"
)

// examplePath is the public example a newcomer copies (UX17 R1): the
// repo's root `examples/packet.md`, from this package's folder.
var examplePath = filepath.Join("..", "..", "examples", "packet.md")

func loadExample(t *testing.T) *Packet {
	t.Helper()
	src, err := os.ReadFile(examplePath)
	if err != nil {
		t.Fatalf("the example packet: %v", err)
	}
	pk, err := Parse(examplePath, src)
	if err != nil {
		t.Fatalf("the example packet is refused: %v", err)
	}
	return pk
}

// TestUX17_1_ExampleParses: the example is one complete packet that Parse,
// the check `plan` makes of every packet, takes with no error, every row
// and section filled. Red with the file absent.
func TestUX17_1_ExampleParses(t *testing.T) {
	pk := loadExample(t)
	if len(pk.MayTouch) == 0 || len(pk.Acceptance) == 0 || pk.Turns == 0 || pk.Context == 0 || pk.Verify == "" {
		t.Errorf("%d may-touch, %d acceptance, %d turns, %d context, verify %q", len(pk.MayTouch), len(pk.Acceptance), pk.Turns, pk.Context, pk.Verify)
	}
	for k, s := range pk.Sections {
		if s == "" {
			t.Errorf("section %d. %s: empty", k+1, SectionTitles[k])
		}
	}
	for k, l := range pk.Acceptance {
		if why := Unbounded(l.Shell); why != "" {
			t.Errorf("acceptance item %d (`%s`): unbounded: %s", k+1, l.Shell, why)
		}
	}
}

// TestUX17_2_ExampleOrdersNothingPerAct: `plan` gives the example no
// per-act warning for its own verify line.
func TestUX17_2_ExampleOrdersNothingPerAct(t *testing.T) {
	pk := loadExample(t)
	if place := pk.OrdersPerAct(pk.Verify); place != "" {
		t.Errorf("%s orders the verify line `%s` per act", place, pk.Verify)
	}
}
