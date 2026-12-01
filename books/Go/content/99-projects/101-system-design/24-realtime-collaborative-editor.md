---
title: 'Design Lab: Real-Time Collaborative Document Editor (CRDT / OT)'
---

# Design Lab: Real-Time Collaborative Document Editor (CRDT / OT)

Build the collaborative text-sync engine behind tools like Google Docs, Notion, or Figma. The hard problem is **concurrent editing without locks**: Alice and Bob both type at character index 5 while disconnected on airplane Wi-Fi, then reconnect and receive each other's operations in opposite orders. Both replicas must converge to the **exact same document string** automatically.

![Real-time collaborative document editor architecture using RGA sequence CRDTs, Lamport logical clocks, WebSocket room hub, Redis Pub/Sub broadcast, append-only op log, and periodic snapshot compaction](../../../images/diagram-go-crdt-collab-editor.svg)

## Core theory: Operational Transformation (OT) vs. CRDTs

| Dimension | Operational Transformation (OT) | Sequence CRDT (RGA / YATA / LSEQ) |
|-----------|---------------------------------|-----------------------------------|
| **How conflicts resolve** | Central server transforms incoming character indexes against concurrent edits | Every character gets an immutable globally unique ID; operations commute mathematically |
| **Offline & P2P support** | Hard (requires central serialization order) | Native (replicas merge in any order) |
| **Memory overhead** | Low (plain string + op history) | Higher (per-character ID + delete tombstones until compacted) |
| **Convergence guarantee** | Subtle transformation matrices (easy to get wrong) | **Strong Eventual Consistency**: Commutative + Associative + Idempotent |

### How an RGA (Replicated Growable Array) CRDT works

Instead of inserting at fragile integer indexes ("insert `'X'` at index 5"), every character node carries a globally unique **Lamport ID `(Clock uint64, ReplicaID string)`** and references the `AfterID` of the node immediately to its left:
- **Concurrent inserts after the same anchor**: Sort siblings deterministically by `(Clock DESC, ReplicaID DESC)`. Because every replica uses the exact same total order, Alice and Bob place concurrent characters in the exact same sequence regardless of message arrival order!
- **Deletes**: Never remove a node from the linked structure (another offline peer might still insert *after* it!). Instead, set `Deleted = true` (a **tombstone**) and skip tombstones when rendering the visible document.

## Complete runnable Go example: RGA Sequence CRDT convergence test

Save as `main.go` and run `go run .` to simulate Alice and Bob concurrently editing the same document offline, exchanging operations in **reverse and duplicated order**, and proving bit-identical convergence:

```go
package main

import "fmt"

type OpID struct {
	Clock     uint64
	ReplicaID string
}

func (a OpID) Greater(b OpID) bool {
	if a.Clock != b.Clock {
		return a.Clock > b.Clock
	}
	return a.ReplicaID > b.ReplicaID
}

type Node struct {
	ID      OpID
	AfterID OpID // Zero OpID means head of document
	Char    rune
	Deleted bool
}

type RGADoc struct {
	ReplicaID string
	Clock     uint64
	nodes     []*Node // Ordered sequence including tombstones
	index     map[OpID]*Node
}

func NewRGADoc(replicaID string) *RGADoc {
	return &RGADoc{
		ReplicaID: replicaID,
		index:     make(map[OpID]*Node),
	}
}

func (d *RGADoc) LocalInsert(after OpID, ch rune) Node {
	d.Clock++
	op := Node{ID: OpID{Clock: d.Clock, ReplicaID: d.ReplicaID}, AfterID: after, Char: ch}
	d.ApplyInsert(op)
	return op
}

func (d *RGADoc) ApplyInsert(op Node) {
	// Idempotency: ignore duplicate deliveries cleanly.
	if _, exists := d.index[op.ID]; exists {
		return
	}
	if op.ID.Clock > d.Clock {
		d.Clock = op.ID.Clock
	}

	// Find insertion point right after AfterID.
	pos := 0
	if op.AfterID != (OpID{}) {
		for i, n := range d.nodes {
			if n.ID == op.AfterID {
				pos = i + 1
				break
			}
		}
	}
	// Skip over any concurrent sibling with a greater OpID (deterministic total order).
	for pos < len(d.nodes) && d.nodes[pos].ID.Greater(op.ID) {
		pos++
	}

	node := op
	d.nodes = append(d.nodes, nil)
	copy(d.nodes[pos+1:], d.nodes[pos:])
	d.nodes[pos] = &node
	d.index[node.ID] = &node
}

func (d *RGADoc) ApplyDelete(target OpID) {
	if n, ok := d.index[target]; ok {
		n.Deleted = true
	}
}

func (d *RGADoc) Text() string {
	out := make([]rune, 0, len(d.nodes))
	for _, n := range d.nodes {
		if !n.Deleted {
			out = append(out, n.Char)
		}
	}
	return string(out)
}

func main() {
	alice := NewRGADoc("alice")
	bob := NewRGADoc("bob")

	// Initial shared text: "Go"
	opG := alice.LocalInsert(OpID{}, 'G')
	opO := alice.LocalInsert(opG.ID, 'o')
	bob.ApplyInsert(opG)
	bob.ApplyInsert(opO)

	// Offline concurrent edits after 'o': Alice types "!", Bob types "?"
	aBang := alice.LocalInsert(opO.ID, '!')
	bQues := bob.LocalInsert(opO.ID, '?')

	// Exchange ops in opposite orders + duplicate delivery of aBang
	alice.ApplyInsert(bQues)
	bob.ApplyInsert(aBang)
	bob.ApplyInsert(aBang) // Duplicate retry

	fmt.Printf("Alice doc: %q\n", alice.Text())
	fmt.Printf("Bob   doc: %q\n", bob.Text())
	fmt.Printf("Converged identically: %v\n", alice.Text() == bob.Text())
}
```

**Expected output:**

```text
Alice doc: "Go?!"
Bob   doc: "Go?!"
Converged identically: true
```

## Scaling, snapshots, and acceptance drills

- **Snapshotting & tombstone GC**: Persist every operation to an append-only log (`document_ops(doc_id, server_seq)`), and compact every 1,000 ops into a binary snapshot in S3 so new joiners load in 1 round trip instead of replaying 500,000 keystrokes.
- **Ephemeral presence**: Broadcast cursor positions and user selections over Redis Pub/Sub only—never persist cursor movements to PostgreSQL.
- **Drills**: Fuzz 5 replicas generating 1,000 random inserts/deletes delivered in shuffled, duplicated orders and assert all 5 replicas produce the identical `Text()` string.

## Reference materials

- [CRDT.tech — Conflict-Free Replicated Data Types Overview & Papers](https://crdt.tech/)
- [Shapiro et al. — Conflict-Free Replicated Data Types (INRIA)](https://inria.hal.science/inria-00609399v1/document)
- [WebSocket chat and multi-instance extension](../99u-websocket-chat.md)
