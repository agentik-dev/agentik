package testport

import (
	"bufio"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"testing"

	"github.com/agentik-dev/agentik-relay/internal/night"
)

// childEnv makes a re-executed TestFreeTwoProcesses the second process.
const childEnv = "AGENTIK_TESTPORT_CHILD"

// TestFreeTwoProcesses: two processes at once take some hundred ports each,
// both searching from the same number. Every port lies in 10000 to 19999,
// outside the accounts' own, and none is given twice.
func TestFreeTwoProcesses(t *testing.T) {
	const each = 200
	old := first
	t.Cleanup(func() { first = old })
	first = func() int { return 0 }
	if os.Getenv(childEnv) != "" {
		for range each {
			port, err := Free()
			if err != nil {
				t.Fatal(err)
			}
			fmt.Printf("port %d\n", port)
		}
		io.Copy(io.Discard, os.Stdin) // holds its ports until the parent is done
		return
	}
	seen := map[int]string{}
	take := func(who string, port int) {
		if port < 10000 || port > 19999 || port >= night.LockPortBase {
			t.Errorf("%s was given %d, want 10000 to 19999", who, port)
		}
		if by, dup := seen[port]; dup {
			t.Errorf("%s was given %d, already given to %s", who, port, by)
		}
		seen[port] = who
	}
	mine := func(n int) {
		for range n {
			port, err := Free()
			if err != nil {
				t.Fatal(err)
			}
			take("this process", port)
		}
	}
	mine(each / 2)
	runtime.GC() // a reservation outlives the collector
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	c := exec.Command(self, "-test.run=^TestFreeTwoProcesses$", "-test.count=1")
	c.Env = append(os.Environ(), childEnv+"=1")
	c.Stderr = os.Stderr
	in, err := c.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	out, err := c.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := c.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { in.Close(); c.Wait() })
	mine(each / 2)
	got := 0
	for s := bufio.NewScanner(out); got < each && s.Scan(); got++ {
		var port int
		if _, err := fmt.Sscanf(s.Text(), "port %d", &port); err != nil {
			t.Fatalf("the child said %q", s.Text())
		}
		take("the child", port)
	}
	if got != each {
		t.Fatalf("the child gave %d ports, want %d", got, each)
	}
}

// TestFreeSkipsATakenPort: a listener on 127.0.0.1 or on the wildcard keeps
// its port from being given, and with every port given Free is 0 and an error.
func TestFreeSkipsATakenPort(t *testing.T) {
	oldFirst, oldReserved := first, reserved
	t.Cleanup(func() { first, reserved = oldFirst, oldReserved })
	for _, host := range []string{"127.0.0.1", "0.0.0.0", "[::]"} {
		port, err := Free()
		if err != nil {
			t.Fatal(err)
		}
		l, err := net.Listen("tcp", host+":"+strconv.Itoa(port))
		if err != nil {
			if host == "[::]" {
				continue // no IPv6 here
			}
			t.Fatal(err)
		}
		reserved[port].Close()
		delete(reserved, port)
		first = func() int { return port - base }
		got, err := Free()
		l.Close()
		if err != nil || got == port {
			t.Errorf("with a listener on %s:%d, Free = %d %v", host, port, got, err)
		}
		first = oldFirst
	}
	reserved = map[int]net.PacketConn{}
	for p := base; p < base+span; p++ {
		reserved[p] = nil
	}
	if port, err := Free(); port != 0 || err == nil {
		t.Errorf("with every port given, Free = %d %v, want 0 and an error", port, err)
	}
}
