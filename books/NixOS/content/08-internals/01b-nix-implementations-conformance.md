---
title: One language, several evaluators
---

# One language, several evaluators

Nix has no formal ISO or ECMA language specification. For over two decades, the C++ implementation (`CppNix`) served as both reference evaluator and de-facto standard. By 2025–2026, production Nix infrastructure regularly runs across multiple independent evaluators: upstream **CppNix** (2.24–2.36+), **Lix** (a C++ fork focused on correctness, async I/O, and CLI stability), **Determinate Nix** (a downstream CppNix distribution adding parallel evaluation and lazy trees), and **Snix** (the Rust-based evaluator and store stack succeeding Tvix).

![Architecture diagram showing a single Nix expression evaluated by CppNix, Lix, and Snix against a shared conformance test suite](../../images/diagram-nix-evaluators.svg)

When a flake evaluation or CI check passes under one evaluator and fails under another, the discrepancy is rarely a syntax error. It almost always stems from underspecified runtime semantics: string-context propagation, error-catching boundaries, thunk-forcing order, or builtin edge cases.

## How the de-facto specification works

Every Nix evaluator targets compatibility with CppNix's functional language test suite (`tests/functional/lang/`), which pairs `.nix` inputs with expected `.exp` outputs or `.err` failure patterns:

- `eval-okay-*.nix`: expressions that must evaluate without error and match a canonical printed value (or XML/JSON representation).
- `eval-fail-*.nix`: expressions that must abort evaluation (type errors, assertions, `throw`, `abort`, or infinite recursion).
- `parse-okay-*.nix` and `parse-fail-*.nix`: lexer and grammar edge cases such as indented string (`''...''`) stripping, antiquotation `${...}` boundaries, and operator precedence.

> [!NOTE]
> Passing `eval-okay-*` tests does not guarantee identical store paths or identical daemon traffic. Conformance suites primarily verify pure value equivalence; side-effecting builtins (`builtins.path`, `builtins.fetchTree`, `derivation`) depend on store and fetcher implementations that diverge across engines.

## Where evaluators diverge in practice

Even when two evaluators agree on the Nix grammar, five semantic areas routinely expose differences in production repositories.

### 1. String context and `unsafeDiscardStringContext`

Every Nix string carries an invisible set of **string contexts**—references to `.drv` outputs, `.drv` paths, or raw store paths that tell the builder which store paths must be realized before a derivation builds.

```nix
let
  drv = builtins.derivation {
    name = "context-probe";
    system = builtins.currentSystem;
    builder = "/bin/sh";
    args = [ "-c" "echo ok > $out" ];
  };
  withCtx = "${drv}/bin/tool";
  stripped = builtins.unsafeDiscardStringContext withCtx;
in
{
  raw = builtins.getContext withCtx;
  discarded = builtins.getContext stripped;
}
```

CppNix and Lix track context via encoded string-context prefixes on heap strings, while Snix models context explicitly as structured metadata on its `NixString` type. Edge cases appear when:
- Concatenating strings inside `builtins.concatStringsSep` or `builtins.replaceStrings` where one argument has context and the replacement pattern does not match.
- Calling `builtins.toString` on a path vs. a derivation vs. an attrset with `__toString` or `outPath`.
- Inspecting `builtins.getContext` and `builtins.appendContext`, which are undocumented/internal builtins that third-party libraries (including `nixpkgs.lib`) occasionally rely on.

### 2. `builtins.tryEval` and error-catching boundaries

`builtins.tryEval` is designed to catch `throw` and `assert` failures without crashing evaluation, returning `{ success = false; value = false; }`. However, **non-catchable** errors—such as `abort`, stack overflow, or type errors in certain builtins—terminate evaluation immediately.

```nix
let
  safe = builtins.tryEval (throw "recoverable");
  alsoSafe = builtins.tryEval (assert false; 1);
  # Type errors inside some builtins are catchable in CppNix/Lix,
  # but abort() is never catchable.
  typeErr = builtins.tryEval (1 + "two");
in
{
  inherit (safe) success;
  assertSuccess = alsoSafe.success;
  typeErrSuccess = typeErr.success;
}
```

Evaluators sometimes disagree on whether an error raised *inside* a C++ or Rust builtin (for example, invalid JSON in `builtins.fromJSON` or a missing attribute in `builtins.getAttr`) is catchable by `tryEval`, and whether partially forced thunks inside the argument retain memoized failure state after `tryEval` returns.

### 3. Strictness and thunk-forcing order

Nix is call-by-need (lazy with memoization), but builtins like `builtins.seq`, `builtins.deepSeq`, `builtins.trace`, and `builtins.genericClosure` impose ordering. When a Nixpkgs overlay or module system triggers `builtins.trace` or hits an infinite recursion, different evaluators may force attrset keys or list elements in different orders, surfacing different first-failing attributes.

