# Computational Thinking & Invariant-Driven Problem Solving

Writing correct algorithms in Blood is rarely about memorizing clever tricks—it is about identifying **what stays true at every step** (the invariant), choosing a representation that makes that invariant obvious, and letting `std.Tape` verify your intuition against a brute-force oracle.

## 1. Symmetry & Representation Invariants

Many digit and string puzzles become trivial once you pick the right representation. Checking whether a nonnegative integer is a base-10 palindrome without allocating a string works by maintaining an invariant between the remaining prefix `n` and the reversed suffix `rev`:

```blood
fn is_decimal_palindrome(input: u64) -> bool {
    if input != 0 && input % 10 == 0 {
        return false
    }
    let mut n = input
    let mut rev: u64 = 0
    while n > rev {
        rev = rev * 10 + (n % 10)
        n /= 10
    }
    n == rev || n == rev / 10
}

test "palindrome matches string reversal oracle" (seed: u64, mut random: std.Tape) {
    let x = random.pick(100_000)
    // Round-trip sanity on constructed palindromes:
    let mirrored = x * 100_000 + reverse_digits(x, 5)
    assert is_decimal_palindrome(mirrored)
}

fn reverse_digits(mut v: u64, width: u32) -> u64 {
    let mut out: u64 = 0
    for _ in 0..width {
        out = out * 10 + (v % 10)
        v /= 10
    }
    out
}
```

Stopping at `while n > rev` cuts the work in half and eliminates any risk of overflowing `rev` on 64-bit inputs.

## 2. Overlapping Subproblems & Memoization

Naive recursion recomputes the same subproblem exponentially many times (for example, counting distinct ways to climb $n$ stairs taking 1, 2, or 3 steps at a time). Before optimizing, write the tiny recursive version as a **specification oracle** for small $n$, then replace it with a bottom-up DP table or rolling window and verify equivalence:

```blood
fn ways_dp(n: u64) -> u64 {
    if n == 0 { return 1 }
    if n == 1 { return 1 }
    if n == 2 { return 2 }
    let mut a: u64 = 1
    let mut b: u64 = 1
    let mut c: u64 = 2
    for _ in 3..=n {
        let next = a + b + c
        a = b
        b = c
        c = next
    }
    c
}
```

Keeping only the last three states reduces memory from $O(n)$ to $O(1)$ while preserving the exact recurrence $f(k) = f(k-1) + f(k-2) + f(k-3)$.

## 3. Sliding-Window Invariants (Monotonic Queue)

When scanning a stream of sensor readings to report the maximum over every window of length $k$, recomputing the max from scratch takes $O(nk)$. Instead, maintain a **monotonic deque of indices** whose values are strictly decreasing:

- **Invariant 1 (Recency):** Any index older than `i - k + 1` is evicted from the front.
- **Invariant 2 (Dominance):** When a new value `xs[i]` arrives, any older element at the back with `xs[back] <= xs[i]` can *never* become the maximum of the current or any future window—evict it immediately.
- **Result:** Each index enters and leaves the deque at most once, guaranteeing $O(n)$ total time even if the maximum "vanishes" as the window slides past it.

## 4. Exact Counting vs. Seeded Simulation

Probability puzzles—such as estimating the chance of rolling two sixes in $k$ dice throws, or the probability that the last passenger on a full flight gets their assigned seat when the first passenger picks randomly—often fool human intuition.

In Blood, you can attack probabilistic problems from **both sides** in the same test file:

1. **Exact state-space counting (small $N$):** Enumerate all outcomes or compute exact rational/integer recurrences to discover the closed-form law (for the classic last-seat problem with $n \ge 2$ seats, symmetry forces the probability to exactly $1/2$ regardless of $n$).
2. **Deterministic Monte Carlo (`std.Tape`):** Run $10{,}000$ seeded trials with `std.Tape` to cross-check your exact formula. Because `std.Tape` is seeded, a mismatch reproduces identically every time you debug it.

## 5. Differential Testing: Oracle vs. Fast Path

Whenever you replace an obvious $O(n^2)$ or recursive algorithm with a clever $O(n)$ or $O(\log n)$ one, keep the simple version inside a `test` block and assert `fast(input) == slow_oracle(input)` over `std.Tape`. If an edge case breaks—empty input, single element, duplicate keys, or boundary overflow—Blood's shrinker hands you the smallest failing case automatically.
