# Hand UDP Packets to Workers Without Reusing Their Bytes

Suppose a receiver sends `buf[:n]` down a buffered channel, immediately reads into `buf` again and leaves decoding to a worker. The channel copies the slice descriptor. The worker and reader can still touch the same array. Even if the reader finishes overwriting it before the worker starts, the worker can silently decode the wrong message.

Extend the [payload limit lab](18-udp-payload-limits.md) in the same package. We will choose one explicit overload policy. When the queue is full, keep the waiting packets and reject the newest arrival. This makes sense for a short ordered backlog. A display tracking only the latest position might prefer replacement by device ID.

## Transfer a value with its own array

Save as `queue.go`. One goroutine owns the socket read loop, the counters and the send side of the queue. Consumers can range over the output channel.

```go
package receiver

import (
	"errors"
	"net"
	"net/netip"
)

type Packet struct {
	Peer netip.AddrPort
	Data [Limit]byte
	N    int
}

type Counts struct{ Accepted, Full, Oversize uint64 }

func (c *Counts) Offer(out chan<- Packet, peer netip.AddrPort, data []byte) {
	if len(data) > Limit {
		c.Oversize++
		return
	}
	p := Packet{Peer: peer, N: len(data)}
	copy(p.Data[:], data)
	select {
	case out <- p:
		c.Accepted++
	default:
		c.Full++
	}
}

// Pump owns out and closes it when reading stops.
func Pump(rx *net.UDPConn, out chan<- Packet) (Counts, error) {
	defer close(out)
	var c Counts
	var buf Scratch
	for {
		data, peer, err := Read(rx, &buf)
		if errors.Is(err, ErrOversize) {
			c.Oversize++
			continue
		}
		if err != nil {
			return c, err
		}
		c.Offer(out, peer, data)
	}
}
```

A send copies the packet value, including its array. Only `Data[:N]` belongs to the payload. The `default` case avoids waiting for space. Do not check `len(out)` and then send as two separate decisions. A nonblocking send makes the decision at the operation itself.

There are two routes to the oversize counter. The socket reader rejects a long message before calling `Offer`. A direct caller of `Offer` also gets a length check. The `continue` keeps these paths disjoint. For successful receives including oversize observations, the accounting identity is `reads = Accepted + Full + Oversize`. A socket error ends the loop separately. Accepted counts queue entries, even if a worker later fails to decode one.

## Prove the policy and shutdown behavior

Save as `queue_test.go`. The first test deliberately performs every operation in one goroutine. It forces the aliasing failure that a race detector alone could miss. The second uses the real socket and closes it only after observing the valid packet.

```go
package receiver

import (
	"errors"
	"net"
	"net/netip"
	"testing"
	"time"
)

func TestOwnership(t *testing.T) {
	out := make(chan Packet, 1)
	peer := netip.MustParseAddrPort("127.0.0.1:8000")
	var c Counts
	buf := []byte("first")
	c.Offer(out, peer, buf)
	copy(buf, "later")
	c.Offer(out, peer, buf)
	c.Offer(out, peer, make([]byte, Limit+1))
	first := <-out
	if string(first.Data[:first.N]) != "first" || first.Peer != peer {
		t.Fatal("queued packet changed")
	}
	c.Offer(out, peer, buf)
	close(out)
	var drained int
	for p := range out {
		if string(p.Data[:p.N]) != "later" {
			t.Fatal("wrong second payload")
		}
		drained++
	}
	if drained != 1 || c != (Counts{Accepted: 2, Full: 1, Oversize: 1}) {
		t.Fatalf("drained=%d counts=%+v", drained, c)
	}
}

type result struct {
	counts Counts
	err    error
}

func TestPump(t *testing.T) {
	rx, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	defer rx.Close()
	tx, err := net.DialUDP("udp4", nil, rx.LocalAddr().(*net.UDPAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Close()
	if err := rx.SetReadDeadline(time.Now().Add(3 * time.Second)); err != nil {
		t.Fatal(err)
	}
	out := make(chan Packet, 1)
	done := make(chan result, 1)
	go func() { c, err := Pump(rx, out); done <- result{c, err} }()
	for _, data := range [][]byte{make([]byte, Limit+1), []byte("ok")} {
		if _, err := tx.Write(data); err != nil {
			t.Fatal(err)
		}
	}
	p, ok := <-out
	if !ok || string(p.Data[:p.N]) != "ok" {
		t.Fatal("missing valid packet")
	}
	if err := rx.Close(); err != nil {
		t.Fatal(err)
	}
	r := <-done
	if !errors.Is(r.err, net.ErrClosed) || r.counts != (Counts{Accepted: 1, Oversize: 1}) {
		t.Fatalf("%+v", r)
	}
	if _, open := <-out; open {
		t.Fatal("output still open")
	}
}
```

Run `go test -race -count=10 -timeout=45s ./...`. A one-slot queue and a paused consumer force the first overload decision without sleeps. The loopback case assumes its two local messages arrive in send order. Keep the deterministic test for policy decisions, since UDP offers no ordering guarantee across a network.

## Test the difference between capacity and ownership

Add this test to `queue_test.go`. It uses the existing imports and avoids goroutine scheduling entirely.

```go
func TestSliceLifetime(t *testing.T) {
	var buf Scratch
	copy(buf[:], "old")
	borrowed := buf[:3:3]
	extended := append(borrowed, '!')
	copy(buf[:], "new")
	if string(borrowed) != "new" || string(extended) != "old!" {
		t.Fatalf("borrowed=%q extended=%q", borrowed, extended)
	}
}
```

The three-index slice prevents the append from using spare capacity. It does nothing to detach the original three bytes. The append had to allocate, so only the extended result retains the old prefix. Change `buf[:3:3]` to `buf[:3]` and predict which assertion fails. Restore the capacity limit after the experiment.

## Bound the cost

A channel with 256 slots reserves 307,200 bytes for payload arrays alone. Add addresses, lengths, alignment, channel bookkeeping and any packets held by workers. This design also copies bytes before learning whether a busy queue can accept them. Benchmark with realistic message sizes and drop rates before introducing a buffer pool. A pool would require a rule for who returns each buffer on every exit path.

To stop a dedicated receiver, close its socket, let the pump close the output and allow consumers to drain it. The owner can classify [`net.ErrClosed`](https://pkg.go.dev/net#ErrClosed) as expected during planned shutdown. Closing the output from a consumer risks a send on a closed channel. If processing order matters, remember that several workers can finish in a different order from arrival.
