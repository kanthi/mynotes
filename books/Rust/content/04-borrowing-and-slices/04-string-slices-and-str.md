---
title: String Slices and &str
---

# String Slices and &str
A string slice (`&str`) borrows a contiguous range of valid UTF-8. It can borrow from a `String`, a string literal or another slice.

```rust
fn main() {
    let s = String::from("Hello Rust");

    let first_word = &s[0..5];
    let second_word = &s[6..10];

    println!("First: {}, Second: {}", first_word, second_word);
}
```

## `String` vs `&str`

- `String`: Owned, heap-allocated, resizable buffer.
- `&str`: An immutable view into string data located on the heap, stack, or embedded in the read-only data segment of the binary (string literals).

## Check a byte offset before slicing

The ASCII example hides a detail. Rust indexes string ranges in bytes. A position can lie inside the allocation but split a Unicode scalar value. Use `get` for a range that might be invalid.

```rust
fn main() {
    let name = "café";
    assert_eq!(name.len(), 5);
    assert_eq!(name.get(..3), Some("caf"));
    assert_eq!(name.get(..4), None);
    assert_eq!(name.get(..5), Some("café"));
    assert_eq!(name.get(3..), Some("é"));
}
```

The final letter occupies bytes 3 and 4. A slice ending at byte 4 excludes its second byte. Direct indexing with `&name[..4]` would panic. Returning `None` lets the caller reject the range or choose an earlier boundary. Compare this with [slicing an array](05-slice-types-and-range-syntax.md), where positions count elements.
