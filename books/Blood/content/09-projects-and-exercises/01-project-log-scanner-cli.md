# Project 1: Zero-Copy Log Scanner CLI

This project brings together `cli.Command`, zero-copy `view str` parsing, typed error channels, `@budget` allocation guards, and `std.sys.MemFs` testing. You will build a CLI tool called `logscan` that scans structured log files for matching levels and substrings, counts per-level totals, and optionally outputs JSON—without copying log lines on the hot path.

## Project Goals

- Parse command-line flags declaratively with `@derive(cli.Command)`.
- Keep the line-scanning core pure, zero-allocation, and guarded by `@budget`.
- Separate filesystem I/O behind `needs { std.sys.Fs }` so every test runs in-memory with `std.sys.MemFs`.
- Return structured, typed errors (`fails { ScanError }`) instead of ad-hoc strings.

## Workspace Layout

```text
logscan/
├── blood.toml
└── src/
    ├── main.blood
    ├── cli.blood
    ├── scanner.blood
    └── scanner_test.blood
```

```toml
# blood.toml
[package]
name = "logscan"
version = "0.1.0"
```

## Step 1: Define the CLI & Domain Types

Start in `src/cli.blood` with the CLI options, log level refinement, and output summary struct. Notice how `@derive(cli.Command)` turns a plain struct into a typed argument parser and `@derive(std.Json)` gives you `--json` output for free.

```blood
// src/cli.blood
@derive(cli.Command)
pub struct Args {
    /// Path to the log file to inspect.
    @arg(positional)
    pub path: str,

    /// Minimum level to include: INFO, WARN, or ERROR.
    @arg(short: "l", long: "level", default: "WARN")
    pub min_level: str,

    /// Optional substring filter applied to the message body.
    @arg(short: "q", long: "query", default: "")
    pub query: str,

    /// Emit machine-readable JSON summary instead of human text.
    @arg(long: "json")
    pub json: bool,
}

pub enum Level {
    Info,
    Warn,
    Error,
}

pub enum ScanError {
    InvalidLevel(str),
    FileUnreadable(str),
}

@derive(std.Json)
pub struct ScanReport {
    pub total_lines: u64,
    pub matched_lines: u64,
    pub info_count: u64,
    pub warn_count: u64,
    pub error_count: u64,
}
```

### Parsing the Level Safely

Convert the user's `--level` flag into a strongly typed `Level` before touching the filesystem:

```blood
pub fn parse_level(raw: view str) -> Level fails { ScanError } {
    match raw {
        "INFO" => Level.Info,
        "WARN" => Level.Warn,
        "ERROR" => Level.Error,
        _ => fail ScanError.InvalidLevel(std.text.to_owned(raw)),
    }
}

pub fn level_rank(level: Level) -> u8 {
    match level {
        Level.Info => 1,
        Level.Warn => 2,
        Level.Error => 3,
    }
}
```

## Step 2: Zero-Copy Line Scanning with `@budget`

In `src/scanner.blood`, keep the hot loop completely free of heap allocations and buffer copies. Every line slice is a `view str` borrowing directly from the input buffer. Annotating `scan_buffer` with `@budget(max_heap_allocs: 0, max_buffer_copies: 0)` enforces this invariant at compile and verification time.

```blood
// src/scanner.blood
@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn scan_buffer(
    contents: view str,
    min_level: Level,
    query: view str,
) -> ScanReport {
    let report = ScanReport {
        total_lines: 0,
        matched_lines: 0,
        info_count: 0,
        warn_count: 0,
        error_count: 0,
    };

    let min_rank = cli.level_rank(min_level);

    for line in std.text.lines(contents) {
        if std.text.is_empty(line) {
            continue;
        }
        report.total_lines += 1;

        let parsed = classify_line(line);
        match parsed {
            Option.Some(lvl) => {
                match lvl {
                    Level.Info => report.info_count += 1,
                    Level.Warn => report.warn_count += 1,
                    Level.Error => report.error_count += 1,
                }
                let level_ok = cli.level_rank(lvl) >= min_rank;
                let query_ok = std.text.is_empty(query) || std.text.contains(line, query);
                if level_ok && query_ok {
                    report.matched_lines += 1;
                }
            }
            Option.None => {}
        }
    }

    report
}

fn classify_line(line: view str) -> Option<Level> {
    if std.text.starts_with(line, "[ERROR]") {
        Option.Some(Level.Error)
    } else if std.text.starts_with(line, "[WARN]") {
        Option.Some(Level.Warn)
    } else if std.text.starts_with(line, "[INFO]") {
        Option.Some(Level.Info)
    } else {
        Option.None
    }
}
```

### Why `@budget` Matters Here

