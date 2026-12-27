# First-Party Stack: Databases, RPC, Observability & Compression

One of Blood's sharpest contrasts with Rust is how much production infrastructure ships **inside the main repository** (`std/` and `pkg/`)—all wired through the same `needs { ... }` / `provide { ... }` capability model and zero-`unsafe` discipline.

## First-Party Package Map

| Area | Included Packages |
| :--- | :--- |
| **Apps & Terminals** | `ui`, `ui.web`, `tui`, `terminal`, `vt`, `motion` |
| **Databases & Storage** | `sql`, `bsqlite` (SQLite written in pure Blood), `pg` (PostgreSQL client), `redis`, `kv` |
| **Networking & Observability** | `http`, `grpc`, `jsonrpc`, `otel` (OpenTelemetry), `metrics` (OpenMetrics) |
| **Data Formats** | `std.Json`, `toml`, `yaml`, `csv`, `cbor`, `msgpack`, `proto`, `md` |
| **Compression & Archives** | `std.compress` (`deflate`, `gzip`, `zstd`), `lz4`, `xz`, `snappy`, `zip`, `tar` |
| **Text, Media & Math** | `regex`, `diff`, `fuzzy`, `syntax`, `image`, `audio`, `color`, `math` |

## Testing Environment Variables & Stdio Without Subprocesses

Beyond `std.sys.MemFs`, `std.sys.Clock.Fixed`, `sql.sqlite.Memory`, and `http.Call.Loopback`, Blood ships first-party test layers for environment variables and terminal I/O:

- **`std.sys.Host`**: The live host implementation wired in `main()`.
- **`Env.Test`**: Supplies deterministic environment variables without mutating process-global state.
- **`Stdio.Capture`**: Captures stdout/stderr lines in memory so CLI commands can be asserted directly inside `blood test`.

```blood
pub fn print_greeting() needs { std.sys.Env, std.sys.Stdio } {
    let user = std.sys.Env.get("APP_USER") ?? "guest";
    std.sys.Stdio.println("hello, {user}");
}

@test
fn captures_stdout_with_test_env() {
    let env = std.sys.Env.Test.with([("APP_USER", "ada")]);
    let stdio = std.sys.Stdio.Capture.new();

    provide { env, stdio } {
        print_greeting();
    }

    std.assert_eq(stdio.stdout_text(), "hello, ada\n");
}
```

## Working with `bsqlite`, `pg`, and `redis`

Blood's `sql` abstraction separates query mapping (`@derive(sql.Row)`) from the backing driver:

- **`bsqlite` (`sql.sqlite`)**: A pure-Blood SQLite implementation supporting `sql.sqlite.Memory` for instant tests and file-backed databases for embedded apps.
- **`pg`**: Native PostgreSQL wire-protocol client for multi-node production backends.
- **`redis` & `kv`**: First-party Redis client and embedded linear `kv.KvDb` key-value store.

```blood
@derive(sql.Row)
pub struct Order {
    pub customer: str,
    pub total: i64,
}

@test
fn queries_orders_over_threshold_in_bsqlite() {
    provide { std.sys.Clock.Live, sql.sqlite.Memory } {
        sql.exec_script("CREATE TABLE orders(customer TEXT, total INTEGER)")?;
        let _ = sql.exec(
            "INSERT INTO orders(customer, total) VALUES(?, ?), (?, ?)",
            [sql.text("Acme"), sql.int(45), sql.text("Beacon"), sql.int(180)],
        )?;
        let rows = sql.query_as<Order>(
            "SELECT customer, total FROM orders WHERE total > ?",
            [sql.int(100)],
        )?;
        std.assert(rows.len() == 1 && rows[0].customer == "Beacon");
    }
}
```

## RPC (`grpc`, `jsonrpc`) & Observability (`otel`, `metrics`)

- **`grpc` + `proto`**: Protocol Buffers serialization and gRPC transport for typed service-to-service RPC.
- **`jsonrpc`**: Built-in JSON-RPC 2.0 framing—ideal for Language Server Protocol (LSP) servers and Model Context Protocol (MCP) tools.
- **`otel` & `metrics`**: Structured OpenTelemetry spans and OpenMetrics counters/histograms (omitting `_count` when `_sum` is omitted per OpenMetrics conventions) wired as explicit `needs` capabilities so tests can assert emitted metrics directly.

## Pure-Blood Compression & Archives

`std.compress` bundles `deflate`, `gzip`, and `zstd` directly in the standard library, alongside `lz4`, `xz`, `snappy`, `zip`, and `tar` in `pkg/`. Blood's pure-Blood deflate implementation is benchmarked at **1.38x faster than `libdeflate` at level 6** while producing **1.1% smaller** output, and powers `bgrep -z` transparent compressed-file search with zero C dependencies.
