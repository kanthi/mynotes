# NixCon 2025: Nix infrastructure and build internals

Scaling Nix beyond a single workstation exposes two bottlenecks that dominate infrastructure engineering discussions: single-threaded evaluation memory/latency and redundant binary cache storage/transfer. Modern 2025–2026 Nix build infrastructure addresses both by decoupling evaluation into bounded worker processes, streaming builds over multiplexed `ssh-ng://` protocols, and deduplicating store closures at the chunk or NAR level.

## Parallel Evaluation with `nix-eval-jobs`

Traditional `nix flake check` or `nix eval` runs in a single Boehm-GC-managed process. On a monorepo containing 50 NixOS hosts and custom package overlays, that single process can easily consume 16+ GiB of RAM and block CI pipelines for minutes before a single build starts.

`nix-eval-jobs` solves this by spawning a pool of worker processes that evaluate flake attributes in parallel and emit newline-delimited JSON containing each job's `drvPath`, `outputs`, and `system`. Each worker restarts automatically when its heap crosses `--max-memory-size`, bounding peak memory usage.

```bash
# Evaluate all x86_64-linux packages in a flake using 4 workers, capped at 4 GiB each
nix run nixpkgs#nix-eval-jobs -- \
  --flake .#packages.x86_64-linux \
  --workers 4 \
  --max-memory-size 4096 \
  --gc-roots-dir /tmp/eval-gc-roots \
  | jq -c '{attr, drvPath, error}'
```

Passing `--gc-roots-dir` is essential in CI: without rooted `.drv` paths, a concurrent `nix-collect-garbage` run can delete freshly evaluated derivations before the build stage picks them up.

> [!IMPORTANT]
> `nix-eval-jobs` evaluates each top-level attribute independently. If your flake exports a nested attribute set (such as `nixosConfigurations`), expose a flat `hydraJobs` or `checks` output so `nix-eval-jobs` can parallelize across every host rather than serializing inside one attribute.

## Store Protocol and Remote Build Internals

When Nix offloads a derivation to a remote machine, it uses the `ssh-ng://` daemon protocol (superseding legacy `ssh://`). Understanding its wire flow explains why certain build farm configurations stall:

1. **Query Missing Paths**: The client sends the `.drv` closure and queries which input and output store paths already exist on the remote builder.
2. **Input Substitution vs Upload**: If `builders-use-substitutes = true` is set on the client, the remote builder fetches cached inputs directly from `cache.nixos.org` or your internal cache. Otherwise, the client serializes and uploads every missing input NAR over SSH.
3. **Sandbox Execution**: The remote `nix-daemon` builds the `.drv` inside a Linux mount/network/PID/user namespace sandbox.
4. **Output Retrieval**: The client pulls the resulting output paths back over SSH (unless the builder pushes directly to a shared binary cache).

Configure a NixOS build farm client with explicit `supportedFeatures` and `speedFactor` so Nix schedules heavy jobs (such as kernels or `nixosTests`) onto capable hosts:

```nix
{
  nix.distributedBuilds = true;
  nix.settings = {
    builders-use-substitutes = true;
    max-jobs = 0; # Force offloading on thin CI orchestrators
  };

  nix.buildMachines = [
    {
      hostName = "build01.internal";
      protocol = "ssh-ng";
      sshUser = "nix-builder";
      sshKey = "/run/keys/builder-ssh-key";
      system = "x86_64-linux";
      maxJobs = 32;
      speedFactor = 4;
      supportedFeatures = [ "nixos-test" "benchmark" "big-parallel" "kvm" ];
    }
    {
      hostName = "arm01.internal";
      protocol = "ssh-ng";
      sshUser = "nix-builder";
      sshKey = "/run/keys/builder-ssh-key";
      system = "aarch64-linux";
      maxJobs = 16;
      speedFactor = 2;
      supportedFeatures = [ "nixos-test" "big-parallel" "kvm" ];
    }
  ];
}
```

## Binary Cache Architectures: Harmonia, Attic, and S3

A binary cache stores two object types: `.narinfo` metadata files (containing the store path, NAR hash, compression type, references, and Ed25519 signature) and compressed `.nar` archives.

