---
title: '100w Project: Concurrent TCP Broadcast Chat Server'
---

# 100w Build a Concurrent TCP Broadcast Chat Server

This Stage 04 concurrency and networking milestone builds a zero-dependency raw TCP chat server (usable from `nc` or `telnet`) with join/leave notices and **slow-client isolation** so a single stalled TCP consumer can never freeze the room.

![TCP Chat Hub with Slow-Client Isolation](../../images/diagram-go-tcp-chat-hub.svg)

## Problem Statement

Build a TCP chat server (`tcpchat`) using only Go's standard library:

- Accept many concurrent TCP clients on `:9000` (configurable via `-addr`).
- Prompt each client for a nickname (or assign a default from their remote address).
- Broadcast join notices, chat messages, and leave notices to all connected clients.
- **Critical resilience rule:** one slow or frozen client (for example, a client that stops reading from its socket) must **never** stall message delivery to healthy clients.
- Shut down gracefully on `SIGINT`/`SIGTERM` with zero leaked goroutines under `-race`.

## Why Naive Broadcast Freezes Everything

If your broadcast loop holds a mutex and writes directly to every `net.Conn`, a single slow client whose TCP receive window fills up blocks `conn.Write` — holding the mutex and freezing the entire server for everyone else.

Instead, give each client:
1. A **bounded outbound channel** (`out chan string`, e.g. capacity 32).
2. Its own **`writeLoop` goroutine** that drains `out` with a per-write deadline (`conn.SetWriteDeadline`).
3. A **single-owner `hub` goroutine** that owns the `clients` map (zero mutexes needed!) and performs a **non-blocking send** (`select { case c.out <- msg: default: evict(c) }`). If a slow client's buffer fills up, the hub evicts it immediately and keeps delivering to everyone else at full speed.

## Module Layout

```text
tcpchat/
├── go.mod
├── hub.go        Single-owner hub actor & per-client bounded outbound channels
├── main.go       TCP listener, client read/write loops, graceful shutdown
└── hub_test.go   Multi-client broadcast & slow-client eviction tests (-race)
```

```bash
mkdir tcpchat && cd tcpchat
go mod init example.com/tcpchat
```

## Step 1: Single-Owner Hub & Slow-Client Eviction (`hub.go`)

```go
package main

import (
	"bufio"
	"context"
	"fmt"
	"net"
	"strings"
	"sync"
	"time"
)

const (
	outQueueCap  = 32
	writeTimeout = 5 * time.Second
)

type client struct {
	name string
	conn net.Conn
	out  chan string
}

type Hub struct {
	join      chan *client
	leave     chan *client
	broadcast chan string
	done      chan struct{}
}

func NewHub() *Hub {
	return &Hub{
		join:      make(chan *client),
		leave:     make(chan *client),
		broadcast: make(chan string, 128),
		done:      make(chan struct{}),
	}
}

// Run processes membership and broadcasts sequentially on one goroutine.
// Because only Run touches the clients map, no mutex is needed.
func (h *Hub) Run(ctx context.Context) {
	defer close(h.done)
	clients := make(map[*client]struct{})

	evict := func(c *client, notice string) {
		if _, ok := clients[c]; !ok {
			return
		}
		delete(clients, c)
		close(c.out)
		_ = c.conn.Close()
		if notice != "" {
			for other := range clients {
				select {
				case other.out <- notice:
				default:
				}
			}
		}
	}

	fanOut := func(msg string) {
		var slow []*client
		for c := range clients {
			select {
			case c.out <- msg:
			default:
				// Client's outbound buffer is full: mark for eviction so healthy
				// peers never block waiting on this socket.
				slow = append(slow, c)
			}
		}
		for _, c := range slow {
			evict(c, fmt.Sprintf("* %s was disconnected (slow consumer)", c.name))
		}
	}

	for {
		select {
		case <-ctx.Done():
			for c := range clients {
				delete(clients, c)
				close(c.out)
				_ = c.conn.Close()
			}
			return

		case c := <-h.join:
			clients[c] = struct{}{}
			fanOut(fmt.Sprintf("* %s joined (%d online)", c.name, len(clients)))

		case c := <-h.leave:
			if _, ok := clients[c]; ok {
				evict(c, fmt.Sprintf("* %s left (%d online)", c.name, len(clients)-1))
			}

		case msg := <-h.broadcast:
			fanOut(msg)
		}
	}
}

func (h *Hub) ServeConn(ctx context.Context, conn net.Conn) {
	defer conn.Close()

	_ = conn.SetReadDeadline(time.Now().Add(30 * time.Second))
	_, _ = fmt.Fprint(conn, "Enter nickname: ")
	sc := bufio.NewScanner(conn)
	sc.Buffer(make([]byte, 0, 4096), 16*1024)

	name := conn.RemoteAddr().String()
	if sc.Scan() {
		if trimmed := strings.TrimSpace(sc.Text()); trimmed != "" {
			name = trimmed
		}
	}
	_ = conn.SetReadDeadline(time.Time{})

	c := &client{
		name: name,
		conn: conn,
		out:  make(chan string, outQueueCap),
	}

	select {
	case h.join <- c:
	case <-h.done:
		return
	case <-ctx.Done():
		return
	}
	defer func() {
		select {
		case h.leave <- c:
		case <-h.done:
		}
	}()

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		for msg := range c.out {
			_ = conn.SetWriteDeadline(time.Now().Add(writeTimeout))
			if _, err := fmt.Fprintln(conn, msg); err != nil {
				_ = conn.Close()
				return
			}
		}
	}()

ReadLoop:
	for sc.Scan() {
		text := strings.TrimSpace(sc.Text())
		if text == "" {
			continue
		}
		if text == "/quit" {
			break
		}
		line := fmt.Sprintf("[%s] %s", c.name, text)
		select {
		case h.broadcast <- line:
		case <-h.done:
			break ReadLoop
		case <-ctx.Done():
			break ReadLoop
		}
	}

	_ = conn.Close()
	select {
	case h.leave <- c:
	case <-h.done:
	}
	wg.Wait()
}
```

