---
title: Procedural Macros and Derive
---

# Procedural Macros and Derive

While `macro_rules!` matches token patterns declaratively, **procedural macros** are full Rust functions compiled into a dynamic library that `rustc` executes **at compile time**. They receive a `proc_macro::TokenStream`, parse it into an AST, and return a new `TokenStream` of generated Rust code.

## The Three Kinds of Procedural Macros

| Kind | Invocation Syntax | Typical Use |
|------|-------------------|-------------|
| **Derive macro** (`#[proc_macro_derive(MyTrait)]`) | `#[derive(MyTrait)] struct S { ... }` | Appending trait impls (`serde::Serialize`, `thiserror::Error`, `clap::Parser`) |
| **Attribute macro** (`#[proc_macro_attribute]`) | `#[tokio::main] async fn main()` | Transforming or wrapping functions, structs, or modules |
| **Function-like macro** (`#[proc_macro]`) | `sqlx::query!("SELECT ...")` | Custom DSLs, compile-time SQL/HTML validation |

## Crate Layout Requirement

Procedural macros **must** live in a dedicated crate with `proc-macro = true` in its `Cargo.toml`. In a workspace, the standard pattern is a public facade crate that re-exports the derive macro alongside the trait it implements:

```toml
# my-derive/Cargo.toml
[package]
name = "my-derive"
version = "0.1.0"
edition = "2024"

[lib]
proc-macro = true

[dependencies]
proc-macro2 = "1"
quote = "1"
syn = { version = "2", features = ["full"] }
```

- **`syn`** parses `TokenStream` into strongly typed Rust syntax trees (`DeriveInput`, `ItemFn`, `Fields`).
- **`quote`** turns Rust-like quasi-quoted templates (`quote! { impl ... }`) back into a `proc_macro2::TokenStream`.
- **`proc-macro2`** wraps `proc_macro` so your code generation logic can be **unit-tested** outside the compiler.

## Complete Example: Writing a `#[derive(FieldNames)]` Macro

```rust
// my-derive/src/lib.rs
use proc_macro::TokenStream;
use quote::quote;
use syn::{Data, DeriveInput, Fields, parse_macro_input};

#[proc_macro_derive(FieldNames)]
pub fn derive_field_names(input: TokenStream) -> TokenStream {
    let input = parse_macro_input!(input as DeriveInput);
    let name = &input.ident;
    let (impl_generics, ty_generics, where_clause) = input.generics.split_for_impl();

    let fields = match &input.data {
        Data::Struct(data) => match &data.fields {
            Fields::Named(named) => named
                .named
                .iter()
                .filter_map(|f| f.ident.as_ref().map(|id| id.to_string()))
                .collect::<Vec<_>>(),
            _ => {
                return syn::Error::new_spanned(
                    &input.ident,
                    "FieldNames only supports structs with named fields",
                )
                .to_compile_error()
                .into();
            }
        },
        _ => {
            return syn::Error::new_spanned(
                &input.ident,
                "FieldNames can only be derived on structs",
            )
            .to_compile_error()
            .into();
        }
    };

    let expanded = quote! {
        impl #impl_generics #name #ty_generics #where_clause {
            pub const FIELD_NAMES: &'static [&'static str] = &[ #( #fields ),* ];
        }
    };

    TokenStream::from(expanded)
}
```

### Best Practices for Production Proc Macros

1. **Return `syn::Error::new_spanned(...).to_compile_error()`, never `panic!`**: A spanned `syn::Error` underlines the exact offending field or attribute in the user's editor instead of dumping a macro panic stack trace.
2. **Preserve generics with `input.generics.split_for_impl()`**: Hardcoding `impl #name` breaks on any generic struct `struct Wrapper<T>`.
3. **Keep `syn` features minimal**: Enable only the features you need (e.g., `derive` instead of `full` when you do not parse function bodies) to save seconds of compile time on every clean build.
4. **Test error diagnostics with `trybuild`**: Use the `trybuild` crate to assert that invalid macro invocations produce the exact compile error message you expect.
5. **Respect compile-time budgets**: Prefer `macro_rules!` or `const` generics when they suffice; reach for proc macros when you truly need AST inspection or custom attributes.
