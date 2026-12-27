# Project 4: `bgrep` & `bwc` UNIX CLI Clones

Rebuilding classic UNIX utilities (`wc` and `grep`) is the fastest way to internalize Blood's zero-copy text processing (`view str`), `@budget` guarantees, and `cli.Command` subcommand routing.

## Project Goals

- Implement both `bwc` (lines, words, bytes) and `bgrep` (line-numbered match search with `-i` / `-c` flags) in one multi-command CLI.
- Keep both scanning kernels strictly **zero-allocation** via `@budget(max_heap_allocs: 0, max_buffer_copies: 0)`.
- Test every flag combination deterministically with `std.sys.MemFs`.

## Step 1: Zero-Copy `bwc` Counter Kernel

```blood
// src/wc.blood
pub struct WcCounts {
    pub lines: u64,
    pub words: u64,
    pub bytes: u64,
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn count_text(input: view str) -> WcCounts {
    let lines: u64 = 0;
    let words: u64 = 0;
    let bytes: u64 = 0;
    let in_word = false;

    for b in std.text.bytes(input) {
        bytes += 1;
        if b == 10 { // '\n'
            lines += 1;
        }
        let is_ws = b == 32 || b == 9 || b == 10 || b == 13;
        if is_ws {
            in_word = false;
        } else if !in_word {
            words += 1;
            in_word = true;
        }
    }

    WcCounts { lines, words, bytes }
}
```

## Step 2: Zero-Copy `bgrep` Matcher

Return line numbers and match counts without allocating per-line copies:

```blood
// src/grep.blood
pub struct GrepSummary {
    pub matched_lines: u64,
    pub total_lines: u64,
}

@budget(max_heap_allocs: 0, max_buffer_copies: 0)
pub fn count_matches(contents: view str, pattern: view str, invert: bool) -> GrepSummary {
    let total: u64 = 0;
    let matched: u64 = 0;

    for line in std.text.lines(contents) {
        total += 1;
        let hit = std.text.contains(line, pattern);
        if (hit && !invert) || (!hit && invert) {
            matched += 1;
        }
    }

    GrepSummary { matched_lines: matched, total_lines: total }
}
```

## Step 3: CLI Dispatch & `std.sys.Fs` Integration

```blood
// src/main.blood
@derive(cli.Command)
pub struct CliArgs {
    /// Mode: "wc" or "grep"
    @arg(positional)
    pub mode: str,

    /// File path to read
    @arg(positional)
    pub path: str,

    /// Pattern (required when mode == "grep")
    @arg(short: "e", long: "pattern", default: "")
    pub pattern: str,

    /// Invert match (like grep -v)
    @arg(short: "v", long: "invert")
    pub invert: bool,
}

pub fn run_cli(args: CliArgs) -> str needs { std.sys.Fs } fails { str } {
    let text = std.sys.Fs.read_text(args.path)
        catch e => fail "failed reading {args.path}: {e}";

    match args.mode {
        "wc" => {
            let c = wc.count_text(text);
            "{c.lines} {c.words} {c.bytes} {args.path}"
        }
        "grep" => {
            let s = grep.count_matches(text, args.pattern, args.invert);
            "{s.matched_lines}/{s.total_lines} lines matched"
        }
        other => fail "unknown mode '{other}' (expected wc or grep)",
    }
}
```

## Step 4: Deterministic In-Memory & Property Tests

```blood
@test
fn wc_and_grep_work_on_memfs() {
    let fixture = "alpha beta\ngamma alpha\ndelta\n";
    provide {
        std.sys.MemFs.with_files([("/tmp/sample.txt", fixture)]),
    } {
        let wc_out = run_cli(CliArgs {
            mode: "wc",
            path: "/tmp/sample.txt",
            pattern: "",
            invert: false,
        }) ?? panic("wc failed");
        std.assert_eq(wc_out, "3 5 29 /tmp/sample.txt");

        let grep_out = run_cli(CliArgs {
            mode: "grep",
            path: "/tmp/sample.txt",
            pattern: "alpha",
            invert: false,
        }) ?? panic("grep failed");
        std.assert_eq(grep_out, "2/3 lines matched");
    }
}
```

## Extensions to Try

1. Add a `--line-number` (`-n`) flag that streams matching lines to `std.sys.Stdio.println` without buffering all matches in memory.
2. Add directory recursion using `std.os.DirFd` so `bgrep -r` safely walks subtrees without leaking file descriptors.
