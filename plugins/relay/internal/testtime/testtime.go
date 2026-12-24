// Package testtime scales a test's own time bound by the one factor of the
// suite's tests, AGENTIK_TEST_TIME_FACTOR, as each component's
// tests/_timing.py does. Test files alone import it.
package testtime

import (
	"math"
	"os"
	"strconv"
	"time"
)

// Scaled is d times AGENTIK_TEST_TIME_FACTOR: 3 by default, and where the
// value is under 1, empty or no number; with 1 it is d.
func Scaled(d time.Duration) time.Duration {
	f, err := strconv.ParseFloat(os.Getenv("AGENTIK_TEST_TIME_FACTOR"), 64)
	if err != nil || !(f >= 1) || math.IsInf(f, 0) {
		f = 3
	}
	return time.Duration(float64(d) * f)
}
