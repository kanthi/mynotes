---
title: Modern Nix CLI
---

# Modern Nix CLI

The unified `nix` CLI organizes all operations under a consistent `<noun> <verb>` command structure and integrates directly with flakes, installables, and structured JSON output. Although `nix-command` and `flakes` remain gated behind `experimental-features` in `nix.conf` for historical backward-compatibility reasons, they are the standard production interface across modern Nix, Lix, and NixOS deployments.

## Enabling the modern CLI

Ensure `/etc/nix/nix.conf` (or `~/.config/nix/nix.conf`) enables both features:

```text
experimental-features = nix-command flakes
```

On NixOS, set this declaratively in `configuration.nix`:

```nix
nix.settings.experimental-features = [ "nix-command" "flakes" ];
```

Verify with `nix --version` and `nix flake --help`.

## Installables and flake references

Modern commands operate on **installables**—references of the form `<flake-ref>#<attr-path>`:

- `nixpkgs#ripgrep` — resolves `packages.<currentSystem>.ripgrep` from the `nixpkgs` registry entry.
- `.#default` — resolves `packages.<currentSystem>.default` from the flake in the current directory.
- `github:NixOS/nixpkgs/nixos-25.11#jq` — pins to a specific upstream branch or commit.
- `path:.#myPkg` — reads the current directory directly without requiring Git tracking (useful only for quick local experiments).

## Core workflow commands

### `nix eval`: inspecting values without building

`nix eval` evaluates Nix expressions and prints the result without realizing derivations unless IFD is triggered:

```bash
# Evaluate a flake package version as raw text
nix eval --raw nixpkgs#ripgrep.version

# Inspect a NixOS host configuration attribute as JSON
nix eval --json .#nixosConfigurations.web01.config.networking.firewall.allowedTCPPorts
```

### `nix build`: realizing derivations

`nix build` evaluates and builds an installable, creating a `./result` symlink in the working directory that acts as a garbage-collection root:

```bash
# Build and print the store path without creating ./result
nix build nixpkgs#hello --no-link --print-out-paths

# Build with full build logs streamed to stderr
nix build .#my-service -L
```

### `nix shell`, `nix develop`, and `nix run`

These three commands serve distinct purposes and are frequently confused:

| Command | Purpose | Environment Setup |
| :--- | :--- | :--- |
| `nix shell` | Put runtime binaries on `PATH` | Adds `bin/` of specified packages to `$PATH`; no compiler hooks |
| `nix develop` | Enter a derivation's build environment | Loads `nativeBuildInputs`, `buildInputs`, `shellHook`, `CC`, `PKG_CONFIG_PATH` |
| `nix run` | Execute a package's main binary | Runs `meta.mainProgram` or `apps.<system>.<name>` directly |

```bash
# Ad-hoc CLI tools without modifying system state
nix shell nixpkgs#jq nixpkgs#yq-go --command jq --version

# Enter project devShell defined in ./flake.nix
nix develop

# Run an application with arguments passed after '--'
nix run nixpkgs#cowsay -- "Declarative builds"
```

## Store inspection and debugging

Modern `nix` provides first-class introspection for closures, build logs, and binary caches:

```bash
# Measure total closure size of a build output
nix path-info -Sh ./result

# Explain why a specific dependency is pulled into a closure
nix why-depends ./result nixpkgs#openssl

# Compare two system generations or build outputs package-by-package
nix store diff-closures /nix/var/nix/profiles/system-41-link /nix/var/nix/profiles/system-42-link

# Read the build log of a derivation (local or from cache.nixos.org)
nix log nixpkgs#hello

# Search nixpkgs (cached locally after first run)
nix search nixpkgs ripgrep
```

### Copying closures to remote hosts

`nix copy` transfers a closure directly over SSH or to an S3-compatible binary cache without intermediate tarballs:

```bash
nix copy --to ssh://builder@10.0.0.15 ./result
```

## Failure modes and operational traps

- **Untracked files invisible in Git repos**: When `flake.nix` lives inside a Git repository, `nix build` and `nix eval` ignore untracked files. Creating `new-module.nix` and referencing it in `flake.nix` fails with `path '.../new-module.nix' does not exist` until you run `git add -N new-module.nix` (or `git add`).
- **Dangling `./result` symlinks**: Every `nix build` without `--no-link` creates `./result`, which registers an indirect GC root in `/nix/var/nix/gcroots/auto/`. Old `./result` symlinks left in project directories silently prevent `nix store gc` from reclaiming gigabytes of old builds.
- **Using `nix shell` for compilation**: Running `nix shell nixpkgs#gcc nixpkgs#openssl` puts `gcc` on `PATH` but does not configure `NIX_CFLAGS_COMPILE` or `PKG_CONFIG_PATH` for `openssl`. Use `nix develop` (or `nix shell` only for standalone CLI binaries).
- **Imperative drift with `nix profile`**: `nix profile install` mutates per-user imperative state outside version control. Reserve it for temporary experiments; manage persistent tools via `devShells`, Home Manager, or NixOS `environment.systemPackages`.

## Related chapters

- [Flakes and project devShells](08-flakes-devshell.md)
- [Classic CLI literacy](09-classic-cli-literacy.md)
- [Derivations as an idea](06-derivations.md)

## Inspecting store usage and builds

Nix-specific inspection tools can answer different questions: `nix-tree` explores a closure's dependency graph, `nix-du` helps identify store paths consuming disk, and `nix-top` shows build activity and resource use. These complement the built-in `nix path-info`, `nix why-depends`, and garbage-collection tools. Prefer the built-in command when it already answers the question; use a visual explorer when the dependency graph or storage attribution is hard to understand. Reference: [Nix store inspection tools](https://flox.dev/blog/level-up-your-nix-experience-with-this-trio-of-tasty-tools/).
