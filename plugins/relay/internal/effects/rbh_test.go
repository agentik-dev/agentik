package effects

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

// TestRBH_1_BandFileReadsNoDemand (rm-busy-hours-relay R1): band.json's
// `demand` is no longer read, since the session writes none. A file that
// still carries one, in any shape, reads every other key as before, never
// errs on it, and the result holds no demand.
func TestRBH_1_BandFileReadsNoDemand(t *testing.T) {
	if _, ok := reflect.TypeOf(BandFile{}).FieldByName("Demand"); ok {
		t.Error("BandFile still has a Demand field")
	}
	state := t.TempDir()
	env := func(k string) string { return map[string]string{"XDG_STATE_HOME": state, "HOME": "/nowhere"}[k] }
	p := filepath.Join(state, BandTool, "admission", "band.json")
	if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
		t.Fatal(err)
	}
	for _, demand := range []string{
		`{"band":"avoid","until":"2026-10-30T11:00:00-07:00","next":{"band":"free"}}`,
		`{"until":"2026-10-30T11:00:00-07:00"}`,
		`{"band":"avoid","until":"soon"}`,
		`{"band":null,"until":null}`,
		`"avoid"`, `null`, `[]`, `5`, `true`,
	} {
		for _, window := range []string{"none", "five_hour"} {
			body := `{"window":"` + window + `","resetsAt":"2026-10-30T10:30:00-07:00","demand":` + demand + `}`
			if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
				t.Fatal(err)
			}
			f, err := ReadBandFile(OSFS{}, env)
			if err != nil || f.Window != window {
				t.Fatalf("%s: read %+v, %v; want window %s", body, f, err, window)
			}
			b, err := json.Marshal(f)
			if err != nil || string(b) != `{"window":"`+window+`"}` {
				t.Errorf("%s: the result %s, %v; want it holding the window alone", body, b, err)
			}
		}
	}
}
