# Detect Oversized UDP Messages in Go

A telemetry decoder accepts payloads up to 1,200 bytes. A peer sends 1,201 bytes, and the first 1,200 happen to form a valid message. Can a length check after a 1,200-byte read distinguish this from an exact fit?

With ordinary Unix UDP reads, both can return the same prefix and length. A second read consumes another datagram. The discarded suffix is gone. You can detect the **protocol violation** without knowing the original length by leaving room for one extra byte.

## Define the contract

Use a normal IPv4 UDP socket on macOS or Linux with receive aggregation disabled. This lab treats a zero-byte datagram as valid. The limit is a decision made by our application. It makes no promise about which path can carry a packet without fragmentation.

| Sent payload | Bytes available to this reader | Action |
| ---: | ---: | --- |
| 0 | 0 | Deliver an empty record |
| 1,199 | 1,199 | Deliver |
| 1,200 | 1,200 | Deliver |
| 1,201 | 1,201 | Reject |
| 4,096 | 1,201 | Reject without guessing the original length |

Create an empty directory and run `go mod init example.com/receiver`. Save this as `receive.go`.

```go
package receiver

import (
	"errors"
	"net"
	"net/netip"
)

const Limit = 1200

type Scratch [Limit + 1]byte

var ErrOversize = errors.New("UDP payload exceeds 1200 bytes")

func Read(c *net.UDPConn, buf *Scratch) ([]byte, netip.AddrPort, error) {
	n, peer, err := c.ReadFromUDPAddrPort(buf[:])
	if err != nil {
		return nil, peer, err
	}
	if n > Limit {
		return nil, peer, ErrOversize
	}
	return buf[:n:n], peer, nil
}
```

The caller owns the array. The full slice expression `buf[:n:n]` limits capacity to the received length, preventing a caller from reslicing into stale bytes left by a longer packet. Appending a byte now requires separate storage. **The visible bytes still alias the array.** A subsequent read can overwrite them.

The error check precedes the size check. Some socket implementations report a read error on truncation. This reader discards that input and returns the error to its caller. The table describes the successful short-read behavior exercised here. See [Go’s UDPConn methods](https://pkg.go.dev/net#UDPConn.ReadFromUDPAddrPort) and [Linux UDP receive behavior](https://man7.org/linux/man-pages/man7/udp.7.html).

## Exercise the real socket boundary

Save as `receive_test.go`. The OS selects the ports. Each send is followed by one read with a deadline, so a missing datagram produces a test failure instead of an indefinite wait.

```go
package receiver

import (
	"bytes"
	"errors"
	"net"
	"testing"
	"time"
)

func TestBoundary(t *testing.T) {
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
	var buf Scratch
	for _, size := range []int{0, Limit - 1, Limit, Limit + 1, 4096, 2} {
		sent := bytes.Repeat([]byte{0x41}, size)
		if err := rx.SetReadDeadline(time.Now().Add(2 * time.Second)); err != nil {
			t.Fatal(err)
		}
		if _, err := tx.Write(sent); err != nil {
			t.Fatal(err)
		}
		got, peer, err := Read(rx, &buf)
		if size > Limit {
			if !errors.Is(err, ErrOversize) || got != nil {
				t.Fatalf("size %d: got %d bytes, %v", size, len(got), err)
			}
			continue
		}
		if err != nil || !bytes.Equal(got, sent) || cap(got) != size || peer != tx.LocalAddr().(*net.UDPAddr).AddrPort() {
			t.Fatalf("size %d: got %d bytes from %v, %v", size, len(got), peer, err)
		}
	}
}
```

Run `go test -v -run TestBoundary`. The final two-byte message checks recovery after the oversized input. If the receiver tried to drain an imagined remainder, it could consume the next valid message. The empty first packet also catches code that treats every zero-length read as end of input.

## Break the implementation deliberately

Change only the argument of `ReadFromUDPAddrPort` to `buf[:Limit]` and rerun the test. On the systems above the first failing case should be 1,201. Restore the extra byte. If a fixed-size wire format requires exactly 1,200 bytes, add a separate short-message check after the oversized case.

For asynchronous processing, follow [the bounded UDP handoff lab](19-udp-queue-ownership.md) to keep accepted bytes stable while receiving the next message.
