# Arena-Backed Trees, Heaps & Prefix Tries

Pointer-heavy trees (`Node* left, right`) scatter nodes across the heap, hurt CPU cache locality, and complicate ownership. In Blood, the idiomatic pattern is **contiguous index-backed storage**—either inside a flat `Vec<Node>` or inside a scoped `provide { std.mem.Arena }`—paired with zero-copy `view str` keys.

![Arena-Backed Trie and Bulk Scope Reclamation](../../images/diagram-dsa-arena-trie.svg)

## Binary Min-Heap for Priority Scheduling

A binary min-heap maps parent and child indices directly onto a contiguous `Vec<T>` (`left = 2*i + 1`, `right = 2*i + 2`, `parent = (i - 1) / 2`), giving $O(\log n)$ `push` and `pop` with tight cache locality.

```blood
pub struct MinHeap {
    data: Vec<u64>,
}

pub fn new_heap() -> MinHeap {
    MinHeap { data: Vec.new<u64>() }
}

pub fn heap_push(mut h: MinHeap, val: u64) {
    h.data.push(val);
    let idx = h.data.len() - 1;
    while idx > 0 {
        let parent = (idx - 1) / 2;
        if h.data.get(idx) < h.data.get(parent) {
            h.data.swap(idx, parent);
            idx = parent;
        } else {
            break;
        }
    }
}

pub fn heap_pop(mut h: MinHeap) -> Option<u64> {
    if h.data.is_empty() {
        return Option.None;
    }
    let last = h.data.len() - 1;
    h.data.swap(0, last);
    let min_val = h.data.pop();

    let idx: u64 = 0;
    let n = h.data.len();
    while true {
        let left = 2 * idx + 1;
        let right = 2 * idx + 2;
        let smallest = idx;
        if left < n && h.data.get(left) < h.data.get(smallest) {
            smallest = left;
        }
        if right < n && h.data.get(right) < h.data.get(smallest) {
            smallest = right;
        }
        if smallest == idx {
            break;
        }
        h.data.swap(idx, smallest);
        idx = smallest;
    }
    min_val
}
```

## Flat-Slab Prefix Trie for Autocomplete & Routing

A prefix trie backed by a `Vec<TrieNode>` avoids recursive heap pointers completely. Each node stores a small edge list (`(u8, u64)`) pointing to child node indices in the same slab. Wrapping construction in `provide { std.mem.Arena }` reclaims all scratch memory in $O(1)$ when the request finishes.

```blood
pub struct Edge {
    pub byte: u8,
    pub next: u64,
}

pub struct TrieNode {
    pub edges: Vec<Edge>,
    pub terminal_id: Option<u64>,
}

pub struct PrefixTrie {
    nodes: Vec<TrieNode>,
}

pub fn new_trie() -> PrefixTrie {
    let nodes = Vec.new<TrieNode>();
    nodes.push(TrieNode { edges: Vec.new<Edge>(), terminal_id: Option.None });
    PrefixTrie { nodes }
}

pub fn trie_insert(mut t: PrefixTrie, word: view str, id: u64) {
    let cur: u64 = 0;
    for b in std.text.bytes(word) {
        let found = Option.None<u64>;
        for e in t.nodes.get_view(cur).edges {
            if e.byte == b {
                found = Option.Some(e.next);
                break;
            }
        }
        match found {
            Option.Some(next_idx) => cur = next_idx,
            Option.None => {
                let next_idx = t.nodes.len();
                t.nodes.push(TrieNode { edges: Vec.new<Edge>(), terminal_id: Option.None });
                t.nodes.get_mut(cur).edges.push(Edge { byte: b, next: next_idx });
                cur = next_idx;
            }
        }
    }
    t.nodes.get_mut(cur).terminal_id = Option.Some(id);
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn trie_lookup(t: view PrefixTrie, word: view str) -> Option<u64> {
    let cur: u64 = 0;
    for b in std.text.bytes(word) {
        let next = Option.None<u64>;
        for e in t.nodes.get_view(cur).edges {
            if e.byte == b {
                next = Option.Some(e.next);
                break;
            }
        }
        match next {
            Option.Some(idx) => cur = idx,
            Option.None => return Option.None,
        }
    }
    t.nodes.get_view(cur).terminal_id
}
```

## Testing Heap Order & Trie Prefix Lookup

```blood
@test
fn heap_sorts_arbitrary_inputs(seed: u64, mut random: std.Tape) {
    let h = new_heap();
    let n = random.u64_range(0, 64);
    let i: u64 = 0;
    while i < n {
        heap_push(mut h, random.u64_range(0, 10000));
        i += 1;
    }

    let prev: u64 = 0;
    while true {
        match heap_pop(mut h) {
            Option.Some(v) => {
                std.assert(v >= prev);
                prev = v;
            }
            Option.None => break,
        }
    }
}

@test
fn arena_scoped_trie_lookup() {
    let result = provide { std.mem.Arena } {
        let t = new_trie();
        trie_insert(mut t, "blood", 1);
        trie_insert(mut t, "bloom", 2);
        (trie_lookup(t, "blood"), trie_lookup(t, "bloo"))
    };
    std.assert_eq(result.0, Option.Some(1));
    std.assert_eq(result.1, Option.None);
}
```
