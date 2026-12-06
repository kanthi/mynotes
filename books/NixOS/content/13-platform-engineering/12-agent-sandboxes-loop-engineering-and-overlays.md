---
title: AI Agent Sandboxes, Loop Engineering, and Universal Overlays
---

# AI Agent Sandboxes, Loop Engineering, and Universal Overlays

Autonomous coding agents execute arbitrary shell commands, edit source files, and iterate against compilers and test suites in tight loops. Running those loops directly on a developer workstation or shared CI runner exposes SSH keys, cloud credentials, and host state to prompt-injected or hallucinated commands, while non-deterministic host toolchains cause agents to burn iterations debugging missing libraries instead of application logic.

Nix solves both halves of the problem: it provisions a **hermetic, bit-identical toolchain** for the agent and pairs cleanly with Linux namespace isolation (`bubblewrap`, `systemd-run`, or microVMs) and **universal overlays** for safe, testable patch iteration.

## Why Coding Agents Need Nix-Backed Sandboxes

An effective agent sandbox enforces three boundaries simultaneously:

1. **Filesystem Isolation**: The agent can read `/nix/store` (immutable, read-only) and read/write **only** its assigned workspace (typically an isolated `git worktree`). Home directories (`~/.ssh`, `~/.aws`, `~/.config/gh`), `/etc/shadow`, and sibling repositories are completely absent from the mount namespace.
2. **Environment & Credential Stripping**: Inherited shell variables (`AWS_SECRET_ACCESS_KEY`, `GITHUB_TOKEN`, `OPENAI_API_KEY`) are cleared with `env -i`. API calls to model providers happen *outside* the sandbox in the host harness, never inside the agent's shell.
3. **Resource & Process Containment**: Memory, CPU, PID count, and wall-clock time are capped at the kernel cgroup level so an infinite loop or runaway `cargo build` cannot OOM-kill the host.

> [!IMPORTANT]
> Never mount `/nix/var/nix/daemon-socket/socket` into an untrusted agent sandbox. Access to `nix-daemon` allows a user (if in `trusted-users`) or a cleverly crafted fixed-output derivation to trigger network fetches or consume unbounded host disk and CPU outside the agent's namespace. Pre-build the `devShell` closure on the host and mount only `/nix/store` read-only.

## Building a Hermetic Bubblewrap (`bwrap`) Agent Sandbox

The following Nix expression builds a self-contained `agent-sandbox` wrapper using `bubblewrap` (`pkgs.bubblewrap`) and a pre-realized `devShell` toolchain. Because the toolchain paths are baked into the wrapper's closure, the agent never needs to invoke `nix` or contact `nix-daemon` inside the sandbox.

```nix
# nix/agent-sandbox.nix
{ pkgs, devShellInputs }:

let
  agentEnv = pkgs.buildEnv {
    name = "agent-toolchain";
    paths = devShellInputs ++ [
      pkgs.bashInteractive
      pkgs.coreutils
      pkgs.git
      pkgs.ripgrep
      pkgs.jq
    ];
  };
in
pkgs.writeShellApplication {
  name = "agent-sandbox";
  runtimeInputs = [ pkgs.bubblewrap pkgs.coreutils ];

  text = ''
    set -euo pipefail

    if [ "$#" -lt 2 ]; then
      echo "Usage: agent-sandbox <workspace-dir> <command> [args...]" >&2
      exit 2
    fi

    WORKSPACE="$(realpath "$1")"
    shift

    if [ ! -d "$WORKSPACE" ]; then
      echo "Error: workspace directory does not exist: $WORKSPACE" >&2
      exit 1
    fi

    exec bwrap \
      --unshare-all \
      --share-net \
      --die-with-parent \
      --new-session \
      --clearenv \
      --setenv PATH "${agentEnv}/bin" \
      --setenv HOME "/tmp/agent-home" \
      --setenv TERM "xterm-256color" \
      --setenv SSL_CERT_FILE "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt" \
      --ro-bind /nix/store /nix/store \
      --dir /tmp \
      --dir /tmp/agent-home \
      --dir /var/tmp \
      --proc /proc \
      --dev /dev \
      --ro-bind /etc/resolv.conf /etc/resolv.conf \
      --bind "$WORKSPACE" /workspace \
      --chdir /workspace \
      "$@"
  '';
}
```

### Tightening Network Egress

In the example above, `--share-net` is included only if the workspace tests require localhost or registry access. For pure offline compile-and-test loops (Rust with vendored crates, Go with `-mod=vendor`, Python with Nix-packaged dependencies), **remove `--share-net`** so `--unshare-all` creates an empty network namespace with only `lo` (`127.0.0.1`). That eliminates data exfiltration over DNS or HTTP entirely.

If the agent genuinely needs controlled HTTP access (for example, hitting an internal mock API), keep `--unshare-all` without `--share-net` and bind-mount a Unix domain socket connected to a host-side authenticating HTTP proxy (`socat` or `envoy`) into `/tmp/proxy.sock`.

### Enforcing cgroup Resource Limits

Wrap `agent-sandbox` with `systemd-run --user --scope` so every agent invocation is bounded by cgroup v2 limits:

```bash
systemd-run --user --scope \
  -p MemoryMax=4G \
  -p TasksMax=256 \
  -p CPUQuota=200% \
  -- ./result/bin/agent-sandbox /tmp/wt-fix-123 bash -c "pytest -q"
```

