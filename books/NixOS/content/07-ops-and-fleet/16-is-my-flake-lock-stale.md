---
title: Is My flake.lock Stale? Lock Age, Branch Distance and End-of-Life Branches
---

# Is My flake.lock Stale? Lock Age, Branch Distance and End-of-Life Branches

A `flake.lock` file guarantees bit-for-bit evaluation reproducibility, which also means it freezes every vulnerability and bug present at the moment it was written. Asking "is my `flake.lock` stale?" is not a single check; it is three separate operational questions—lock age, upstream branch distance, and branch end-of-life (EOL)—plus a fourth hidden failure mode where transitive inputs silently pin a second, un-updated copy of `nixpkgs`.

![Three separate staleness questions for a NixOS flake.lock, distinguishing lock age, upstream branch distance, end-of-life release branches, and duplicate nixpkgs inputs](../../images/diagram-nixos-flake-lock-freshness.svg)

## The three dimensions of lock staleness

| Dimension | What it measures | Failure mode if ignored |
| :--- | :--- | :--- |
| **Lock age** | Elapsed time since the locked commit's `lastModified` timestamp | Missing routine CVE backports and CA certificate updates |
| **Branch distance** | Commits or Hydra channel builds between your locked `rev` and the upstream branch tip | Drift from binary cache (`cache.nixos.org`) or large, risky catch-up jumps |
| **End-of-life (EOL) branch** | Whether the tracked branch (e.g., `nixos-24.11`) still receives backports | Zero security updates even if you run `nix flake update` daily |

A lock file committed two hours ago is still dangerously stale if it tracks an EOL release branch, because `nix flake update` only advances along the branch URL declared in `flake.nix`.

## Inspecting lock age with nix flake metadata and jq

Every locked input in `flake.lock` records a Unix epoch `lastModified` timestamp and a Git `rev`. Inspect all inputs quickly using `nix flake metadata`:

```bash
nix flake metadata --json | jq -r '
  .locks.nodes
  | to_entries[]
  | select(.value.locked != null)
  | [
      .key,
      (.value.original.ref // .value.locked.type),
      (.value.locked.rev[0:10] // "-"),
      ((now - .value.locked.lastModified) / 86400 | floor | tostring + "d ago")
    ]
  | @tsv
' | column -t
```

This prints each node name, tracked branch, short commit hash, and age in days:

```text
nixpkgs             nixos-25.11     a1b2c3d4e5  4d ago
home-manager        release-25.11   9f8e7d6c5b  6d ago
disko               latest          1122334455  19d ago
nixpkgs_2           nixos-unstable  778899aabb  94d ago
```

Look closely at the last line (`nixpkgs_2`): an older, un-followed `nixpkgs` node has entered the lock graph.

## Measuring upstream branch distance

Lock age alone does not tell you how much has changed upstream. On `nixos-unstable`, 7 days can represent over 1,500 commits; on a stable release branch, 7 days may be 40 targeted backports.

Check how far your locked `nixpkgs` commit is behind the current channel tip using `git` or the GitHub API:

```bash
LOCKED_REV=$(jq -r '.nodes.nixpkgs.locked.rev' flake.lock)
BRANCH=$(jq -r '.nodes.nixpkgs.original.ref // "nixos-unstable"' flake.lock)

# Compare against the current channel head via GitHub API
curl -fsSL "https://api.github.com/repos/NixOS/nixpkgs/compare/${LOCKED_REV}...${BRANCH}" \
  | jq '{status, ahead_by, behind_by}'
```

> [!IMPORTANT]
> Do not update `nixpkgs` to raw `master` on production NixOS hosts. Always track a Hydra-tested channel branch (`nixos-25.11`, `nixos-25.11-small`, or `nixos-unstable`) so packages and closures are already built and signed in `cache.nixos.org`.

## Detecting end-of-life release branches

NixOS cuts a new stable release every six months (May and November, e.g., `25.05`, `25.11`, `26.05`), and each stable branch is supported for approximately seven months—leaving roughly a one-month overlap window to upgrade after the next release ships.

Once a branch reaches EOL, Hydra stops advancing the channel and security backports cease. Verify your tracked branch in `flake.nix`:

```nix
inputs = {
  # Active stable release branch
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  home-manager = {
    url = "github:nix-community/home-manager/release-25.11";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

In CI, you can enforce freshness and EOL policies automatically with Determinate Systems' `flake-checker` (available in `pkgs.flake-checker`):

```bash
# Fails if nixpkgs is older than 30 days, on an EOL branch, or duplicated
nix run nixpkgs#flake-checker -- --max-age 30
```

## Eliminating the hidden second nixpkgs

When you add a third-party flake such as `disko`, `deploy-rs`, or `sops-nix` without overriding its `nixpkgs` input, Nix locks that dependency's own `nixpkgs` revision as `nixpkgs_2`, `nixpkgs_3`, and so on. That causes three problems:

1. **Unpatched transitive packages**: Updating your top-level `nixpkgs` leaves `nixpkgs_2` frozen at an older, potentially vulnerable revision.
2. **Duplicate evaluation memory**: The Nix evaluator imports `nixpkgs` multiple times, increasing evaluation time and RAM usage.
3. **Closure bloat**: Hosts end up storing two versions of `glibc`, `openssl`, and `bash`.

Audit `flake.lock` for duplicate `nixpkgs` nodes:

```bash
jq '[.nodes | to_entries[] | select(.value.locked.repo == "nixpkgs") | .key]' flake.lock
```

If this array contains more than one entry, add `inputs.nixpkgs.follows = "nixpkgs";` to every input that declares its own `nixpkgs`:

```nix
inputs = {
  nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";

  disko = {
    url = "github:nix-community/disko";
    inputs.nixpkgs.follows = "nixpkgs";
  };

  sops-nix = {
    url = "github:Mic92/sops-nix";
    inputs.nixpkgs.follows = "nixpkgs";
  };
};
```

Then regenerate the lockfile and verify only one `nixpkgs` node remains:

```bash
nix flake lock --recreate-lock-file
# Or update only the newly followed inputs:
nix flake update disko sops-nix
```

> [!WARNING]
> Forcing `inputs.nixpkgs.follows` on a flake that depends on an exact `nixos-unstable` feature (for example, a bleeding-edge Rust toolchain or a custom NixOS module API) can break evaluation when followed to an older stable `nixpkgs`. Pin a separate `nixpkgs-unstable` input for those tools and follow *that* intentionally rather than letting an unmonitored `nixpkgs_2` drift silently.

## Targeted updates vs full lock updates

Running `nix flake update` with no arguments advances every input simultaneously, making regressions harder to bisect. In production, update inputs deliberately:

```bash
# Routine security update: advance only nixpkgs
nix flake update nixpkgs

# Inspect the closure delta before deploying (see 15c-nix-diff-between-revisions.md)
nixos-rebuild build --flake .#prod-01
nix store diff-closures /run/current-system ./result
```

Commit `flake.lock` updates separately from module refactors so any regression can be reverted cleanly with `git revert` without undoing configuration work.