Without `@budget`, a future refactor that calls `std.text.to_lowercase(line)` inside the loop would silently allocate a new `str` on every line. With `@budget(max_heap_allocs: 0, max_buffer_copies: 0)`, Blood flags that regression immediately in `blood check` and `blood test`.

## Step 3: Effectful File Runner and Entrypoint

Now wrap `scan_buffer` with an effectful function `scan_file` that declares `needs { std.sys.Fs }`. Notice that `scan_file` never imports or constructs a concrete filesystem handle—it asks the environment for `std.sys.Fs`.

```blood
// src/main.blood
pub fn scan_file(args: cli.Args) -> cli.ScanReport
    needs { std.sys.Fs }
    fails { cli.ScanError }
{
    let min_level = cli.parse_level(args.min_level)?;
    let contents = std.sys.Fs.read_text(args.path)
        catch _ => fail cli.ScanError.FileUnreadable(args.path);

    scanner.scan_buffer(contents, min_level, args.query)
}

pub fn main() needs { std.sys.Fs, std.sys.Stdio, std.sys.Process } {
    let args = cli.Args.parse() catch err => {
        std.sys.Stdio.eprintln("argument error: {err}");
        std.sys.Process.exit(2);
    };

    let report = scan_file(args) catch err => {
        match err {
            cli.ScanError.InvalidLevel(raw) => {
                std.sys.Stdio.eprintln("invalid --level '{raw}' (expected INFO, WARN, or ERROR)");
            }
            cli.ScanError.FileUnreadable(path) => {
                std.sys.Stdio.eprintln("could not read '{path}'");
            }
        }
        std.sys.Process.exit(1);
    };

    if args.json {
        std.sys.Stdio.println(std.Json.encode(report));
    } else {
        std.sys.Stdio.println(
            "lines={report.total_lines} matched={report.matched_lines} " ++
            "(info={report.info_count}, warn={report.warn_count}, error={report.error_count})"
        );
    }
}
```

## Step 4: Deterministic In-Memory Tests

In `src/scanner_test.blood`, use `provide { std.sys.MemFs }` to test `scan_file` end-to-end without touching the host disk, and add a seeded property test that verifies `matched_lines <= total_lines` for arbitrary inputs.

```blood
// src/scanner_test.blood
@test
fn scans_warn_and_error_lines_in_memory() {
    let sample = "[INFO] boot complete\n[WARN] cache miss key=42\n[ERROR] disk timeout\n";

    provide {
        std.sys.MemFs.with_files([
            ("/var/log/app.log", sample),
        ])
    } {
        let args = cli.Args {
            path: "/var/log/app.log",
            min_level: "WARN",
            query: "timeout",
            json: false,
        };
        let report = main.scan_file(args) ?? panic("scan should succeed");
        std.assert_eq(report.total_lines, 3);
        std.assert_eq(report.warn_count, 1);
        std.assert_eq(report.error_count, 1);
        std.assert_eq(report.matched_lines, 1);
    }
}

@test
fn rejects_unknown_level() {
    provide { std.sys.MemFs.empty() } {
        let args = cli.Args {
            path: "/missing.log",
            min_level: "TRACE",
            query: "",
            json: false,
        };
        let result = try main.scan_file(args);
        match result {
            Result.Err(cli.ScanError.InvalidLevel(raw)) => std.assert_eq(raw, "TRACE"),
            _ => panic("expected InvalidLevel error"),
        }
    }
}

@test
fn matched_never_exceeds_total(seed: u64, mut random: std.Tape) {
    let buf = "";
    let i: u64 = 0;
    let count = random.u64_range(0, 40);
    while i < count {
        let tag = match random.u64_range(0, 4) {
            0 => "[INFO] ",
            1 => "[WARN] ",
            2 => "[ERROR] ",
            _ => "raw ",
        };
        buf = "{buf}{tag}msg-{i}\n";
        i += 1;
    }

    let report = scanner.scan_buffer(buf, cli.Level.Warn, "");
    std.assert(report.matched_lines <= report.total_lines);
    std.assert_eq(
        report.info_count + report.warn_count + report.error_count <= report.total_lines,
        true,
    );
}
```

## Running & Profiling `logscan`

```bash
blood check
blood test
blood run -- /var/log/app.log --level WARN --json
blood profile --static
```

## Extensions to Try

1. Add a `--tail N` flag using a ring buffer with a fixed capacity so memory stays bounded even on multi-gigabyte logs.
2. Add a `--case-insensitive` mode while keeping `@budget(max_heap_allocs: 0)` by comparing ASCII bytes directly via `std.text.into_bytes` (available in v0.0.24+) or byte views.
3. Add a `blood profile --save baseline.json` benchmark and compare before/after optimizing `classify_line`.
