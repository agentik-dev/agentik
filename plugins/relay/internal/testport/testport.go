// Package testport gives a test a lock port that no connection takes by
// chance (night.LockPort). Test files alone import it.
package testport

import (
	"context"
	"errors"
	"fmt"
	"math/rand/v2"
	"net"
	"sync"
	"syscall"
)

// The ports given, 10000 to 19999: below every ephemeral range (Linux's
// 32768, darwin's 49152), so no outgoing connection takes one between two
// locks, and below every account's own lock port (night.LockPortBase).
const (
	base = 10000
	span = 10000
)

var (
	mu sync.Mutex
	// reserved holds each port given and its UDP socket. The map keeps the
	// socket open: net closes one that nothing refers to.
	reserved = map[int]net.PacketConn{}
	// first is the offset the search starts at, pinned by the test.
	first = func() int { return rand.IntN(span) }
)

// Free is a TCP port of 10000 to 19999, free on 127.0.0.1 and on the
// wildcard now, and given by no other call, in this process or in another
// that runs at the same time: a UDP socket on 127.0.0.1 at the same number
// reserves it until this process ends. The lock is TCP, so the reservation
// never holds it. A child given its parent's port does not call Free for it.
func Free() (int, error) {
	mu.Lock()
	defer mu.Unlock()
	last := errors.New("each was given")
	for i, start := 0, first(); i < span; i++ {
		port := base + (start+i)%span
		if _, given := reserved[port]; given {
			continue
		}
		udp, err := net.ListenPacket("udp4", fmt.Sprintf("127.0.0.1:%d", port))
		if err != nil {
			last = err
			continue
		}
		if err := tcpFree(port); err != nil {
			udp.Close()
			last = err
			continue
		}
		reserved[port] = udp
		return port, nil
	}
	return 0, fmt.Errorf("no free port from %d to %d: %w", base, base+span-1, last)
}

// tcpFree is nil when port binds on 127.0.0.1 and on both wildcards. It
// binds without the SO_REUSEADDR net sets, as the lock's 127.0.0.1 bind
// does: on BSD a bind with it passes a listener on another address. A
// machine with no IPv6 has no [::] to take.
func tcpFree(port int) error {
	lc := net.ListenConfig{Control: func(_, _ string, c syscall.RawConn) error {
		var err error
		if cerr := c.Control(func(fd uintptr) {
			err = syscall.SetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_REUSEADDR, 0)
		}); cerr != nil {
			return cerr
		}
		return err
	}}
	for _, a := range []struct{ network, host string }{{"tcp4", "127.0.0.1"}, {"tcp4", "0.0.0.0"}, {"tcp6", "[::]"}} {
		l, err := lc.Listen(context.Background(), a.network, fmt.Sprintf("%s:%d", a.host, port))
		if err == nil {
			l.Close()
		} else if a.network == "tcp4" || errors.Is(err, syscall.EADDRINUSE) {
			return err
		}
	}
	return nil
}
