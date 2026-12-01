---
title: Move Semantics Explained
---

# Move Semantics Explained

In Rust, **moves are the default**. Whenever you assign a non-`Copy` value to another variable, pass it to a function by value, or return it from a function, Rust performs a **shallow bitwise copy** of the stack representation (`memcpy` of the struct's bytes) and marks the source binding as **uninitialized** at compile time.

## Why Moves Are Cheap

Moving a `Vec<u8>` containing 100 MB of image data does **not** copy 100 MB. It copies only the 24-byte stack header `(ptr, len, capacity)`—and LLVM usually optimizes even that copy away via register allocation or Return Value Optimization (RVO):

```rust
fn consume_buffer(buf: Vec<u8>) -> usize {
    buf.len()
} // `buf` is dropped here, freeing the 100 MB heap allocation

fn main() {
    let image = vec![0u8; 1024 * 1024]; // 1 MiB on the heap
    let size = consume_buffer(image);   // 24-byte move; zero heap copy!
    assert_eq!(size, 1024 * 1024);
    // `image` cannot be used here — ownership moved into `consume_buffer`.
}
```

## Partial Moves Out of Structs

Rust tracks initialization **per field**! You can move one field out of a struct while continuing to use its remaining fields—though you can no longer use the struct as a whole until the moved field is replaced:

```rust
struct User {
    id: u64,
    email: String,
    bio: String,
}

fn main() {
    let mut user = User {
        id: 7,
        email: String::from("ada@example.com"),
        bio: String::from("Systems engineer"),
    };

    // Partial move: `email` moves out; `id` and `bio` remain valid!
    let email = user.email;
    println!("Moved email={email}, still have id={} and bio={}", user.id, user.bio);

    // Re-initializing `user.email` restores the struct to fully initialized!
    user.email = String::from("ada@rust-lang.org");
    println!("Restored full user: {} <{}>", user.id, user.email);
}
```

### Partial Moves and `Drop`

If a struct implements `Drop`, Rust **forbids partial moves** out of its fields, because `Drop::drop(&mut self)` expects every field of `self` to still be initialized when the struct is destroyed.

## Moving Out of `&mut T`: `mem::take` and `mem::replace`

You cannot move a field directly out of a `&mut T` reference, because leaving behind uninitialized memory behind a mutable reference would cause UB if a panic unwound before you wrote a new value back.

The standard library solves this cleanly with **`std::mem::replace`** and **`std::mem::take`** (which swaps in `T::default()`):

```rust
use std::mem;

enum ConnectionState {
    Open { buffer: String },
    Closed,
}

impl ConnectionState {
    fn close_and_take_buffer(&mut self) -> Option<String> {
        // Atomically replace `*self` with `Closed`, taking ownership of the old variant
        match mem::replace(self, ConnectionState::Closed) {
            ConnectionState::Open { buffer } => Some(buffer),
            ConnectionState::Closed => None,
        }
    }
}

fn main() {
    let mut state = ConnectionState::Open {
        buffer: String::from("pending payload"),
    };
    assert_eq!(state.close_and_take_buffer().as_deref(), Some("pending payload"));
    assert_eq!(state.close_and_take_buffer(), None);
}
```

## Conditional Moves and Drop Flags

What if a value is moved only inside an `if` branch?

```rust
fn conditional_move(flag: bool) {
    let s = String::from("maybe moved");
    if flag {
        drop(s); // moved on this branch only
    }
    // At function exit, rustc uses a 1-byte stack "drop flag" to know whether
    // `s` still needs to be dropped (only when `flag == false`).
}
```

Rust inserts a tiny local boolean drop flag on the stack only when static control-flow analysis cannot prove whether a value was moved. In the common unconditional case, there is zero drop-flag overhead.
