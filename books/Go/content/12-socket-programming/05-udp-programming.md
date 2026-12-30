---
title: 'Chapter 5: UDP Programming'
---

# Chapter 5: UDP Programming: When Connectionless Is Right

While TCP provides a reliable, ordered, full-duplex stream, that reliability comes at the cost of connection state, three-way handshakes, head-of-line blocking, and retransmission delays. When applications demand minimum latency, independent packet delivery, or one-to-many communication, the **User Datagram Protocol (UDP)** is the ideal tool.

In this chapter, you will learn when to choose UDP, how to write UDP servers and clients using Go's `net.PacketConn`, how to mitigate packet loss and fragmentation, how to layer reliability on top of UDP, and how to implement broadcast and multicast.

---

## Why Choose UDP Over TCP

UDP trades all guarantees of TCP for raw speed and simplicity:

| Feature | TCP | UDP |
|---|---|---|
| **Handshake** | 3-way (`SYN`, `SYN-ACK`, `ACK`) | None (immediate transmission) |
| **Header Overhead** | 20–60 bytes | 8 bytes |
| **Delivery Guarantee** | Yes (automatic retransmissions) | No (best effort) |
| **Order Guarantee** | Yes (strict sequence) | No (packets may arrive out of order) |
| **Flow & Congestion Control**| Yes (throttles on packet loss) | No (sender controls rate) |
| **Framing** | Byte stream (no message boundaries)| Datagrams (discrete message boundaries) |
| **Communication Pattern** | Point-to-point (unicast only) | Unicast, Broadcast, Multicast |

### Primary Use Cases for UDP

1. **Real-Time Media & Voice (VoIP, Video Streaming):** Dropping a frame of audio or video is far better than waiting 200ms for a retransmitted frame that is already obsolete.
2. **Online Multiplayer Gaming:** Player movement and state updates require minimum latency; obsolete state updates can be safely discarded.
3. **DNS Queries:** Simple request-and-reply transactions. If an answer doesn't arrive within 1 second, the client simply re-queries.
4. **Metrics & Telemetry (StatsD, Prometheus push agents):** High-frequency metrics where losing 0.1% of samples does not impair system observability.
5. **Modern Protocols (QUIC / HTTP/3):** Building specialized reliability, encryption, and multiplexing in user space over UDP to eliminate head-of-line blocking.

---

## Basic UDP Client and Server Patterns

Because UDP does not have persistent connections, servers do not use an accept loop. Instead, a single socket reads and writes independent datagrams to and from arbitrary addresses.

### The UDP Server

```go
// udp_server.go
package main

import (
	"fmt"
	"log"
	"net"
)

func main() {
	// Listen on UDP port 8888
	pc, err := net.ListenPacket("udp", ":8888")
	if err != nil {
		log.Fatalf("failed to bind UDP socket: %v", err)
	}
	defer pc.Close()

	log.Printf("UDP server listening on %s", pc.LocalAddr())

	buf := make([]byte, 2048)
	for {
		// Read a datagram and obtain the sender's address
		n, clientAddr, err := pc.ReadFrom(buf)
		if err != nil {
			log.Printf("Read error: %v", err)
			continue
		}

		log.Printf("Received %d bytes from %s: %s", n, clientAddr, string(buf[:n]))

		// Send reply back to the sender
		reply := []byte(fmt.Sprintf("ACK: %s", buf[:n]))
		if _, err := pc.WriteTo(reply, clientAddr); err != nil {
			log.Printf("Write error to %s: %v", clientAddr, err)
		}
	}
}
```

### The UDP Client

```go
// udp_client.go
package main

import (
	"fmt"
	"log"
	"net"
	"time"
)

func main() {
	// Resolve remote server address
	serverAddr, err := net.ResolveUDPAddr("udp", "127.0.0.1:8888")
	if err != nil {
		log.Fatal(err)
	}

	// Create an unbound local UDP socket
	conn, err := net.DialUDP("udp", nil, serverAddr)
	if err != nil {
		log.Fatal(err)
	}
	defer conn.Close()

	// Send message
	msg := []byte("ping from Go UDP client")
	if _, err := conn.Write(msg); err != nil {
		log.Fatal(err)
	}

	// Set read deadline to avoid blocking indefinitely if packet is dropped
	_ = conn.SetReadDeadline(time.Now().Add(2 * time.Second))

	replyBuf := make([]byte, 2048)
	n, _, err := conn.ReadFrom(replyBuf)
	if err != nil {
		log.Fatalf("Failed to receive reply: %v", err)
	}

	fmt.Printf("Server replied: %s\n", string(replyBuf[:n]))
}
```

---

## Handling Partial Reads and Packet Loss

### 1. Truncation and Buffer Sizing

