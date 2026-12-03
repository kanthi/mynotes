---
title: Continuous Packaging Pipelines and AI Release Engineering
---

# Continuous Packaging Pipelines and AI Release Engineering

Running `nix flake check` on a single GitHub Actions runner works for a handful of packages, but collapses as soon as a repository grows to dozens of services, multiple target architectures, and NixOS VM integration tests. Production packaging pipelines separate **parallel DAG evaluation**, **cache-aware selective builds**, **automated update orchestration**, and **strict verification gates**—including bounded roles for AI-assisted triage and code generation.

## Parallel Evaluation and Cache-Aware Builds

Evaluating a large flake with `nix build .#pkgA .#pkgB` serializes evaluation in a single process and gives no visibility into which derivations are already cached. Modern Nix CI pipelines split evaluation from building using `nix-eval-jobs` or `nix-fast-build`.

`nix-eval-jobs` spawns worker processes to evaluate every attribute under `hydraJobs` or `packages` in parallel, emitting one JSON object per derivation with its `drvPath`, `outputs`, and `isCached` status against configured substituters:

```bash
nix-eval-jobs \
  --flake .#hydraJobs \
  --workers 4 \
  --max-memory-size 4096 \
  --check-cache-status
```

```json
{"attr":"x86_64-linux.acme-agent","attrPath":["x86_64-linux","acme-agent"],"drvPath":"/nix/store/abc...-acme-agent-1.2.0.drv","isCached":false,"outputs":{"out":"/nix/store/xyz...-acme-agent-1.2.0"},"system":"x86_64-linux"}
```

For single-runner or small-fleet CI, `nix-fast-build` wraps `nix-eval-jobs`, skips cached derivations, builds uncached ones concurrently, and pushes results to an Attic or Cachix binary cache:

```bash
nix-fast-build \
  --flake .#checks.x86_64-linux \
  --skip-cached \
  --no-nom \
  --attic-cache prod-cache
```

### Trust Boundaries on Untrusted Pull Requests

Never expose binary cache signing keys or push tokens to pull requests from forks or untrusted contributors. A malicious PR can execute arbitrary code inside `mkDerivation` (`buildCommand`) or abuse `impure` evaluation hooks if misconfigured.

Separate CI into two privilege tiers:

1. **PR Verification Tier (Untrusted)**: Evaluates and builds in ephemeral runners with read-only access to the production cache. Publishes build logs and closure diffs as PR comments, but **never** pushes NARs to the shared production cache.
2. **Merge / Promotion Tier (Trusted)**: Runs only on protected branches (`main`, `release-*`) after review. Re-evaluates, signs outputs with the production Ed25519 key ([Binary Caches](09-binary-caches.md)), pushes to the cache, and updates downstream `flake.lock` consumers.

## Automated Update Bots and Durable Orchestration

Keeping dozens of FOD hashes (`hash`, `cargoHash`, `vendorHash`, `npmDepsHash`) current by hand does not scale. Automate routine version bumps with `nix-update` or `passthru.updateScript`:

```nix
# Inside a package expression:
passthru.updateScript = nix-update-script { };
```

In CI, a scheduled job runs `nix-update` per package, commits the updated expression and hash, and opens a PR:

```bash
nix-update --flake acme-agent --commit
```

For complex multi-stage release pipelines—such as bumping an upstream dependency, building across `x86_64-linux` and `aarch64-linux` remote builders, running multi-node NixOS VM tests, pushing to a staging cache, and promoting a release tag—simple stateless cron scripts fail midway and leave half-published artifacts. Production release engineering teams use durable workflow orchestrators (such as Temporal or state-machine pipelines) where each stage is idempotent and keyed by `(git_rev, drvPath)`:

