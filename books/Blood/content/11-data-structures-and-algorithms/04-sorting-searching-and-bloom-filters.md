# Sorting, Binary Search & Bloom Filters

Binary search and probabilistic filters are workhorses of storage engines, caches, and networking stacks. Both benefit directly from Blood's `@budget` guards and seeded property testing.

## Overflow-Safe Binary Search (`lower_bound`)

Computing `mid = lo + (hi - lo) / 2` avoids integer overflow, and returning the first index where `items[i] >= target` handles both exact lookups and insertion points cleanly.

```blood
@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn lower_bound(items: view Vec<u64>, target: u64) -> u64 {
    let lo: u64 = 0;
    let hi = items.len();
    while lo < hi {
        let mid = lo + (hi - lo) / 2;
        if items.get(mid) < target {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    lo
}
```

## In-Place Quicksort with Partitioning

In-place sorting mutates a `Vec<u64>` directly via `mut` with zero auxiliary array allocations:

```blood
pub fn sort_u64(mut xs: Vec<u64>) {
    if xs.len() <= 1 {
        return;
    }
    qsort(mut xs, 0, xs.len() - 1);
}

fn qsort(mut xs: Vec<u64>, lo: u64, hi: u64) {
    if lo >= hi {
        return;
    }
    let pivot = xs.get(hi);
    let i = lo;
    let j = lo;
    while j < hi {
        if xs.get(j) <= pivot {
            xs.swap(i, j);
            i += 1;
        }
        j += 1;
    }
    xs.swap(i, hi);
    if i > 0 {
        qsort(mut xs, lo, i - 1);
    }
    qsort(mut xs, i + 1, hi);
}
```

## Bitset Bloom Filter

A Bloom filter answers "is this key definitely absent, or probably present?" in $O(k)$ time using a compact bit array (`Vec<u64>`). It guarantees **zero false negatives**—a property you can enforce directly with `std.Tape`.

```blood
pub struct BloomFilter {
    words: Vec<u64>,
    bit_count: u64,
    hashes: u64,
}

pub fn new_bloom(bit_count: u64, hashes: u64) -> BloomFilter {
    let word_count = (bit_count + 63) / 64;
    let words = Vec.with_capacity(word_count);
    let i: u64 = 0;
    while i < word_count {
        words.push(0);
        i += 1;
    }
    BloomFilter { words, bit_count, hashes }
}

fn mix64(mut x: u64) -> u64 {
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9;
    x = (x ^ (x >> 27)) * 0x94d049bb133111eb;
    x ^ (x >> 31)
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn bloom_insert(mut bf: BloomFilter, key: u64) {
    let h1 = mix64(key);
    let h2 = mix64(key ^ 0x9e3779b97f4a7c15);
    let k: u64 = 0;
    while k < bf.hashes {
        let bit = (h1 + k * h2) % bf.bit_count;
        let word_idx = bit / 64;
        let mask: u64 = 1 << (bit % 64);
        bf.words.set(word_idx, bf.words.get(word_idx) | mask);
        k += 1;
    }
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn bloom_might_contain(bf: view BloomFilter, key: u64) -> bool {
    let h1 = mix64(key);
    let h2 = mix64(key ^ 0x9e3779b97f4a7c15);
    let k: u64 = 0;
    while k < bf.hashes {
        let bit = (h1 + k * h2) % bf.bit_count;
        let word_idx = bit / 64;
        let mask: u64 = 1 << (bit % 64);
        if (bf.words.get(word_idx) & mask) == 0 {
            return false;
        }
        k += 1;
    }
    true
}
```

> [!NOTE]
> For string or byte-slice keys, hash them with BLAKE3 in `std.hash` to derive `(h1, h2)`. Keep in mind that `std.hash` / `std.crypto` are unaudited in pre-alpha `v0.0.25`, which is fine for non-cryptographic Bloom filters and hash tables.

## Property Tests: No False Negatives & Sorted `lower_bound`

```blood
@test
fn bloom_never_has_false_negatives(seed: u64, mut random: std.Tape) {
    let bf = new_bloom(1024, 4);
    let inserted = Vec.new<u64>();
    let i: u64 = 0;
    while i < 80 {
        let k = random.u64_range(0, 1_000_000);
        bloom_insert(mut bf, k);
        inserted.push(k);
        i += 1;
    }
    for k in inserted {
        std.assert(bloom_might_contain(bf, k));
    }
}

@test
fn sort_and_lower_bound_agree(seed: u64, mut random: std.Tape) {
    let xs = Vec.new<u64>();
    let i: u64 = 0;
    let n = random.u64_range(1, 50);
    while i < n {
        xs.push(random.u64_range(0, 500));
        i += 1;
    }
    sort_u64(mut xs);
    let target = xs.get(n / 2);
    let pos = lower_bound(xs, target);
    std.assert_eq(xs.get(pos), target);
}
```

## Further Practice

Compare the Bloom filter with [an exact window of recent IDs](07-exact-duplicate-window.md). First learn how to [compare IDs across wraparound](06-wrapping-sequence-numbers.md).