## Loop Engineering: Deterministic Verify-Repair Cycles

An autonomous coding loop succeeds or fails based on the quality and latency of its feedback signal. Treating Nix as the **control plane for the verification loop** keeps each iteration fast, bounded, and reversible.

### Designing the Loop Architecture

Structure every automated verify-repair cycle around four invariants:

1. **Pre-Materialized Toolchain**: Build `agentEnv` once before the loop starts. Never run `nix develop` inside every iteration—evaluation overhead adds seconds per turn and requires daemon access.
2. **Worktree Isolation**: Create a dedicated `git worktree` per task (`git worktree add /tmp/wt-$TASK_ID -b agent/$TASK_ID`) so failed edits never touch the user's primary checkout.
3. **Bounded Verification Gates**: Run a deterministic check script with strict timeouts and truncated output so massive compiler logs do not overflow the model's context window:

```bash
#!/usr/bin/env bash
set -euo pipefail

TIMEOUT_SECS="${TIMEOUT_SECS:-120}"
LOG_FILE="$(mktemp)"
trap 'rm -f "$LOG_FILE"' EXIT

if timeout -k 10s "$TIMEOUT_SECS" "$@" >"$LOG_FILE" 2>&1; then
  echo "PASS: $*"
  tail -n 20 "$LOG_FILE"
else
  rc=$?
  echo "FAIL (exit=$rc): $*"
  tail -n 80 "$LOG_FILE"
  exit "$rc"
fi
```

4. **Atomic Checkpoints**: After each passing gate—or before an agent attempts a risky multi-file refactor—record a lightweight git commit or stash ref in the worktree so the harness can deterministically bisect or revert regressions.

## Universal Overlays for Agent-Driven Patching

When an agent is tasked with fixing a bug in a packaged dependency, modifying a compiler flag, or injecting instrumentation across a multi-service NixOS stack, editing upstream source files manually is fragile. Instead, expose a **universal overlay** from your flake so every consumer—local `devShells`, `nixosConfigurations`, `homeConfigurations`, and `checks`—inherits the exact same override.

### The Universal Overlay Flake Pattern

A universal overlay is a standard `final: prev:` function exported at `overlays.default` in `flake.nix` and applied uniformly when instantiating `pkgs`:

```nix
# flake.nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      universalOverlay = final: prev: {
        my-service = prev.my-service.overrideAttrs (old: {
          patches = (old.patches or []) ++ [
            ./patches/agent-fix-001.patch
          ];
        });
      };

      pkgs = import nixpkgs {
        inherit system;
        overlays = [ universalOverlay ];
      };
    in
    {
      overlays.default = universalOverlay;

      devShells.${system}.default = pkgs.mkShell {
        packages = [ pkgs.my-service pkgs.go pkgs.golangci-lint ];
      };

      checks.${system}.integration = pkgs.testers.runNixOSTest {
        name = "my-service-agent-patch-test";
        nodes.server = {
          nixpkgs.overlays = [ universalOverlay ];
          services.my-service.enable = true;
        };
        testScript = ''
          server.wait_for_unit("my-service.service")
          server.succeed("curl -sf http://localhost:8080/healthz")
        '';
      };
    };
}
```

### How Agents Use Overlays Without Forking Nixpkgs

This pattern decouples **patch generation** from **system integration**:

- The agent works inside a `bwrap` sandbox on a local checkout of `my-service`, iterating with fast native `go test` / `cargo test` commands.
- Once tests pass, the harness exports `git diff > patches/agent-fix-001.patch` into the infrastructure flake.
- On the host (outside the sandbox), CI runs `nix flake check`, which rebuilds `my-service` through `universalOverlay` and boots the full `nixosTest` VM to verify the patched binary against systemd units, firewall rules, and neighboring services before any human reviews the PR.

## Failure Modes and Hardening

### Credential Leakage via Git Remotes or Env Files

Agents frequently read `.env`, `.npmrc`, `.netrc`, or `.git/config` URLs containing embedded personal access tokens (`https://x-access-token:...@github.com/...`). Before mounting a `git worktree` into `/workspace`:

- Strip credentialed remotes from the worktree's git config or mount `.git` read-only if the agent only needs `git diff` and `git status`.
- Scan and exclude `.env*` files by bind-mounting `/dev/null` over sensitive paths inside `bwrap` (e.g., `--ro-bind /dev/null /workspace/.env`).

### Impure Evaluator Escape via `import-from-derivation`

If you do grant an agent restricted `nix` evaluation capabilities in a separate builder tier, disable `allow-import-from-derivation` (`nix.settings.allow-import-from-derivation = false`) and enforce `restrict-eval = true` with explicit `allowed-uris`. Otherwise, an agent-crafted `flake.nix` can invoke `builtins.readFile` on host paths during evaluation or trigger arbitrary builds at evaluation time.

### Infinite Repair Loops and Cost Runaways

Without a hard iteration budget and circuit breaker, an agent encountering a flaky test or a missing sandbox capability (like `ENOSPC` or missing network) will repeatedly rewrite working code to "fix" an environmental error. Always classify exit codes in the loop harness: differentiate **environment/sandbox failures** (missing binary, timeout, OOM `137`) from **code/test failures**, and abort the loop immediately on environment errors.