## Step 2: Listener & Graceful Shutdown (`main.go`)

```go
package main

import (
	"context"
	"errors"
	"flag"
	"log"
	"net"
	"os"
	"os/signal"
	"sync"
	"syscall"
)

func main() {
	addr := flag.String("addr", ":9000", "TCP listen address")
	flag.Parse()

	ln, err := net.Listen("tcp", *addr)
	if err != nil {
		log.Fatalf("listen %s: %v", *addr, err)
	}
	log.Printf("tcpchat listening on %s (connect with: nc localhost 9000)", ln.Addr())

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	hub := NewHub()
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		hub.Run(ctx)
	}()

	go func() {
		<-ctx.Done()
		_ = ln.Close()
	}()

	for {
		conn, err := ln.Accept()
		if err != nil {
			if errors.Is(err, net.ErrClosed) || ctx.Err() != nil {
				break
			}
			log.Printf("accept error: %v", err)
			continue
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			hub.ServeConn(ctx, conn)
		}()
	}

	wg.Wait()
	log.Println("tcpchat stopped cleanly")
}
```

## Step 3: Multi-Client & Slow-Consumer Isolation Test (`hub_test.go`)

```go
package main

import (
	"bufio"
	"context"
	"fmt"
	"net"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestBroadcastAndSlowClientIsolation(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	hub := NewHub()
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		hub.Run(ctx)
	}()

	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()

	go func() {
		for {
			conn, err := ln.Accept()
			if err != nil {
				return
			}
			wg.Add(1)
			go func() {
				defer wg.Done()
				hub.ServeConn(ctx, conn)
			}()
		}
	}()

	dial := func(nick string) (net.Conn, *bufio.Scanner) {
		c, err := net.Dial("tcp", ln.Addr().String())
		if err != nil {
			t.Fatalf("dial %s: %v", nick, err)
		}
		_, _ = fmt.Fprintln(c, nick)
		return c, bufio.NewScanner(c)
	}

	alice, aliceIn := dial("alice")
	defer alice.Close()
	bob, bobIn := dial("bob")
	defer bob.Close()

	// Slow client connects and sends its nickname, then NEVER reads from its socket.
	slow, _ := dial("sloth")
	defer slow.Close()

	// Give joins a moment to settle, then send a burst larger than outQueueCap.
	time.Sleep(50 * time.Millisecond)
	for i := range outQueueCap + 20 {
		_, _ = fmt.Fprintf(alice, "msg-%d\n", i)
	}

	// Bob must receive the final message quickly without being blocked by sloth.
	_ = bob.SetReadDeadline(time.Now().Add(2 * time.Second))
	want := fmt.Sprintf("[alice] msg-%d", outQueueCap+19)
	found := false
	for bobIn.Scan() {
		if strings.Contains(bobIn.Text(), want) {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("bob did not receive %q before deadline (err=%v)", want, bobIn.Err())
	}
	_ = aliceIn // keep scanner referenced

	cancel()
	_ = ln.Close()
	wg.Wait()
}
```

## Run and Test

Open two terminals and chat over raw TCP:

```bash
# Terminal 1: start the server
go run . -addr :9000

# Terminal 2 & Terminal 3: connect as clients
nc 127.0.0.1 9000
```

Run the race-checked test suite:

```bash
go test -race -v ./...
```

## Check Yourself

1. Why does the hub never need a `sync.Mutex` around the `clients` map?
2. What happens if `ServeConn` tries to send on `h.leave` after `ctx` has already cancelled and `hub.Run` has returned? (Trace how `<-h.done` prevents a permanent goroutine leak!)
3. Compare this raw TCP actor hub against the WebSocket hub in [WebSocket Chat](99u-websocket-chat.md): which one isolates slow consumers better, and how would you port this pattern to WebSockets?

## Stretch Extensions

- Add rooms (`/join #ops`) and private messages (`/dm bob hello`).
- Add a `/who` command that asks the hub for the current member list over a reply channel.
- Add rate limiting per client (e.g., max 5 messages/second) to stop chat floods.

## Related Chapters

- [Building TCP Servers and Clients](../12-socket-programming/03-building-tcp-servers-and-clients.md)
- [Pipelines, Select & Cancellation](../10-concurrency-ground-up/253-pipelines-select-cancel.md)
- [WebSocket Chat](99u-websocket-chat.md)
- [Next Milestone: URL Shortener API](99b-url-shortener-api.md)
