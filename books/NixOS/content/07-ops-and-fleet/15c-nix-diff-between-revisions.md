# Diffing NixOS configurations between revisions

Activating a NixOS generation without inspecting what changed inside its store closure leaves operators blind to silent kernel bumps, unintended `systemd` unit restarts, and transitive dependency rebuilds. NixOS system configurations are content-addressed directory trees in `/nix/store`, which means you can compute exact package, kernel, unit, and derivation diffs between any two revisions before a single service restarts.

## Building without activating

To compare the currently running system (`/run/current-system`) against a candidate configuration, build the candidate `toplevel` derivation without switching:

```bash
# Build the candidate system closure into ./result
nixos-rebuild build --flake .#web-01
```

To compare two arbitrary Git revisions (for example, `main` vs a feature branch) without checking out both trees manually, use `git worktree` or flake Git references:

```bash
# Build the baseline revision into ./result-old
nix build "git+file://$PWD?ref=main#nixosConfigurations.web-01.config.system.build.toplevel" -o result-old

# Build the candidate revision into ./result-new
nix build ".#nixosConfigurations.web-01.config.system.build.toplevel" -o result-new
```

> [!TIP]
> Passing `-o result-old` and `-o result-new` creates distinct GC root symlinks so `nix store gc` will not delete either closure while you inspect them, and prevents `nix build` from overwriting `./result`.

## Closure diffs with nix store diff-closures

`nix store diff-closures` is built into the modern `nix` CLI and compares the runtime dependency graphs of two store paths, reporting added, removed, and upgraded packages along with closure size deltas.

```bash
nix store diff-closures /run/current-system ./result
```

Typical output highlights version transitions and net disk impact:

```text
linux: 6.12.18 → 6.12.21, +12.4 KiB
nginx: 1.26.3 → 1.28.0, +412.0 KiB
openssl: 3.3.2 → 3.4.1, +88.0 KiB
postgresql: 16.6 → 16.8, -1.2 MiB
python3.12-urllib3: 2.2.3 → 2.3.0
```

You can also diff two historical system generations directly on a host:

```bash
nix store diff-closures \
  /nix/var/nix/profiles/system-41-link \
  /nix/var/nix/profiles/system-42-link
```

## Human-readable version diffs with nvd

While `nix store diff-closures` prints raw store-path deltas, `nvd` (Nix Version Diff) groups multiple outputs (`-bin`, `-dev`, `-man`, `-lib`) of the same package, categorizes upgrades vs downgrades vs hash-only rebuilds, and summarizes kernel and initrd changes.

Add `nvd` to your workstation or server profile (`pkgs.nvd`), or invoke it ephemerally:

```bash
nix run nixpkgs#nvd -- diff /run/current-system ./result
```

`nvd` prefixes each line with a status marker:

```text
<<< /run/current-system
>>> ./result
Version changes:
[U.]  #1  linux           6.12.18 -> 6.12.21
[U.]  #2  nginx           1.26.3 -> 1.28.0
[C.]  #3  systemd         257.3 -> 257.3 (hash changed)
Added packages:
[A+]  #1  btop            1.4.0
Removed packages:
[R-]  #1  htop            3.3.0
Closure size: 1842 -> 1845 paths (+3 paths, +14.2 MiB)
```

> [!NOTE]
> A `[C.]` entry (same version, different store hash) indicates a rebuild triggered by an upstream dependency, compiler flag, or NixOS module script change. When a core package like `systemd` or `glibc` shows `[C.]`, expect widespread service restarts during activation.

## Root-cause derivation diffs with nix-diff

When `nvd` reports an unexpected `[C.]` rebuild on a critical package, `nix store diff-closures` cannot tell you *why* the store hash changed. `nix-diff` inspects the underlying `.drv` files recursively to pinpoint the exact input derivation, environment variable, or build script line that diverged.

Obtain the `.drv` paths for both system closures and run `nix-diff`:

```bash
DRV_OLD=$(nix path-info --derivation ./result-old)
DRV_NEW=$(nix path-info --derivation ./result-new)

nix run nixpkgs#nix-diff -- "$DRV_OLD" "$DRV_NEW"
```

`nix-diff` walks the derivation graph and stops at the first differing leaf—for example, a changed `configureFlags` argument, a patched `.patch` file, or an updated `flake.lock` input hash.

## Inspecting /etc and systemd unit changes

Package diffs alone do not show configuration file changes in `/etc` or `systemd` unit overrides. Before switching, combine `nixos-rebuild dry-activate` with a recursive diff of the generated `/etc` trees inside the two closures.

First, run `dry-activate` on the target host to see which `systemd` units NixOS plans to stop, start, reload, or restart:

```bash
sudo nixos-rebuild dry-activate --flake .#web-01
```

Second, diff the declarative `/etc` symlinks and unit files between the two closures:

```bash
diff -ruN \
  <(ls -la /run/current-system/etc/systemd/system) \
  <(ls -la ./result/etc/systemd/system)
```

For deeper inspection of a specific unit or config file (such as `nginx.conf` or `sshd_config`), resolve the symlink target in each closure and diff the generated store files directly:

```bash
diff -u \
  "$(readlink -f /run/current-system/etc/ssh/sshd_config)" \
  "$(readlink -f ./result/etc/ssh/sshd_config)"
```

## Automating closure diffs in CI

In fleet repositories, running `nix store diff-closures` or `nvd` in pull-request CI gives reviewers an objective summary of every update before merging to `main`:

```bash
# Example CI step comparing base branch closure against PR head closure
nix build "git+file://$PWD?ref=$BASE_SHA#nixosConfigurations.web-01.config.system.build.toplevel" -o base-system
nix build ".#nixosConfigurations.web-01.config.system.build.toplevel" -o pr-system

nix store diff-closures ./base-system ./pr-system > closure-diff.txt
```

Attaching `closure-diff.txt` as a PR comment immediately surfaces unintended kernel upgrades, database major-version bumps, or unexpected closure bloat (such as pulling X11 or GCC into a headless server image) before deployment.