On ordinary Unix UDP sockets, a short receive buffer can discard the rest of a datagram. A read that fills the buffer might be an exact fit or a truncated prefix. Size the buffer for the protocol you accept. The [payload limit lab](18-udp-payload-limits.md) tests one extra byte of space and the [worker queue lab](19-udp-queue-ownership.md) shows when to copy the payload.

### 2. Fragmentation and Path MTU

A path MTU of 1,500 bytes leaves 1,472 bytes for UDP payload over IPv4 with a 20-byte IP header, or 1,452 over IPv6 with only its base header. Both calculations subtract eight bytes for UDP. Tunnels, additional headers and smaller links change the result.

An oversized packet can be dropped or the send can fail. IPv4 permits fragmentation when allowed by the sender. IPv6 routers do not fragment packets. If fragments are used, all required pieces must arrive for reassembly. Consult the [UDP message size guidelines](https://www.rfc-editor.org/rfc/rfc8085.html#section-3.2) when choosing a send size.

---

## Implementing Reliability on Top of UDP

When you need UDP's multiplexing advantages but still require reliability, you can implement sequence numbers and acknowledgments in user space.

```
Sender                                            Receiver
  │  Packet [Seq: 1, Payload: "Data A"]              │
  ├─────────────────────────────────────────────────►│
  │  ACK [AckSeq: 1]                                 │
  │◄─────────────────────────────────────────────────┤
  │  Packet [Seq: 2, Payload: "Data B"] (Dropped)    │
  ├─── ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ✘│
  │  (Timer expires after 500ms)                     │
  │  Retransmit Packet [Seq: 2, Payload: "Data B"]   │
  ├─────────────────────────────────────────────────►│
  │  ACK [AckSeq: 2]                                 │
  │◄─────────────────────────────────────────────────┤
```

### Minimal Reliable Stop-and-Wait Protocol

```go
package main

import (
	"bytes"
	"encoding/binary"
	"errors"
	"net"
	"time"
)

type ReliablePacket struct {
	SeqNum uint32
	Data   []byte
}

func SendWithRetry(conn *net.UDPConn, pkt ReliablePacket, maxRetries int, timeout time.Duration) error {
	buf := new(bytes.Buffer)
	_ = binary.Write(buf, binary.BigEndian, pkt.SeqNum)
	buf.Write(pkt.Data)
	wireBytes := buf.Bytes()

	ackBuf := make([]byte, 4)

	for attempt := 0; attempt < maxRetries; attempt++ {
		if _, err := conn.Write(wireBytes); err != nil {
			return err
		}

		_ = conn.SetReadDeadline(time.Now().Add(timeout))
		n, err := conn.Read(ackBuf)
		if err == nil && n == 4 {
			ackSeq := binary.BigEndian.Uint32(ackBuf)
			if ackSeq == pkt.SeqNum {
				return nil // Successfully delivered and acknowledged!
			}
		}
		// If timeout occurred, loop retries transmission
	}
	return errors.New("packet delivery failed after maximum retries")
}
```

---

## Multicast and Broadcast with UDP

### 1. UDP Broadcast (Local Subnet Only)

Broadcast transmits a packet to all hosts on the local network segment (`255.255.255.255` or subnet broadcast address):

```go
// Enabling broadcast on UDP socket:
destAddr, _ := net.ResolveUDPAddr("udp4", "255.255.255.255:9999")
conn, _ := net.DialUDP("udp4", nil, destAddr)
_, _ = conn.Write([]byte("Discovery beacon"))
```

### 2. UDP Multicast (Targeted Groups)

Multicast delivers packets to a subscription group identified by a multicast IP (IPv4 range `224.0.0.0` to `239.255.255.255`). Go provides `golang.org/x/net/ipv4` for low-level multicast group membership and interface binding.

```go
// Subscribing to a multicast group using standard net:
mcastAddr, err := net.ResolveUDPAddr("udp", "224.0.0.1:9999")
if err != nil {
    log.Fatal(err)
}

// ListenMulticastUDP binds and joins the specified multicast group on all interfaces
conn, err := net.ListenMulticastUDP("udp", nil, mcastAddr)
if err != nil {
    log.Fatal(err)
}
defer conn.Close()
```

---

## Chapter Summary

- **UDP is connectionless and datagram-oriented**, preserving message boundaries with minimal header overhead.
- Servers use **`net.PacketConn`** and **`ReadFrom` / `WriteTo`** rather than the accept loops of TCP.
- Choose a send size that accounts for path MTU and headers. Enforce the receive limit separately.
- A receive buffer smaller than the datagram causes **silent truncation** of data.
- Applications requiring both low latency and reliability can build sequence numbers and ACK timeouts over UDP.
- In the next chapter, we will explore Unix Domain Sockets for ultra-fast local inter-process communication.