1. **Discover**: Run `nix-eval-jobs` to compute the exact `.drv` graph for the release commit.
2. **Build & Cache**: Dispatch uncached `.drv` paths to architecture-matched builders (`x86_64-linux`, `aarch64-linux`), retrying transient network FOD fetches with exponential backoff.
3. **Verify**: Execute `testers.runNixOSTest` integration suites against the exact built store paths.
4. **Promote**: Copy verified closures from the staging cache to the production cache (`nix copy --from ... --to ...`) and advance the release pointer.

## ABI, Closure, and Regression Gates

A green `nix build` only proves that compilation exited zero; it does not prove the package is safe to ship. Add automated gates to `checks.<system>`:

### Preventing Build-Tool Leaks with `disallowedRequisites`

A misconfigured `nativeBuildInputs` wrapper or hardcoded `$CC` path in a generated config file can pull `gcc`, `python3`, or `perl` into a Go or Rust runtime closure, inflating container images by hundreds of megabytes. Enforce closure hygiene directly in the derivation:

```nix
stdenv.mkDerivation {
  pname = "acme-agent";
  version = "1.2.0";
  # ...
  disallowedRequisites = [ stdenv.cc pkgs.python3 ];
}
```

If `gcc` or `python3` appears anywhere in the runtime closure, Nix fails the build immediately and prints the exact reference chain from `$out` to the forbidden store path.

### Closure Size and Dependency Diffing in PRs

Run `nix path-info -rsSh` and `nix store diff-closures` in CI to catch accidental bloat (such as an unsplit `dev` output or a debug symbol leak):

```bash
nix path-info -Sh ./result
nix store diff-closures /nix/var/nix/profiles/prod-baseline ./result
```

### NixOS VM Integration Gates

For services, package builds should be paired with a `testers.runNixOSTest` check that boots the NixOS module, exercises the systemd unit, and verifies health endpoints before promotion:

```nix
checks.x86_64-linux.acme-agent-vm = pkgs.testers.runNixOSTest {
  name = "acme-agent-smoke";
  nodes.machine = { pkgs, ... }: {
    imports = [ self.nixosModules.acme-agent ];
    services.acme-agent.enable = true;
  };
  testScript = ''
    machine.wait_for_unit("acme-agent.service")
    machine.wait_for_open_port(9100)
    machine.succeed("curl -fsS http://127.0.0.1:9100/healthz")
  '';
};
```

## AI-Assisted Release Engineering and Review Boundaries

AI coding agents and LLMs accelerate specific, high-friction parts of Nix release engineering when constrained by deterministic verification:

- **Build-log triage**: Summarizing multi-thousand-line CMake, Meson, or Cargo failure logs into the specific missing `pkg-config` dependency, compiler flag, or sandbox path assumption.
- **Initial expression scaffolding**: Translating upstream `README` / `Cargo.toml` / `pyproject.toml` metadata into a `pkgs/by-name` skeleton.
- **Patch adaptation**: Porting an upstream CVE commit that no longer applies cleanly to an older downstream branch, followed by compilation and unit-test verification.
- **Closure diff summarization**: Explaining *why* a `flake.lock` bump added 40 MiB to a system closure by reading `nix store diff-closures` output.

> [!CAUTION]
> Never treat AI-generated Nix expressions or FOD hashes as trustworthy without hermetic verification. LLMs routinely hallucinate `sha256-...` hashes, invent non-existent `nixpkgs` attributes, or silence failing builds by injecting `doCheck = false` and `dontFixup = true`.

Enforce hard automated guardrails on any bot- or AI-authored packaging PR:

1. **Zero unverified hashes**: Every PR must pass a clean `nix build` in an isolated sandbox where FODs are fetched from declared upstream URLs—never accept a pre-populated local store path.
2. **Policy lint on test/check suppression**: Flag or block PRs that add `doCheck = false`, `doInstallCheck = false`, `dontCheckForBrokenSymlinks = true`, or `allowBroken = true` unless accompanied by a human-approved exception comment.
3. **Human sign-off on trust-root changes**: Any change to `src` URLs, `fetchFromGitHub` owners, `postInstall` scripts, `systemd` unit capabilities, or `meta.license` requires explicit human review before merge.
