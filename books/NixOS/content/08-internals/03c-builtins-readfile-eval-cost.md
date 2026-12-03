---
title: 'builtins.readFile: file bytes become Nix strings (and pay at eval)'
---

# builtins.readFile: file bytes become Nix strings (and pay at eval)

`builtins.readFile path` reads the entire contents of `path` into a Nix string during **evaluation**, not during a derivation build. That distinction carries three direct consequences in production NixOS and flake codebases: every byte is allocated in the evaluator's heap, binary NUL bytes abort evaluation, and reading from a derivation output silently propagates build-time dependencies via string context.

## What `builtins.readFile` executes in the evaluator

When the evaluator forces `builtins.readFile p`:
1. **Path resolution (and possible IFD)**: If `p` is a local path (`./Cargo.lock`), the evaluator opens it directly on disk. If `p` is a string derived from a derivation (`"${drv}/metadata.json"`), the evaluator **builds `drv` first** via `nix-daemon` (Import From Derivation) before reading the resulting store file.
2. **Full-file heap allocation**: The evaluator reads all bytes into memory and interns them as an immutable Nix string on the evaluator heap (managed by Boehm GC in CppNix/Lix, or Rust heap allocation in Snix).
3. **NUL-byte validation**: Nix strings are C-compatible NUL-terminated strings internally in CppNix/Lix and explicitly forbid `\0` anywhere in the payload. Encountering a single `0x00` byte raises `error: file '...' cannot be read because it contains a NUL byte`.
4. **String context inheritance**: If `p` carried a string context (for example, pointing into a store path or derivation output), the returned string **inherits that context**.

> [!WARNING]
> Reading a generated file with `builtins.readFile "${drv}/version.txt"` attaches `drv`'s string context to the returned string. Any downstream derivation that embeds that string in `env` or `name` will depend on `drv` at build time—even if `version.txt` only contained `"1.2.3"`.

## Measuring the eval-time cost

Parsing large lockfiles (`Cargo.lock`, `package-lock.json`, `poetry.lock`) with `builtins.fromJSON (builtins.readFile ./package-lock.json)` multiplies memory usage: the evaluator holds the raw file string, the parsed Nix attribute-set/list AST, and every interned key string in RAM simultaneously.

You can observe the exact memory and time impact using `NIX_SHOW_STATS=1`:

```bash
# Generate a 10 MiB JSON fixture
python3 -c 'import json; print(json.dumps([{"id": i, "name": f"pkg-{i}"} for i in range(250000)]))' > /tmp/big.json

# Measure evaluator RSS and heap allocations when reading + parsing at eval time
NIX_SHOW_STATS=1 nix eval --impure --expr 'builtins.length (builtins.fromJSON (builtins.readFile /tmp/big.json))'
```

Compare that against passing the file path directly to a derivation, where evaluation only hashes the file (or references its store path) and `jq` / `python3` processes it inside the build sandbox:

```nix
# Heavy: pays RAM and CPU in every `nix eval` / `nixos-rebuild`
let
  parsed = builtins.fromJSON (builtins.readFile ./big.json);
in
pkgs.writeText "summary.txt" (builtins.toString (builtins.length parsed))

# Light: zero JSON parsing in Nix evaluator; processed once in the build sandbox
pkgs.runCommand "summary.txt" { nativeBuildInputs = [ pkgs.jq ]; } ''
  jq 'length' ${./big.json} > "$out"
''
```

## String context propagation and `unsafeDiscardStringContext`

Inspect how `builtins.readFile` preserves string context using `builtins.getContext`:

```nix
let
  pkgs = import <nixpkgs> {};
  drv = pkgs.writeTextDir "version.txt" "2.4.1";
  raw = builtins.readFile "${drv}/version.txt";
  clean = builtins.unsafeDiscardStringContext raw;
in
{
  rawContext = builtins.getContext raw;
  cleanContext = builtins.getContext clean;
}
```

Running this shows `rawContext` still references `drv`'s `.drv` path, while `cleanContext` is `{}`.

> [!CAUTION]
> Only call `builtins.unsafeDiscardStringContext` when you are certain the file contents do **not** contain `/nix/store/...` paths that must remain reachable at runtime. Discarding context on a string that contains store paths breaks reference scanning and can lead to dangling references after `nix store gc`.

## Choosing between `readFile` and build-time reads

| Use case | Recommended approach | Reason |
| :--- | :--- | :--- |
| Reading a small config/version file (`< 64 KiB`) needed to branch Nix logic | `builtins.readFile` + `lib.trim` | Required at eval time to select packages or module options |
| Embedding a script or config file unchanged into `/etc` or a package | Pass the path directly (`source = ./nginx.conf;`) | Avoids copying file bytes into the Nix evaluator heap |
| Transforming multi-megabyte JSON/YAML/TOML into another config format | `pkgs.runCommand` with `jq` / `yq` / `remarshal` | Keeps evaluator RSS low and caches the transform in `/nix/store` |
| Reading output from another derivation | Avoid if possible; otherwise isolate behind a build step | Prevents IFD from serializing parallel evaluation |

## Common failure modes

- **`contains a NUL byte`**: Occurs when calling `builtins.readFile` on PNGs, `.wasm`, `.gz`, or ELF binaries. Never read binary assets with `readFile`; pass them as paths (`./logo.png`) or use `pkgs.runCommand`.
- **Trailing newline mismatches**: `builtins.readFile` preserves the trailing `\n` of POSIX text files. Always wrap single-line reads in `lib.trim` (or `lib.removeSuffix "\n"`) before interpolating into `version` or `pname`, or `mkDerivation` will fail with invalid characters in the store path name.
- **Evaluator OOM in CI**: Multiple `readFile` + `fromJSON` calls across monorepo subprojects accumulate in Boehm GC heap without being freed until evaluation ends. Offload large data processing to build-time tools.

See [what evaluation sends to the daemon](03b-eval-daemon-traffic.md) for how path literals trigger store imports, [Nix performance](04-nix-performance.md) for profiling evaluator memory, and [evaluator internals](01-evaluator.md) for string representation details.
