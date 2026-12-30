---
title: Slice Types and Range Syntax
---

# Slice Types and Range Syntax
Slices generalize beyond strings to any contiguous sequence, such as arrays and vectors.

```rust
fn main() {
    let numbers = [10, 20, 30, 40, 50];

    let slice: &[i32] = &numbers[1..4]; // Elements 20, 30, 40
    println!("Slice: {:?}", slice);

    // Range variations:
    let start_to_two = &numbers[..2];
    let three_to_end = &numbers[3..];
    let all = &numbers[..];

    println!("Start: {:?}, End: {:?}, All: {:?}", start_to_two, three_to_end, all);
}
```

## Borrow two disjoint regions

A common task is to update the right half using the left half as input. Calling `split_at_mut` gives Rust evidence that the two mutable slices cannot overlap.

```rust
fn main() {
    let mut readings = [2, 4, 10, 20];
    let (left, right) = readings.split_at_mut(2);
    for (source, target) in left.iter().zip(right.iter_mut()) {
        *target += *source;
    }
    assert_eq!(readings, [2, 4, 12, 24]);
    assert!(readings.split_at_mut_checked(5).is_none());
}
```

Splitting at zero produces an empty left side. Splitting at the length produces an empty right side. A larger offset panics with `split_at_mut`, so use the checked form for positions supplied by a caller. The final assertion needs Rust 1.80 or later.

Try five readings with the same split point. The right slice now has three elements. The loop visits only two pairs because `zip` ends when either iterator is exhausted. Decide whether leaving the unmatched element unchanged is acceptable before using this pattern in a transform.
