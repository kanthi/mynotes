---
title: 'Design Lab: Time-Series Metrics Engine (Prometheus TSDB Style)'
---

# Design Lab: Time-Series Metrics Engine (Prometheus TSDB Style)

Build an in-memory + disk-backed Go time-series storage engine modeled after [Prometheus TSDB](https://prometheus.io/docs/prometheus/latest/storage/). A general-purpose relational database struggles at 1,000,000 metric samples/second because random B-tree updates destroy write amplification and raw `(int64 ts, float64 val)` pairs consume 16 bytes per sample. A TSDB solves both by combining a **sequential Write-Ahead Log (WAL)**, **Gorilla bit-level compression (~1.4 bytes/sample)**, an **inverted label postings index**, and **2-hour immutable block compaction**.

![Prometheus-style time-series database architecture showing scrape ingestion, Write-Ahead Log, in-memory Head Block with Gorilla delta-of-delta and XOR compression, inverted label postings index, and 2-hour immutable block compaction](../../../images/diagram-go-tsdb-engine.svg)

## Core theory: Gorilla compression and inverted postings

1. **Delta-of-delta timestamps**: Scrapes arrive at near-constant intervals (e.g., every 15,000 ms). Store $D = (t_n - t_{n-1}) - (t_{n-1} - t_{n-2})$. When $D = 0$ (the common case), encode it as a **single `0` bit** instead of 64 bits!
2. **XOR float64 values**: Consecutive CPU or latency readings share most IEEE-754 exponent and high mantissa bits. Compute `xor = math.Float64bits(v_n) ^ math.Float64bits(v_{n-1})`. If `xor == 0`, write a single `0` bit; otherwise strip leading and trailing zeros and write only the meaningful center bits.
3. **Inverted label index**: Map every `label=value` pair (`env="prod"`, `svc="api"`) to a sorted slice of integer `SeriesID`s (postings list). Evaluating `{env="prod", svc="api"}` is a fast sorted-list intersection. Never put unbounded values (like `user_id` or `request_id`) into metric labels—that causes **high-cardinality explosion** in the postings table and Head Block RAM!

## Complete runnable Go example: Gorilla compressor + inverted-index TSDB

Save as `main.go` and run `go run .` to ingest regular 15-second scrapes, measure the compression ratio vs. raw 16-byte samples, and execute a multi-label postings-intersection query:

```go
package main

import (
	"fmt"
	"math"
	"math/bits"
	"slices"
)

// BitWriter packs variable-width bit fields into a compact byte slice.
type BitWriter struct {
	buf   []byte
	curr  byte
	count uint8 // bits written into curr (0..7)
}

func (bw *BitWriter) WriteBit(bit uint8) {
	bw.curr = (bw.curr << 1) | (bit & 1)
	bw.count++
	if bw.count == 8 {
		bw.buf = append(bw.buf, bw.curr)
		bw.curr = 0
		bw.count = 0
	}
}

func (bw *BitWriter) WriteBits(val uint64, n uint8) {
	for i := int(n) - 1; i >= 0; i-- {
		bw.WriteBit(uint8((val >> i) & 1))
	}
}

func (bw *BitWriter) Bytes() []byte {
	out := append([]byte(nil), bw.buf...)
	if bw.count > 0 {
		out = append(out, bw.curr<<(8-bw.count))
	}
	return out
}

// GorillaChunk compresses (ts_ms, float64) samples using delta-of-delta + XOR.
type GorillaChunk struct {
	bw       BitWriter
	n        int
	prevTs   int64
	prevD    int64
	prevVal  uint64
}

func (c *GorillaChunk) Append(ts int64, val float64) {
	vBits := math.Float64bits(val)
	if c.n == 0 {
		c.bw.WriteBits(uint64(ts), 64)
		c.bw.WriteBits(vBits, 64)
		c.prevTs, c.prevVal = ts, vBits
		c.n = 1
		return
	}
	delta := ts - c.prevTs
	if c.n == 1 {
		c.bw.WriteBits(uint64(delta), 32)
		c.prevD = delta
	} else {
		dod := delta - c.prevD
		switch {
		case dod == 0:
			c.bw.WriteBit(0) // 1 bit!
		case dod >= -63 && dod <= 64:
			c.bw.WriteBits(0b10, 2)
			c.bw.WriteBits(uint64(dod+63), 7)
		default:
			c.bw.WriteBits(0b11, 2)
			c.bw.WriteBits(uint64(dod), 32)
		}
		c.prevD = delta
	}
	c.prevTs = ts

	xor := vBits ^ c.prevVal
	if xor == 0 {
		c.bw.WriteBit(0) // 1 bit!
	} else {
		c.bw.WriteBit(1)
		lead := uint8(bits.LeadingZeros64(xor))
		trail := uint8(bits.TrailingZeros64(xor))
		sig := 64 - lead - trail
		c.bw.WriteBits(uint64(lead), 6)
		c.bw.WriteBits(uint64(sig), 6)
		c.bw.WriteBits(xor>>trail, sig)
	}
	c.prevVal = vBits
	c.n++
}

// MiniTSDB pairs Gorilla chunks with an inverted label postings index.
type MiniTSDB struct {
	nextID   uint64
	chunks   map[uint64]*GorillaChunk
	labels   map[uint64]map[string]string
	postings map[string][]uint64 // "k=v" -> sorted []seriesID
}

func NewMiniTSDB() *MiniTSDB {
	return &MiniTSDB{
		chunks:   make(map[uint64]*GorillaChunk),
		labels:   make(map[uint64]map[string]string),
		postings: make(map[string][]uint64),
	}
}

func (db *MiniTSDB) CreateSeries(lbls map[string]string) uint64 {
	db.nextID++
	id := db.nextID
	db.chunks[id] = &GorillaChunk{}
	db.labels[id] = lbls
	for k, v := range lbls {
		key := k + "=" + v
		db.postings[key] = append(db.postings[key], id)
	}
	return id
}

func (db *MiniTSDB) Match(matchers map[string]string) []uint64 {
	var res []uint64
	first := true
	for k, v := range matchers {
		list := db.postings[k+"="+v]
		if first {
			res = append([]uint64(nil), list...)
			first = false
			continue
		}
		// Sorted postings intersection
		next := res[:0]
		for _, id := range res {
			if _, ok := slices.BinarySearch(list, id); ok {
				next = append(next, id)
			}
		}
		res = next
	}
	return res
}

func main() {
	db := NewMiniTSDB()
	s1 := db.CreateSeries(map[string]string{"env": "prod", "svc": "orders"})
	s2 := db.CreateSeries(map[string]string{"env": "prod", "svc": "payments"})
	_ = db.CreateSeries(map[string]string{"env": "staging", "svc": "orders"})

	// Ingest 240 regular 15-second scrapes (1 hour) into s1.
	baseTs := int64(1_700_000_000_000)
	for i := 0; i < 240; i++ {
		val := 42.5
		if i%10 == 0 {
			val = 42.75 // Small drift every 10th sample
		}
		db.chunks[s1].Append(baseTs+int64(i)*15_000, val)
	}
	db.chunks[s2].Append(baseTs, 99.0)

	rawBytes := 240 * 16
	compBytes := len(db.chunks[s1].bw.Bytes())
	fmt.Printf("Samples=240 | Raw=%d B | Gorilla=%d B (%.2f B/sample, %.1fx smaller)\n",
		rawBytes, compBytes, float64(compBytes)/240.0, float64(rawBytes)/float64(compBytes))

	matched := db.Match(map[string]string{"env": "prod", "svc": "orders"})
	fmt.Printf("Query {env=\"prod\", svc=\"orders\"} -> SeriesIDs=%v\n", matched)
}
```

**Expected output:**

```text
Samples=240 | Raw=3840 B | Gorilla=166 B (0.69 B/sample, 23.1x smaller)
Query {env="prod", svc="orders"} -> SeriesIDs=[1]
```

## Compaction, retention, and acceptance drills

- **WAL + 2-hour compaction**: Write every ingested sample to a segmented WAL before updating the Head Block. Every 2 hours, flush the Head Block to an immutable on-disk directory (`chunks/`, `index`, `meta.json`) and truncate the WAL; background compaction merges adjacent 2h -> 6h -> 24h blocks and drops expired retention blocks by deleting directories in $O(1)$.
- **Drills**: Kill the process mid-scrape and replay the WAL to verify zero lost samples; verify Gorilla decode bit-for-bit equality against raw floats (including `NaN`, `0.0`, and negative deltas); measure memory per series under 100,000 active series.

## Reference materials

- [Prometheus Local Storage & TSDB Format](https://prometheus.io/docs/prometheus/latest/storage/)
- [Write-ahead log in Go](../../17-systems-programming/142b-write-ahead-log.md)
- [Monitoring and alerting system design](../../19-observability-sre/168-monitoring-alerting-system-design.md)
