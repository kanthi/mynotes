# Compile-Time `@derive` Metaprogramming

Instead of inventing a separate token-macro DSL (like Rust's `macro_rules!` or C's preprocessor), Blood uses **`@derive`**, which calls a **normal Blood function at compile time** to inspect a struct or service definition and emit typed Blood code.

![Compile-Time @derive Metaprogramming](../../images/diagram-derive-metaprogramming.svg)

> [!NOTE]
> **Capability-Bounded Derives (v0.0.24–v0.0.25):** External `@derive` code generators cannot smuggle arbitrary compile-time side effects—any helper with `needs` called by an external `@derive` wrapper is strictly bounded by the writer package's declared capability grants (and v0.0.25 honors `test_caps` when expanding derives from `test_deps` in test batches without granting extra capabilities to production code).

## Four Official `@derive` Showcase Examples

The [blood-lang.org](https://blood-lang.org/) homepage demonstrates four high-leverage uses of `@derive`: JSON codecs, CLI flag parsers, Structure-of-Arrays (SoA) data layouts, and typed HTTP routers/clients.

### 1. JSON Serialization (`@derive(std.Json)`)

Annotate structs and individual fields (`rename`, `omit_empty`) to generate zero-overhead JSON encoders and decoders:

```blood
@derive(std.Json)
struct Observation {
    @std.Json(rename: "target")
    name: str,
    @std.Json(omit_empty: true)
    crater: Option<str>,
}
```

When `crater` is `.Some("Herschel")`, the generated serializer produces `{"target":"Mimas","crater":"Herschel"}`. When `crater` is `.None`, the `"crater"` key is omitted cleanly.

### 2. Command-Line Argument Parsing (`@derive(cli.Command)`)

Derive typed CLI flags, short aliases, and default values directly from a struct:

```blood
@derive(Copy, cli.Command)
struct Orbit {
    @cli.Command(short: "n")
    moons: u64 = 1,
    @cli.Command(short: "r")
    rings: bool = false,
}
```

Running `$ orbit -n 3 --rings` parses directly into `Orbit { moons: 3, rings: true }` with compile-time type safety and zero manual flag-parsing loops.

### 3. Cache-Friendly Structure-of-Arrays (`@derive(std.SoA)`)

In games, simulations, and analytics engines, storing an Array-of-Structs (`[{x, y}, {x, y}, ...]`) wastes CPU cache lines when a tight loop only scans `x` coordinates. `@derive(std.SoA)` automatically transforms a struct into parallel columnar arrays (`stars.x` and `stars.y`):

```blood
@derive(Copy, std.SoA)
struct Star {
    x: u8,
    y: u8,
}
```

You write clear row-oriented type definitions while getting SIMD-friendly columnar memory layout at compile time.

### 4. Typed HTTP Routers & Clients (`@derive(http.Api)`)

Attach `@derive(http.Api)` to a `service` with `@http.get` (or other HTTP verb) annotations to generate **both** the server router (`Sky.Http.App`) and a type-safe HTTP client (`Sky.Http.Client`), including automatic URL path encoding (such as `"Ursa Major"` -> `/charts/Ursa%20Major`):

```blood
@derive(http.Api)
pub service Sky {
    @http.get(path: "/charts/{name}")
    fn chart(name: str) -> str
}
```

## Next Steps

See `@derive(sql.Row)` and `@derive(http.Api)` running end-to-end with in-memory SQLite and socket-free HTTP loopback tests in [Tutorials: SQL (`bsqlite`), HTTP APIs & CLI Tools](02-sql-http-and-cli-tutorials.md).
