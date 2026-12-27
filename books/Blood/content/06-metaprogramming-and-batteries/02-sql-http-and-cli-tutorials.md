# Tutorials: SQL (`bsqlite`), HTTP APIs & CLI Tools

Blood ships a batteries-included first-party ecosystem inside the same repository as the compiler (`pkg/` and `apps/`). Because every package follows Blood's `needs`/`provide` architecture, you can test full SQL databases and HTTP APIs in-process with zero external daemons or open TCP sockets.

## Tutorial 1: Embedded SQL with `bsqlite` & `@derive(sql.Row)`

Blood includes **`bsqlite`**—a pure-Blood SQLite implementation—alongside a PostgreSQL client (`pkg/pg`) behind a unified `sql` package.

Add the packages to your project:

```bash
blood pkg add sql
blood pkg add sql.sqlite
```

Then derive `sql.Row` on your struct and run parameterized queries against an in-memory SQLite layer (`sql.sqlite.Memory`):

```blood
@derive(sql.Row)
struct Order {
    customer: str,
    total: i64,
}

test "find orders over 100" {
    provide { std.sys.Clock.Live, sql.sqlite.Memory } {
        sql.exec_script("CREATE TABLE orders(customer TEXT, total INTEGER)")?
        let _ = sql.exec(
            "INSERT INTO orders(customer, total) VALUES(?, ?), (?, ?)",
            [sql.text("Acme"), sql.int(45), sql.text("Beacon"), sql.int(180)],
        )?
        let query = "SELECT customer, total FROM orders WHERE total > ?"
        let rows = sql.query_as<Order>(query, [sql.int(100)])?
        assert rows.len() == 1 && rows[0].customer == "Beacon"
    }
}
```

> [!NOTE]
> Starting in v0.0.20, `sql.sqlite.Memory` requires `std.sys.Clock` in its `provide` block (shown above with `std.sys.Clock.Live`, or `std.sys.Clock.Fixed` for fully deterministic timestamps).

## Tutorial 2: End-to-End Typed HTTP API & Loopback Testing

Add the `http` package (`blood pkg add http`). Define your data model with `@derive(std.Json, Eq, Show)` and your API contract with `@derive(http.Api)`. Notice how the test wires `Users.Live`, `Users.Http.App`, and `http.Call.Loopback` to exercise the full HTTP routing, path-parameter extraction, and JSON serialization pipeline **without opening a network socket**:

```blood
@derive(std.Json, Eq, Show)
struct User {
    id: i64,
    name: str,
}

@derive(http.Api)
service Users {
    @http.get(path: "/users/{id}")
    fn get(id: i64) -> User
}

layer Users.Live: Users {
    fn get(id: i64) -> User {
        User { id, name: "Ada" }
    }
}

test "get a user" {
    provide { Users.Live, Users.Http.App, http.Call.Loopback } {
        assert Users.Http.Client { base: "http://local" }.get(42)?.name == "Ada"
    }
}
```

> [!TIP]
> **HTML Rendering (v0.0.23+):** Safe HTML generation lives in the separate `html` package (`blood pkg add html`) via `html.Html` and `html.Buffer` (`.html`, `.element`, `.void_element`, `.raw_trusted`), which integrates directly with `http.Response.html` and SSE element patching.

## First-Party Package Ecosystem (`pkg/`)

All of the following libraries ship directly in `anomalyco/blood` (and can be browsed alongside community packages at [blood.so](https://blood.so/)):

| Area | First-Party Packages |
| :--- | :--- |
| **Apps & Terminals** | `ui`, `ui.web`, `tui`, `terminal`, `vt`, `motion`, `gpu` |
| **Databases & Storage** | `sql`, `bsqlite`, `pg`, `redis`, `kv`, `cache`, `arrow` |
| **Networking & Observability** | `http`, `grpc`, `jsonrpc`, `mcp`, `otel`, `metrics`, `schedule` |
| **Data Formats & Docs** | `toml`, `yaml`, `csv`, `cbor`, `msgpack`, `proto`, `md`, `html`, `pdf`, `svg`, `mermaid` |
| **Compression & Archives** | `std.compress` (deflate, gzip, zstd), `lz4`, `xz`, `snappy`, `zip`, `tar` |
| **Text & Code Analysis** | `regex`, `diff`, `fuzzy`, `syntax`, `tree_sitter`, `ansi`, `semver`, `graph` |
| **Media & Math** | `image`, `audio`, `color`, `math`, `decimal` |

The repository also ships drop-in native CLI utilities under `apps/`—including **`bgrep`**, **`bfd`**, **`bdu`**, **`bjq`**, and **`bawk`**—written in 100% safe Blood.

## Next Steps

Move to [Part 7: Native GPU UI, WebAssembly & Production Readiness](../07-native-ui-and-webassembly/01-native-gpu-ui.md) to build cross-platform GPU interfaces and inspect Blood's WebAssembly output and benchmark methodology.
