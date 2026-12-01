---
title: Memory Layout and Representation
---

# Memory Layout and Representation

Understanding how `rustc` lays out structs, enums, and slices in memory lets you cut RAM usage by 2x–4x in hot data structures, avoid false sharing in concurrent code, and pass types safely across C FFI boundaries.

## Representation Attributes (`#[repr(...)]`)

| Attribute | Layout Guarantee | Primary Use |
|-----------|------------------|-------------|
| Default (`#[repr(Rust)]`) | Compiler may **reorder fields** freely to minimize padding | Almost all internal Rust structs and enums |
| `#[repr(C)]` | Fields stay in declaration order with C ABI alignment & padding | C FFI structs, hardware registers, wire formats |
| `#[repr(transparent)]` | Guaranteed identical ABI and memory layout to its single non-ZST field | Zero-cost newtypes across FFI (`struct Fd(i32)`) |
| `#[repr(u8)]` / `#[repr(i32)]` | Fixes an enum's discriminant integer width | FFI enums, binary protocol tags |
| `#[repr(align(64))]` | Raises minimum alignment (e.g., 64-byte CPU cache line) | Preventing false sharing between atomic counters |
| `#[repr(packed)]` | Removes all padding (alignment becomes 1) | Raw network/disk headers — **dangerous**: never take `&field` (unaligned UB); use `ptr::read_unaligned` |

## Field Reordering, Padding, and Alignment

Every type has a `size_of::<T>()` (always a multiple of `align_of::<T>()`) and an alignment requirement. With default `#[repr(Rust)]`, `rustc` automatically packs fields to eliminate wasted padding; with `#[repr(C)]`, field order matters dramatically:

```rust
use std::mem::{align_of, size_of};

#[repr(C)]
struct BadOrderC {
    a: u8,   // offset 0 (+ 7 bytes padding)
    b: u64,  // offset 8
    c: u8,   // offset 16 (+ 7 bytes trailing padding) -> total 24 bytes
}

#[repr(C)]
struct GoodOrderC {
    b: u64,  // offset 0
    a: u8,   // offset 8
    c: u8,   // offset 9 (+ 6 bytes trailing padding) -> total 16 bytes
}

struct DefaultRust {
    a: u8,
    b: u64,
    c: u8,
}

fn main() {
    assert_eq!(size_of::<BadOrderC>(), 24);
    assert_eq!(size_of::<GoodOrderC>(), 16);
    // Rust automatically reorders DefaultRust to 16 bytes!
    assert_eq!(size_of::<DefaultRust>(), 16);
    assert_eq!(align_of::<DefaultRust>(), 8);
}
```

## Niche Value Optimization

A **niche** is a bit pattern that is invalid for a type—for example, `0` for `NonZeroU64`, `NonNull<T>`, or `&T`, and `2..=255` for `bool`. Rust uses niches to store enum discriminants **for free** with zero extra bytes:

```rust
use std::mem::size_of;
use std::num::NonZeroU64;

fn main() {
    // Plain u64 has no niche: Option<u64> needs 16 bytes (8 value + 8 padded tag)
    assert_eq!(size_of::<Option<u64>>(), 16);

    // NonZeroU64 uses 0 as the None niche: Option<NonZeroU64> stays 8 bytes!
    assert_eq!(size_of::<Option<NonZeroU64>>(), 8);

    // References and Box<T> are non-null, so Option<&T> and Option<Box<T>> are pointer-sized!
    assert_eq!(size_of::<Option<Box<u64>>>(), size_of::<usize>());

    // Even nested enums reuse bool's 254 unused bit patterns:
    assert_eq!(size_of::<Option<Option<bool>>>(), 1);
}
```

## Fat Pointers and Zero-Sized Types (ZSTs)

- **Thin pointers** (`&T`, `Box<T>` for `T: Sized`) are 1 machine word (`8` bytes on 64-bit).
- **Fat pointers** are 2 machine words (`16` bytes on 64-bit):
  - `&[T]` / `&str` = `(data_ptr, len)`.
  - `&dyn Trait` / `Box<dyn Trait>` = `(data_ptr, vtable_ptr)`.
- **Zero-Sized Types (ZSTs)** like `()`, `PhantomData<T>`, or `struct Marker;` occupy **0 bytes** (`size_of::<()>() == 0`). `Vec<()>` never allocates on the heap; `HashSet<K>` is literally implemented as `HashMap<K, ()>` with zero value storage overhead!

## Inspecting Real Layouts with `rustc`

Use the `-Z print-type-sizes` flag on nightly to audit your largest structs and enums (especially oversized `enum` variants or huge `async` futures):

```bash
RUSTFLAGS="-Z print-type-sizes" cargo +nightly build --release
```

If one enum variant is 512 bytes while the others are 16 bytes, `Box` the large variant so every instance of the enum shrinks from 520 bytes to 24 bytes.
