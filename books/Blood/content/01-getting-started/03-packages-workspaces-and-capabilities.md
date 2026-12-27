# Packages, Workspaces & Capability Grants

Blood organizes code into **packages** (`package.blood`) and multi-package **workspaces** (`workspace.blood`). Unlike ecosystems where any transitive dependency can silently open sockets, read environment variables, or invoke C code, Blood enforces **capability grants and FFI boundaries directly in the package manifest**.

## Package Naming & Namespace Confinement

Every Blood package has a lowercase dot-separated name (for example `url`, `url.parse`, or `sql.sqlite`). Reserved root names such as `std` and `blood` cannot be claimed by external packages.

Starting in v0.0.23, external packages are strictly confined to their declared namespace:

- Add `namespace <pkg>` to package files that omit it so every `pub` and `priv` declaration stays scoped to that package.
- Sibling packages in a workspace must be listed explicitly in `deps` or `test_deps` to use scoped dot-calls across package boundaries.
- External callers cannot read another package's `priv` struct fields (enforced with `sealed_field_read` in v0.0.22+).

## Adding & Locking Dependencies (`blood pkg`)

Use `blood pkg` to add first-party Blood packages or Git dependencies and keep `package.lock` synchronized:

```bash
# Add first-party packages from the Blood distribution
blood pkg add http
blood pkg add html
blood pkg add sql
blood pkg add sql.sqlite

# Fetch and update locked dependencies
blood pkg fetch
blood pkg update
```

In `package.blood`, a first-party dependency uses `source: .Blood` (omit `source` only when referencing another member inside the same `workspace.blood`):

```blood
Dep { name: "html", source: .Blood }
```

## Explicit Capability & FFI Grants

Blood makes dependency privileges auditable at the manifest level:

- **Capability grants (`caps`):** Packages that perform I/O or networking declare the capabilities they need. For example, `pkg/quic` declares `[.Net, .Clock, .Fs]`, so consumers must grant `.Fs` alongside `.Net` and `.Clock` on their `Dep` entry.
- **Native FFI opt-in (`allow_ffi: true`):** Pure-Blood packages contain zero `unsafe` blocks. Any dependency that links native C/system libraries (such as `ui.app` or `pkg/tui`) requires explicit `allow_ffi: true` on its `Dep` line.
- **Bounded `@derive` helpers (v0.0.24):** External `@derive` code generators that invoke helpers with `needs` are constrained by the writer package's declared grants.
- **Hardened linker rpaths (v0.0.23+):** Relative `-Wl,-rpath,lib` flags are refused; native links must use a system library directory or `@loader_path` / `@executable_path` / `@rpath` in a macOS `Link` section.

## Compiler Pinning & Offline CI Builds

Projects pin a specific compiler version in `package.blood`, and Blood automatically fetches the pinned version when needed. For reproducible CI pipelines:

```bash
# Enforce locked dependencies + offline mode while keeping the local build cache active
blood check --frozen

# Enforce a strictly read-only store
blood check --read-only-store

# Override an older checkout pin explicitly for trusted repositories
BLOOD_TOOLCHAIN=local blood test
```

> [!WARNING]
> **Git Dependency Hardening (v0.0.23+):** Blood disables Git `replace` refs when fetching external dependencies to prevent history spoofing, and locks packages under `~/.cache/blood/v1/pkgs/`.

## Upgrading Pre-Alpha Projects with `blood rewrite`

Because pre-alpha 0.x releases introduce breaking API and syntax changes, Blood ships mechanical codemods directly in the compiler:

```bash
# Run single-file surface passes (idempotent)
blood rewrite --pass namespace-semicolon
blood rewrite --pass explicit-visibility
blood rewrite --pass bare-match-variant
blood rewrite --pass callable-type
blood rewrite --pass attribute-syntax

# Migrate an entire project between releases (preview, then apply)
blood rewrite --to 0.0.24 --from 0.0.23
blood rewrite --to 0.0.24 --from 0.0.23 --apply --allow-dirty
```

## Next Steps

Move to [Part 2: Language Foundations & Refinement Types](../02-language-foundations/01-values-types-and-control-flow.md) to master Blood's syntax, types, generics, traits, and `where` refinements.
