---
title: Intro
---

# Data Structures & Algorithms in Blood

Classic data structures take on a sharper edge in Blood because you control memory layout, allocation budgets, and ownership explicitly—without fighting lifetime annotations. Contiguous `Vec<T>` slabs, `std.mem.Arena` bump scopes, `view` borrows, and `@budget(max_heap_allocs: 0)` let you build cache-friendly structures and prove their invariants with seeded property tests.

## Chapters in This Part

1. [Stacks, Queues & Zero-Alloc Ring Buffers](01-stacks-queues-and-ring-buffers.md) — Fixed-capacity circular queues, `get_view` peeking, `@budget` guards, and property-tested FIFO invariants.
2. [Arena-Backed Trees, Heaps & Prefix Tries](02-trees-heaps-and-tries.md) — Contiguous index-based trees inside `std.mem.Arena`, binary min-heaps, and zero-copy `view str` tries.
3. [Graphs, Shortest Paths & Topological Sort](03-graphs-shortest-paths-and-toposort.md) — Compact adjacency lists, BFS/DFS, Dijkstra's algorithm, and Kahn's topological sort (the same ordering Blood uses to wire `layer` graphs).
4. [Sorting, Binary Search & Bloom Filters](04-sorting-searching-and-bloom-filters.md) — Partitioning, binary search bounds, and bitset Bloom filters backed by `std.hash` with seeded false-positive verification.
