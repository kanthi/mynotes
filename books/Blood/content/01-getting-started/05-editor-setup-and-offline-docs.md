# Editor Setup, Offline Docs & Package Capabilities

A smooth Blood workflow combines fast editor feedback, built-in offline documentation, and explicit control over what every dependency is allowed to touch on your machine.

## Editor & Language Server Setup

Blood ships with language-server support and syntax grammars for the four most common editors:

| Editor | What to Configure | Key Capabilities |
| :--- | :--- | :--- |
| **VS Code / Cursor** | Install the Blood extension and point it to `~/.blood/bin/blood` | Syntax highlighting, inline diagnostics, go-to-definition, hover types |
| **Zed** | Enable the Blood language extension and register the Blood LSP binary | Native tree-sitter highlighting, fast symbol search, inline errors |
| **Neovim** | Register `blood lsp` in your `nvim-lspconfig` or `vim.lsp.config` setup | Code completion, hover docs, diagnostic virtual text, formatting |

Always verify that your editor's `PATH` includes `~/.blood/bin` (macOS/Linux) or `%LOCALAPPDATA%\Programs\Blood\bin` (Windows). If your editor launches from a GUI dock without reading shell profiles, set the explicit binary path in editor settings.

## Offline Documentation with `blood guide`

You do not need internet access to look up syntax, standard library APIs, or compiler diagnostics. Blood embeds its official reference directly inside the CLI:

```bash
# Minimal package structure and overview
blood guide overview

# Core language syntax (enums, match, interpolation, ownership)
blood guide language

# Search standard library modules and signatures
blood guide std
```

Combine `blood guide` with `blood check`, `blood lint`, and `blood test` after every small edit to tighten your feedback loop.

## Platform Prerequisites & Toolchain Pinning

- **macOS:** Apple silicon running macOS 15+ with Xcode Command Line Tools (`xcode-select --install`).
- **Linux:** `glibc 2.27+` and `Clang 16+` on x86-64 or Arm64.
- **Windows:** Experimental native x86-64 support requiring the C++ Desktop workload and Windows SDK (`pwsh -File install.ps1 -Version 0.0.25`).

Because Blood is pre-1.0, pin your compiler version in `package.blood` (`toolchain`). On macOS and Linux, the CLI automatically resolves the pinned toolchain; run `blood update` to upgrade your global binary, or set `BLOOD_TOOLCHAIN=local` temporarily when previewing migrations (`blood pkg update && blood rewrite --to 0.0.24 --from 0.0.23` before passing `--apply`).

### Native vs. VM Test Engine (`blood test`)

In Blood `0.0.25`, `blood test` automatically chooses the right execution engine. If you force `--engine vm` on a test that invokes host effects (even `std.sys.MemFs` through `std.sys.Fs`), the VM stops with:

```text
host effects require native execution
```

Use plain `blood test` (or `blood test --release`) so the compiler runs host-effect tests on the native engine automatically.

## Package Manifests, Workspaces & Capability Approvals

Blood v0.0.25 requires no central package registry: first-party packages resolve directly from the compiler release (`source: .Blood`), while community packages resolve from Git tags or 40-character commit SHAs:

```bash
# Add a first-party package from the compiler release
blood pkg add csv
blood pkg lock
blood pkg why csv

# Pin a community library by Git tag or exact 40-char commit SHA
blood pkg add github:owner/repo@v1.0.0
```

### Pure (`caps: []`) vs. Host-Capable Manifests

When a package requests host access (`.Env`, `.Fs`, `.Net`, `.Clock`) or native FFI (`allow_ffi: true`), `blood pkg add` pauses and asks for explicit approval before editing `package.blood`. Compare a zero-capability in-memory package against one that walks the filesystem:

```blood
// Pure package: zero host capabilities granted
Package {
    name: "hello"
    caps: []
    deps: [
        Dep { name: "yaml", source: .Blood }
        Dep { name: "fuzzy", source: .Blood }
        Dep { name: "syntax", source: .Blood }
    ]
}
```

```blood
// Host-capable package: explicit .Env, .Fs, and FFI approval for walk
Package {
    name: "hello"
    caps: [.Env, .Fs]
    deps: [
        Dep { name: "walk", source: .Blood, caps: [.Env, .Fs], allow_ffi: true }
    ]
}
```

- **`caps: []` (explicit empty list):** Grants **zero** host capabilities—ideal for parsers, rankers, and template engines.
- **Omitted `caps` field:** Leaves that package manifest without an explicit host capability cap, so inspect both direct and transitive grants in `package.lock`.
- **`workspace.blood`:** Groups multi-package repositories using explicit members or glob patterns (`packages/*`, `examples/*`).

## First-Party Package Map

Blood's release bundles official packages across core domains so small tools rarely need external dependencies:

| Domain | Official Packages |
| :--- | :--- |
| **Web & RPC** | `http`, `grpc`, `jsonrpc`, `html`, `md`, `mcp` |
| **Data & Storage** | `csv`, `yaml`, `sql`, `bsqlite`, `pg`, `redis`, `kv`, `arrow`, `pdf`, `regex`, `fuzzy`, `syntax`, `walk` |
| **Terminal & UI** | `tui`, `terminal`, `ansi`, `pty`, `vt`, `ui`, `ui.app`, `ui.desktop`, `ui.tokens`, `ui.terminal`, `motion`, `mermaid` |
