# CLI Tools, Terminal UIs & Data Formats

Blood's own repository ships fast, drop-in Unix utilities written in 100% safe Blood—including **`bgrep`** (2.37x faster than `ripgrep` 14 on a 50 MB regex log search), **`bjq`** (15x faster than `jq` on a 15 MB JSON filter), **`bfd`**, **`bdu`**, and **`bawk`**. The same first-party packages powering those tools are directly available to your own projects via `blood pkg add`.

## Building Typed CLIs with `@derive(cli.Command)`

Define your CLI flags, short aliases, and defaults as a plain struct. `@derive(Copy, cli.Command)` generates the argument parser and help text at compile time:

```blood
@derive(Copy, cli.Command)
struct ScanOpts {
    @cli.Command(short: "n")
    max_matches: u64 = 100,
    @cli.Command(short: "i")
    ignore_case: bool = false,
    @cli.Command(short: "c")
    count_only: bool = false,
}

test "ScanOpts default values" {
    let opts = ScanOpts {}
    assert opts.max_matches == 100
    assert !opts.ignore_case
    assert !opts.count_only
}
```

## Terminal UIs (`pkg/tui`, `pkg/terminal`, `pkg/vt`, `pkg/ansi`)

For interactive terminal applications, Blood bundles four modular packages:

- **`pkg/tui`:** Full-screen and inline terminal applications (uses native FFI for terminal raw mode and resize events; requires `allow_ffi: true`).
- **`pkg/ui.tokens`:** Zero-C, zero-FFI shared UI tokens, key vocabulary, layout constants, and grapheme-aware text helpers.
- **`pkg/vt` & `pkg/ansi`:** Virtual terminal emulation (including Kitty image protocol support) and ANSI escape-sequence parsing.
- **`pkg/fuzzy` & `pkg/syntax` & `pkg/tree_sitter`:** Fuzzy scoring for pickers, syntax tokenization, and incremental Tree-sitter grammars.

## Working with Data Formats & Compression

Blood ships native, zero-`unsafe` codecs so you can parse configuration files, structured streams, and compressed archives without third-party dependency sprawl:

| Category | Packages | Highlights |
| :--- | :--- | :--- |
| **JSON** | `std.json` (`@derive(std.Json)`, `std.json.Pull`) | Streaming `Pull` parser beats `simdjson` on `gsoc-2018.json` (1.43x); typed `@derive(std.Json)` beats `yyjson` on `citm_catalog.json` (1.28x) |
| **Config & Markup** | `toml`, `yaml`, `csv`, `md`, `html`, `pdf`, `svg`, `mermaid` | `toml` preserves comments during edits; `html.Buffer` validates WHATWG attribute names |
| **Binary Wire Formats** | `cbor`, `msgpack`, `proto`, `arrow` | `pkg/arrow` enforces record-wide materialization and metadata budgets on IPC reads |
| **Compression & Archives** | `std.compress` (`deflate`, `gzip`, `zstd`), `lz4`, `xz`, `snappy`, `zip`, `tar` | `std.compress` deflate level 6 is 1.38x faster than `libdeflate` with 1.1% smaller output |

> [!TIP]
> Explore the exact signatures of any added package offline with `blood map '<pkg>.*' --docs` (for example, `blood map 'csv.*' --docs` or `blood map 'std.compress.*' --sig`).

## Next Steps

See how Blood renders GPU-accelerated desktop windows and lean WebAssembly modules in [Part 7: Native GPU UI, WebAssembly & Production Readiness](../07-native-ui-and-webassembly/01-native-gpu-ui.md).
