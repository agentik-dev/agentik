package night

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/agentik-dev/agentik-relay/internal/effects"
)

// ControlPath is the night's control file (§9): `agentik-relay stop` and `relay
// kill` append to it, the night's loop reads it after every event.
func ControlPath(state, night string) string {
	return filepath.Join(state, "nights", night, "control")
}

// ReadControl reads the control file: stop when a line reads `stop`, and
// every `kill <row>` line's row (`kill` alone is "*", every row). A missing
// file is no command.
func ReadControl(fs effects.FS, path string) (stop bool, kills []string) {
	b, err := fs.ReadFile(path)
	if err != nil {
		// A partial read of "kill <row>" can look like a kill of every row.
		return false, nil
	}
	return parseControl(b)
}

func parseControl(b []byte) (stop bool, kills []string) {
	for _, l := range strings.Split(string(b), "\n") {
		f := strings.Fields(l)
		switch {
		case len(f) == 1 && f[0] == "stop":
			stop = true
		case len(f) == 1 && f[0] == "kill":
			kills = append(kills, "*")
		case len(f) == 2 && f[0] == "kill":
			kills = append(kills, f[1])
		}
	}
	return stop, kills
}

// OpenControl is the night's open over its control file (AR34 act 1): one
// modified at or after since (the plan's start) was written for this
// night, during its plan, and is read with ReadControl and kept; an older
// one is a leftover and is removed, and reads as no command. Removal and
// appends share a stable lock so a writer cannot replace the file between
// its age check and removal.
func OpenControl(fs effects.FS, path string, since time.Time) (bool, []string, error) {
	unlock, err := fs.Lock(path + ".lock")
	if err != nil {
		return false, nil, err
	}
	defer unlock()
	stop, kills, old, err := controlSince(fs, path, since)
	if old {
		err = fs.Remove(path)
	}
	return stop, kills, err
}

// The measure watches without removing anything. The open retries a
// failed poll and refuses to start on a persistent error.
func controlSince(fs effects.FS, path string, since time.Time) (bool, []string, bool, error) {
	modified, err := fs.ModTime(path)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil, false, nil
	}
	if err != nil {
		return false, nil, false, err
	}
	if !modified.IsZero() && modified.Before(since) {
		return false, nil, true, nil
	}
	b, err := fs.ReadFile(path)
	if err != nil {
		return false, nil, false, err
	}
	stop, kills := parseControl(b)
	return stop, kills, false, nil
}

// controlLines is what ReadControl read, as the owner wrote it: `stop`,
// then each `kill <row>` (`kill` alone for "*"), comma-separated.
func controlLines(stop bool, kills []string) string {
	var out []string
	if stop {
		out = append(out, "stop")
	}
	for _, k := range kills {
		if k == "*" {
			out = append(out, "kill")
		} else {
			out = append(out, "kill "+k)
		}
	}
	return strings.Join(out, ", ")
}

// WriteControl appends one command line to the control file.
func WriteControl(fs effects.FS, path, line string) error {
	unlock, err := fs.Lock(path + ".lock")
	if err != nil {
		return err
	}
	defer unlock()
	old, err := fs.ReadFile(path)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	// Pollers never take the writer lock. Publish only a complete snapshot.
	if len(old) != 0 && old[len(old)-1] != '\n' {
		old = append(old, '\n')
	}
	tmp, err := fs.WriteTemp(filepath.Dir(path), ".control-*.tmp", append(append(old, line...), '\n'))
	if err != nil {
		return err
	}
	if err := fs.Rename(tmp, path); err != nil {
		_ = fs.Remove(tmp)
		return err
	}
	return nil
}