```text
Client (nix build)
   │
   ├─► GET /<hash>.narinfo ──► Verify Ed25519 signature (trusted-public-keys)
   │
   └─► GET /nar/<narhash>.nar.zst ──► Stream, decompress, hash-verify into /nix/store
```

Three cache architectures dominate 2025–2026 deployments:

- **Direct Store Serving (`harmonia`)**: Written in Rust, `harmonia` serves `/nix/store` directly over HTTP without copying or duplicating NARs to disk. It signs `.narinfo` responses on the fly and streams `zstd`-compressed NARs with minimal RAM overhead—ideal for LAN build servers and ephemeral CI caches.
- **Chunk-Deduplicated Cache (`attic`)**: `attic` splits NARs using Content-Defined Chunking (FastCDC) before storing chunks in S3-compatible object storage. When a flake bump rebuilds a large derivation with 90% unchanged files, `attic` stores and transfers only the modified chunks.
- **Direct S3 (`s3://`)**: Zero-server option using Nix's native S3 store URI (`s3://my-cache?region=us-east-1&compression=zstd&secret-key=/run/keys/cache.pem`). Simple to operate, though it lacks chunk deduplication and incurs higher PUT/GET request counts on small derivations.

Verify cache signing and substitution end-to-end before pointing production hosts at a new cache:

```bash
# Generate an Ed25519 cache keypair
nix key generate-secret --key-name internal-cache-1 > /tmp/cache-priv-key.pem
nix key convert-secret-to-public < /tmp/cache-priv-key.pem

# Push a closure to a local/S3 cache and verify signature readability
nix copy --to 's3://my-nix-cache?compression=zstd&secret-key=/tmp/cache-priv-key.pem' ./result
nix store verify --store 'https://cache.internal.example' --sigs-needed 1 ./result
```

## Cross-Compilation vs Native Builders vs `binfmt`

Building `aarch64-linux` images from `x86_64-linux` CI runners offers three paths with sharp performance and reliability tradeoffs:

1. **Native `aarch64-linux` Remote Builders**: Fastest and most reliable; zero emulation bugs.
2. **Cross-Compilation (`pkgsCross.aarch64-multiplatform`)**: Fast on `x86_64` CPUs, but requires upstream packages to separate `buildInputs` from `nativeBuildInputs` cleanly; some language ecosystems fail to cross-compile.
3. **QEMU User-Mode Emulation (`boot.binfmt.emulatedSystems = [ "aarch64-linux" ];`)**: Convenient for small shell/config derivations, but 10x–30x slower for C++/Rust/Go builds and prone to `qemu-user` multithreading hangs.

> [!WARNING]
> Never rely on `binfmt` QEMU emulation for heavy compilation in production CI. Use native ARM64 builders (or cloud spot instances) for `aarch64-linux` closures, and reserve `binfmt` for lightweight image assembly or occasional local testing.

## Failure Modes in Build Infrastructure

| Failure Mode | Symptom | Root Cause & Fix |
| :--- | :--- | :--- |
| **`narinfo` signature rejected** | `error: path '...' is not signed by any of the trusted keys` | Client's `trusted-public-keys` lacks the cache's public key, or the key name prefix (`cache-1:...`) mismatches the `.narinfo` `Sig:` header. |
| **Remote build hangs before compiling** | `copying 4500 paths to 'ssh-ng://...'` saturates WAN link. | `builders-use-substitutes` is `false` (default in some setups); set `nix.settings.builders-use-substitutes = true;` on the client. |
| **`auto-optimise-store` slows builds** | High disk I/O and lock contention during parallel CI builds. | Hardlinking every identical file across thousands of store paths contends on filesystem locks; run `nix store optimise` on a scheduled timer instead of inline during builds. |
| **Local overlay store permission errors** | Build failures when layering ephemeral CI builds over a read-only `/nix/store`. | Ensure the kernel supports `overlayfs` inside user namespaces or run `nix-daemon` with `local-overlay-store` properly mounted on an `xfs`/`ext4` upperdir (not `tmpfs` without `xattr`). |
