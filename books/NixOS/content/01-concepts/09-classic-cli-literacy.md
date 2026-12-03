---
title: Classic CLI literacy
---

# Classic CLI literacy

Classic Nix commands (`nix-build`, `nix-shell`, `nix-store`, `nix-collect-garbage`, `nix-instantiate`) predate the unified `nix` CLI and flakes. Even in flake-first 2025–2026 environments, you still encounter them daily: legacy repositories use `default.nix` and `shell.nix`, standalone scripts rely on `nix-shell` shebangs, and critical store maintenance tasks—such as pruning old profile generations before garbage collection—still depend on classic tools.

## Classic-to-modern command translation

| Classic Command | Modern Equivalent | Notes |
| :--- | :--- | :--- |
| `nix-build -A hello` | `nix build nixpkgs#hello` | Classic reads `default.nix` and `NIX_PATH` |
| `nix-shell -p jq` | `nix shell nixpkgs#jq` | Classic enters a full build-env subshell; `nix shell` only sets `PATH` |
| `nix-shell` | `nix develop` | Classic reads `shell.nix` / `default.nix`; modern reads `flake.nix` |
| `nix-instantiate --eval` | `nix eval` | Evaluates expressions without realizing derivations |
| `nix-env -iA nixpkgs.jq` | `nix profile install nixpkgs#jq` | Both mutate imperative user profiles (avoid for system config) |
| `nix-channel --update` | `nix flake update` | Channels are global mutable state; `flake.lock` is per-repo |
| `nix-store --gc` | `nix store gc` | Deletes unreferenced store paths only |
| `nix-collect-garbage -d` | `nix profile wipe-history` + `nix store gc` | Classic `-d` deletes old profile generations across the system |

## Classic tools still used in production

### `nix-collect-garbage -d`

`nix store gc` deletes only store paths with zero GC roots. Because every `nixos-rebuild switch` and `home-manager switch` keeps a numbered generation symlink under `/nix/var/nix/profiles/`, `nix store gc` alone reclaims almost nothing on an active machine.

```bash
# Delete all non-current generations for the current user, then GC
nix-collect-garbage -d

# Delete old NixOS system generations (requires root), then GC
sudo nix-collect-garbage -d
```

For finer retention (for example, keeping the last 14 days of rollback generations), use `--delete-older-than 14d` instead of `-d`.

### `nix-store --verify` and `--optimise`

After an unexpected power loss or filesystem corruption, verify store integrity against the SQLite database in `/nix/var/nix/db/db.sqlite`:

```bash
# Check store path hashes and re-fetch/repair corrupted paths from substituters
sudo nix-store --verify --check-contents --repair

# Deduplicate identical files across store paths using hard links
sudo nix-store --optimise
```

### `nix-shell` shebang scripts

Standalone executable scripts without a surrounding `flake.nix` often use `nix-shell` as an interpreter so any Linux or macOS host with Nix can run them with pinned dependencies:

```bash
#!/usr/bin/env nix-shell
#!nix-shell -i bash -p curl jq

set -euo pipefail
curl -fsSL https://api.github.com/zen | jq -R .
```

> [!NOTE]
> The modern equivalent `#!/usr/bin/env -S nix shell nixpkgs#curl nixpkgs#jq --command bash` exists, but `nix-shell` shebangs remain far more portable across older `env` implementations that lack `-S`.

## Channels and `NIX_PATH`

Classic commands resolve angle-bracket imports such as `import <nixpkgs> {}` by searching `NIX_PATH`:

```bash
echo "$NIX_PATH"
# nixpkgs=/nix/var/nix/profiles/per-user/root/channels/nixos:nixos-config=/etc/nixos/configuration.nix
```

On flake-based NixOS systems, channels are obsolete, yet third-party tools or `nix-shell -p` may still look up `<nixpkgs>`. Pin `nix.nixPath` to your flake's `nixpkgs` input in `configuration.nix` so classic and modern commands evaluate against the exact same revision:

```nix
{ inputs, ... }:
{
  nix.nixPath = [ "nixpkgs=${inputs.nixpkgs}" ];
}
```

## Failure modes

- **Mixing `nix-env` and `nix profile`**: Installing packages with `nix-env -i` and then running `nix profile install` fails with a profile manifest format conflict (`profile ... is incompatible with nix-env`). Pick one—or better, remove both and manage packages declaratively.
- **Forgetting `sudo` on `nix-collect-garbage -d`**: Running `nix-collect-garbage -d` as an unprivileged user cannot delete `/nix/var/nix/profiles/system-*-link`, leaving old kernels and system closures intact. Always run it with `sudo` when reclaiming system disk space.
- **Running `nix-build` in a flake directory**: `nix-build` ignores `flake.nix` completely and fails with `opening file '.../default.nix': No such file or directory` unless a `flake-compat` shim exists.

## Related chapters

- [Modern Nix CLI](07-modern-cli.md)
- [Flakes and project devShells](08-flakes-devshell.md)
- [Store and closures](02-store-and-closures.md)
