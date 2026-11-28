---
title: '05. Real-Time & Edge Protocols: SSE, HTTP/3 QUIC & WebRTC'
---

# Real-Time & Edge Protocols: SSE, HTTP/3 QUIC & WebRTC

Beyond standard HTTP/1.1 REST and WebSockets, modern Go services frequently use **Server-Sent Events (SSE)** for unidirectional live updates, **HTTP/3 (QUIC)** for lossy mobile/edge networks, and **WebRTC (`pion/webrtc`)** for low-latency peer-to-peer media and data channels.

## Choosing the Right Protocol

| Protocol | Direction | Transport | Best Fit |
|----------|-----------|-----------|----------|
| **SSE** | Server → Client | Standard HTTP/1.1 or HTTP/2 | AI token streaming, live dashboards, notifications (auto-reconnect built into browsers) |
| **WebSockets** | Bi-directional | TCP upgrade | Chat, collaborative editors, multiplayer state |
| **HTTP/3 (QUIC)** | Request/Response + Streams | UDP + TLS 1.3 | Eliminates TCP head-of-line blocking on mobile/high-loss networks (`quic-go`) |
| **WebRTC** | Peer-to-peer Bi-directional | UDP (ICE/STUN/TURN + DTLS) | Audio/video streaming, ultra-low-latency data channels (`pion/webrtc`) |

## Production SSE Checklist in Go

1. Set `Content-Type: text/event-stream`, `Cache-Control: no-cache`, and `X-Accel-Buffering: no` (for NGINX proxies).
2. Send periodic comment heartbeats (`: keepalive\n\n` every 15–30s) so intermediate proxies do not close idle connections.
3. Include monotonic `id:` fields on events so reconnecting browsers send `Last-Event-ID` and resume without missing updates.
4. Always select on `<-r.Context().Done()` so disconnected clients release goroutines immediately.
5. Use `http.NewResponseController(w).Flush()` (or verify `http.Flusher`) and ensure `http.Server.WriteTimeout` is `0` (or managed per-write via `ResponseController.SetWriteDeadline`) so long streams are not killed prematurely.

## Protocol Decision Diagram & Runnable Go SSE Server Lab

![Comparison of real-time transport protocols in Go: SSE, WebSockets, QUIC WebTransport, and WebRTC](../../images/diagram-go-realtime-protocols.svg)

Implement a context-aware Server-Sent Events (SSE) endpoint with `Last-Event-ID` resumption and keepalive heartbeats using only Go's standard library:

```go
package sse

import (
	"fmt"
	"net/http"
	"strconv"
	"time"
)

type Event struct {
	ID   int64
	Data string
}

// StreamHandler streams events starting after Last-Event-ID until closed or client disconnects.
func StreamHandler(events []Event, heartbeat time.Duration) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		rc := http.NewResponseController(w)
		var lastID int64
		if raw := r.Header.Get("Last-Event-ID"); raw != "" {
			parsed, err := strconv.ParseInt(raw, 10, 64)
			if err != nil {
				http.Error(w, "invalid Last-Event-ID", http.StatusBadRequest)
				return
			}
			lastID = parsed
		}

		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("X-Accel-Buffering", "no")

		for _, ev := range events {
			if ev.ID <= lastID {
				continue
			}
			select {
			case <-r.Context().Done():
				return
			default:
			}
			if _, err := fmt.Fprintf(w, "id: %d\ndata: %s\n\n", ev.ID, ev.Data); err != nil {
				return
			}
			if err := rc.Flush(); err != nil {
				return
			}
		}

		ticker := time.NewTicker(heartbeat)
		defer ticker.Stop()

		for {
			select {
			case <-r.Context().Done():
				return
			case <-ticker.C:
				if _, err := fmt.Fprint(w, ": keepalive\n\n"); err != nil {
					return
				}
				if err := rc.Flush(); err != nil {
					return
				}
			}
		}
	}
}
```

### Testing SSE Resume and Disconnect Cleanup

```go
package sse

import (
	"bufio"
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestStreamHandler_ResumesFromLastEventID(t *testing.T) {
	events := []Event{
		{ID: 1, Data: "first"},
		{ID: 2, Data: "second"},
		{ID: 3, Data: "third"},
	}
	srv := httptest.NewServer(StreamHandler(events, 50*time.Millisecond))
	defer srv.Close()

	ctx, cancel := context.WithTimeout(t.Context(), 300*time.Millisecond)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, srv.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Last-Event-ID", "1")

	resp, err := srv.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()

	var lines []string
	sc := bufio.NewScanner(resp.Body)
	for sc.Scan() {
		line := sc.Text()
		if strings.HasPrefix(line, "data: ") {
			lines = append(lines, line)
		}
		if len(lines) == 2 {
			cancel() // Trigger client disconnect.
			break
		}
	}
	if len(lines) != 2 || lines[0] != "data: second" || lines[1] != "data: third" {
		t.Fatalf("unexpected resumed events: %v", lines)
	}
}
```

## HTTP/3 (QUIC) with `quic-go`

QUIC runs over UDP with built-in TLS 1.3 and independent multiplexed streams, preventing a single dropped packet from stalling unrelated RPCs:

```go
package edge

import (
	"crypto/tls"
	"net/http"

	"github.com/quic-go/quic-go/http3"
)

func ListenHTTP3(addr string, tlsCfg *tls.Config, handler http.Handler) error {
	srv := &http3.Server{
		Addr:      addr,
		TLSConfig: http3.ConfigureTLSConfig(tlsCfg),
		Handler:   handler,
	}
	return srv.ListenAndServe()
}
```

> [!NOTE]
> On Linux hosts running high-throughput QUIC servers, raise `net.core.rmem_max` and `net.core.wmem_max` (for example to `7500000`) so `quic-go` does not warn or drop UDP packets under burst load. Always advertise `Alt-Svc: h3=":443"; ma=86400` on your TCP/HTTP2 server so browsers upgrade cleanly and fall back when UDP/443 is firewalled.

## WebRTC Data Channels with `pion/webrtc`

When sub-100ms peer-to-peer delivery or media streaming is required, `pion/webrtc/v4` provides pure-Go ICE/DTLS/SCTP transport:

```go
package rtc

import (
	"fmt"

	"github.com/pion/webrtc/v4"
)

func NewDataChannelPeer(iceServers []webrtc.ICEServer) (*webrtc.PeerConnection, error) {
	pc, err := webrtc.NewPeerConnection(webrtc.Configuration{
		ICEServers: iceServers,
	})
	if err != nil {
		return nil, fmt.Errorf("create peer connection: %w", err)
	}
	pc.OnDataChannel(func(dc *webrtc.DataChannel) {
		dc.OnMessage(func(msg webrtc.DataChannelMessage) {
			_ = dc.Send(msg.Data) // Echo back over SCTP data channel.
		})
	})
	return pc, nil
}
```

## Production Checklist

- [ ] SSE responses disable proxy buffering (`X-Accel-Buffering: no`) and flush after every event.
- [ ] Long-lived SSE servers use per-write deadlines instead of a short global `http.Server.WriteTimeout`.
- [ ] HTTP/3 deployments keep HTTP/2 fallback active for corporate networks that block UDP/443.
- [ ] WebRTC peers always close `*webrtc.PeerConnection` on context cancellation to release UDP sockets and ICE goroutines.