> [!WARNING]
> Never rely on `builtins.attrNames` returning keys in insertion order; Nix attrsets are sorted lexicographically, and evaluator optimizations (such as Snix's representation of small vs. large attrsets) must preserve lexicographic order in `attrNames` and `toJSON` output.

### 4. Numeric limits and regex engines

- **64-bit signed integers**: Nix integers are `int64_t` (`-9223372036854775808` to `9223372036854775807`). Overflow behavior on `builtins.add` / `builtins.mul` and string-to-int parsing in `builtins.fromJSON` has historically differed around `INT64_MIN`.
- **Floating-point formatting**: `builtins.toString 1.0` vs `builtins.toJSON 1.0e20` depends on underlying `std::to_chars` vs Ryū/dtoa formatting routines.
- **Regular expressions**: `builtins.match` and `builtins.split` use POSIX Extended Regular Expressions (ERE) in CppNix (`std::regex` with `std::regex_constants::extended`). Rust-based evaluators must translate or emulate POSIX ERE semantics (such as character classes and backreference/anchoring rules) rather than exposing standard PCRE/Rust `regex` syntax.

### 5. Fetchers and flake locking (`builtins.fetchTree`)

Flake evaluation calls `builtins.fetchTree` under the hood. Subtle differences in how evaluators normalize `narHash`, handle `.git` submodules, or apply `filter` predicates during `builtins.path` can produce different store paths for the same source tree if a fetcher's NAR serialization order or permission bits (`0755` vs `0644` vs `0555`) differ.

## Running a cross-evaluator conformance check

When maintaining a shared library, flake template, or custom Nix DSL, you can test expression parity across installed evaluators using a single runner script that normalizes outputs to JSON.

```bash
#!/usr/bin/env bash
set -euo pipefail

EXPR_FILE="${1:?Usage: $0 <expr.nix>}"

# List whichever evaluators are present in PATH
EVALUATORS=()
for bin in nix lix snix; do
  if command -v "$bin" >/dev/null 2>&1; then
    EVALUATORS+=("$bin")
  fi
done

if [[ ${#EVALUATORS[@]} -lt 2 ]]; then
  echo "Need at least 2 evaluators in PATH; found: ${EVALUATORS[*]:-none}" >&2
  exit 1
fi

tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT

for ev in "${EVALUATORS[@]}"; do
  out="$tmpdir/$ev.json"
  case "$ev" in
    nix|lix)
      "$ev" eval --json --impure --file "$EXPR_FILE" >"$out" 2>"$tmpdir/$ev.err" || echo "__FAIL__" >"$out"
      ;;
    snix)
      "$ev" --json -E "import $(realpath "$EXPR_FILE")" >"$out" 2>"$tmpdir/$ev.err" || echo "__FAIL__" >"$out"
      ;;
  esac
  echo "[$ev] $(cat "$out")"
done

# Compare all outputs against the first evaluator
baseline="$tmpdir/${EVALUATORS[0]}.json"
for ev in "${EVALUATORS[@]:1}"; do
  if ! diff -u "$baseline" "$tmpdir/$ev.json"; then
    echo "DIVERGENCE detected between ${EVALUATORS[0]} and $ev" >&2
    exit 1
  fi
done

echo "All ${#EVALUATORS[@]} evaluators agreed."
```

Save this as `check-conformance.sh` and run it against pure test fixtures:

```bash
cat <<'EOF' > /tmp/probe.nix
let
  xs = [ 1 2 3 ];
  attrs = { b = 2; a = 1; };
in {
  keys = builtins.attrNames attrs;
  sum = builtins.foldl' (acc: x: acc + x) 0 xs;
  matched = builtins.match "([a-z]+)-([0-9]+)" "nixos-2511";
}
EOF
bash check-conformance.sh /tmp/probe.nix
```

## Production failure modes and mitigation

| Failure mode | Root cause | Mitigation |
| :--- | :--- | :--- |
| CI passes on Lix/CppNix, fails on developer machine | Evaluator version drift (`nix --version`) or experimental feature mismatch | Pin Nix/Lix in devShells and CI (`pkgs.nixVersions.nix_2_28` or `pkgs.lix`) |
| Different `.drv` hashes for the same flake | Fetcher NAR normalization or `builtins.path` filter edge case | Commit `narHash` in `flake.lock`; avoid impure `builtins.fetchGit` without `rev` + `narHash` |
| `tryEval` masks a bug on one engine, aborts on another | Relying on `tryEval` to catch builtin type/parse errors | Validate inputs explicitly with `builtins.isString`, `builtins.isAttrs`, or `lib.types` |
| Subtle regex mismatch in string parsers | Using non-ERE extensions in `builtins.match` | Stick strictly to POSIX ERE (`[0-9]`, `^`, `$`, `(group)`); avoid `\d`, `\w`, or lazy quantifiers `+?` |

> [!TIP]
> Treat [evaluator internals](01-evaluator.md) and [alternative evaluators](14-alternative-evaluators-lix-tvix-snix.md) as complementary references: pin one evaluator per fleet or CI pipeline in your `devShell`, and run conformance checks whenever upgrading across major Nix or Lix releases.
