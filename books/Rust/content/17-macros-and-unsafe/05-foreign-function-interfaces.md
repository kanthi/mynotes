---
title: Foreign Function Interfaces (FFI)
---

# Foreign Function Interfaces (FFI)

Rust has **zero-overhead C ABI interoperability**: calling a C function from Rust compiles to a single `call` instruction with no runtime marshaling, and Rust libraries can export C-compatible APIs callable from C, C++, Python (`ctypes`/`PyO3`), Go (`cgo`), or Swift.

## Calling C from Rust (Rust 2024 Edition Syntax)

In **Rust 2024 edition**, `extern` blocks must be declared `unsafe extern "C"` because the compiler cannot verify that the foreign symbol's actual C signature matches your Rust declaration:

```rust
use std::ffi::{CStr, CString, c_char, c_int};

unsafe extern "C" {
    // Calling strlen requires a valid NUL-terminated pointer
    fn strlen(s: *const c_char) -> usize;

    // `safe fn` can mark pure C functions with no preconditions (Rust 2024)
    safe fn abs(x: c_int) -> c_int;
}

fn c_strlen(input: &str) -> Result<usize, std::ffi::NulError> {
    let c_str = CString::new(input)?; // Rejects interior NUL bytes and appends '\0'
    // SAFETY: `c_str.as_ptr()` is non-null and NUL-terminated for the duration of the call.
    Ok(unsafe { strlen(c_str.as_ptr()) })
}

fn main() {
    assert_eq!(abs(-42), 42);
    assert_eq!(c_strlen("hello ffi").unwrap(), 9);
}
```

### String Bridging Rules

- **Rust -> C:** Use `std::ffi::CString` (owned, NUL-terminated, no interior `\0`) and pass `.as_ptr()`. Never pass `str::as_ptr()` directly to C—Rust strings are **not** NUL-terminated!
- **C -> Rust:** Wrap a non-null NUL-terminated `*const c_char` with `unsafe { CStr::from_ptr(ptr) }` and convert via `.to_str()` (strict UTF-8) or `.to_string_lossy()`.

## Exposing Rust to C

To export a Rust function to C callers:

1. Mark it `#[unsafe(no_mangle)]` (Rust 2024 syntax) so `rustc` preserves the exact symbol name instead of applying v0 symbol mangling.
2. Mark it `pub extern "C" fn` so it uses the platform C calling convention.
3. **Never unwind a panic across `extern "C"`:** Catch panics with `std::panic::catch_unwind` and return an error code, or use `extern "C-unwind"` only when the foreign caller explicitly supports unwinding.

```rust
use std::ffi::{CStr, c_char};
use std::panic::catch_unwind;

#[unsafe(no_mangle)]
pub extern "C" fn rust_count_bytes(input: *const c_char) -> isize {
    if input.is_null() {
        return -1;
    }
    let result = catch_unwind(|| {
        // SAFETY: Caller guarantees `input` is a valid NUL-terminated C string.
        let c_str = unsafe { CStr::from_ptr(input) };
        c_str.to_bytes().len() as isize
    });
    result.unwrap_or(-2)
}
```

## Opaque Handles and Ownership Across the Boundary

When exposing a stateful Rust struct to C, box it, convert it to a raw pointer with `Box::into_raw`, and provide an explicit destructor that reclaims it with `Box::from_raw`. C callers **must never** call C's `free()` on memory allocated by Rust's allocator (or vice versa):

```rust
pub struct Engine {
    counter: u64,
}

#[unsafe(no_mangle)]
pub extern "C" fn engine_new() -> *mut Engine {
    Box::into_raw(Box::new(Engine { counter: 0 }))
}

#[unsafe(no_mangle)]
pub extern "C" fn engine_increment(ptr: *mut Engine) -> u64 {
    // SAFETY: Caller passes a live, exclusively owned pointer from `engine_new`.
    let Some(engine) = (unsafe { ptr.as_mut() }) else {
        return 0;
    };
    engine.counter += 1;
    engine.counter
}

#[unsafe(no_mangle)]
pub extern "C" fn engine_free(ptr: *mut Engine) {
    if !ptr.is_null() {
        // SAFETY: Pointer was created by `engine_new` and is freed at most once.
        unsafe {
            drop(Box::from_raw(ptr));
        }
    }
}
```

## Tooling for Real-World FFI

- **`bindgen`**: Automatically generates Rust `extern "C"` bindings and `#[repr(C)]` structs from C/C++ `.h` headers in `build.rs`.
- **`cbindgen`**: Generates C/C++ `.h` headers from your exported Rust `#[unsafe(no_mangle)] pub extern "C"` API.
- **`cxx`**: Safe, idiomatic, zero-overhead bridge between Rust and modern C++ (`std::string`, `std::vector`, `UniquePtr`).
- **`PyO3` / `napi-rs`**: First-class native extension bindings for Python and Node.js.
- **Rust 1.99+ C Variadics**: Defining `unsafe extern "C" fn(mut args: ...)` using `core::ffi::VaList` is now stable for C-variadic callbacks and shims (see [C Variadic Functions and `VaList`](05b-c-variadic-functions-and-valist.md)).
