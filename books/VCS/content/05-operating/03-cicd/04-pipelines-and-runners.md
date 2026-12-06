---
title: Pipelines and Runners
---

# Pipelines and Runners

A CI pipeline is a directed acyclic graph (DAG) of build, test, and packaging stages executed by **runners** (agents). Whether the control plane is [Native CI](02-native-ci.md) or [External CI](03-external-ci.md), runner architecture determines build latency, security isolation, and infrastructure cost.

## Runner Execution Models

Production runner fleets fall into three execution models, each trading startup latency against isolation and state hygiene.

| Model | Mechanism | Startup Latency | Isolation | Best Fit |
| :--- | :--- | :--- | :--- | :--- |
| **Ephemeral MicroVM** | Fresh Firecracker, Kata, or cloud VM per job, destroyed on exit. | 2–15 s | Hardware virtualization (strongest). | Multi-tenant or untrusted PRs; Docker/systemd builds. |
| **Ephemeral Kubernetes Pod** | Pod scheduled per job (Actions Runner Controller `ARC`, GitLab Runner Kubernetes executor). | 3–10 s | Linux namespaces + cgroups (shared kernel). | Homogeneous Linux builds with sidecar services. |
| **Persistent Host Runner** | Long-lived systemd service on static VMs or bare-metal hosts. | < 1 s | Shared OS, filesystem, and socket. | Trusted internal builds needing huge local NVMe caches or specialized hardware. |

Persistent runners accumulate state—leftover Docker images, `/tmp` files, modified global toolchains, and stale environment variables—leading to "works on runner-03, fails on runner-07" flakiness. In 2025–2026 production setups, **ephemeral compute (MicroVM or Kubernetes pod-per-job)** is the default baseline, paired with externalized caching so fresh runners do not pay a cold-build penalty.

## Container Builds Without Privileged Docker-in-Docker

Running `docker build` inside a containerized CI runner traditionally required mounting `/var/run/docker.sock` from the host or running a privileged Docker-in-Docker (`docker:dind`) sidecar. Both patterns break container isolation: any job with access to the host Docker socket has root-equivalent control over the node.

Modern pipelines build OCI images without privileged host access using one of three approaches:

- **Rootless BuildKit (`buildctl-daemonless.sh`)**: Runs BuildKit inside user namespaces with `seccomp` and `AppArmor` profiles, supporting full `Dockerfile` syntax, multi-platform emulation, and remote layer caching.
- **Language-native OCI builders (`ko`, `jib`, `rules_oci`)**: Construct reproducible OCI layers directly from compiled binaries or JARs without running a container daemon or `Dockerfile` at all.
- **Dedicated MicroVM builders**: Offload `docker buildx` to an ephemeral VM where kernel namespaces are isolated behind a hypervisor boundary.

```yaml
# Rootless BuildKit job on Kubernetes without privileged: true
apiVersion: v1
kind: Pod
metadata:
  name: buildkit-rootless-job
spec:
  restartPolicy: Never
  securityContext:
    runAsUser: 1000
    runAsGroup: 1000
    seccompProfile:
      type: Unconfined
  containers:
    - name: buildkit
      image: moby/buildkit:v0.16.0-rootless
      env:
        - name: BUILDKITD_FLAGS
          value: --oci-worker-no-process-sandbox
      command:
        - buildctl-daemonless.sh
      args:
        - build
        - --frontend=dockerfile.v0
        - --local=context=/workspace
        - --local=dockerfile=/workspace
        - --export-cache=type=registry,ref=registry.internal/cache/app:buildcache,mode=max
        - --import-cache=type=registry,ref=registry.internal/cache/app:buildcache
        - --output=type=image,name=registry.internal/acme/app:sha-9f8e7d6,push=true
      volumeMounts:
        - name: workspace
          mountPath: /workspace
  volumes:
    - name: workspace
      emptyDir: {}
```

## Fast Clones and Content-Addressed Caching

Cloning a 10 GB monorepo from scratch on every ephemeral runner wastes minutes of network I/O and saturates Git server CPU. Combine shallow partial clones with remote build caches to keep ephemeral jobs fast:

```bash
# Blobless shallow clone: downloads only commit/tree metadata and blobs needed at HEAD
git clone \
  --filter=blob:none \
  --depth=1 \
  --single-branch \
  --branch "${CI_COMMIT_BRANCH}" \
  "${REPO_URL}" workspace
```

For multi-step pipelines or large repositories, use these caching layers:

1. **Registry-backed layer cache**: BuildKit `--export-cache=type=registry,mode=max` stores intermediate layers in an OCI registry (see [Container Registries](../04-packages/01-container-registries.md)) so any ephemeral runner can pull cached layers over HTTPS.
2. **Content-addressed compilation caches**: Tools like Bazel Remote Cache, `sccache` (Rust/C++), and `GOCACHEPROG` / Go module caches key outputs by cryptographic hashes of inputs and compiler flags, rather than fragile directory timestamps.
3. **Read-only Git reference mirrors**: On persistent host fleets or Kubernetes nodes with shared NVMe `hostPath` volumes, a background timer runs `git fetch --all` into a bare mirror, and jobs clone with `--reference-if-able /var/cache/git/repo.git`.

> [!CAUTION]
> Never share a writable build cache between untrusted pull requests (such as forks) and protected `main` branch builds. If a PR can write arbitrary artifacts under a cache key that `main` later reads, an attacker can poison compiled binaries or dependencies during the next release build. Scope cache keys by branch trust level (`pr-<n>` can read from `main`, but writes only to `pr-<n>`).

## Ephemeral Workload Identity via OIDC

Storing static AWS `AWS_ACCESS_KEY_ID`, GCP service-account JSON keys, or Vault tokens in CI secret stores creates a high-value blast radius if a pipeline logs its environment or a runner is compromised.

In 2025–2026 production pipelines, runners authenticate to cloud providers and artifact registries using **OpenID Connect (OIDC) workload identity federation**:

1. The CI control plane issues a short-lived, cryptographically signed JWT to the job containing claims such as `iss`, `sub` (repository, branch, environment), and `aud`.
2. The runner exchanges that JWT with AWS STS (`AssumeRoleWithWebIdentity`), GCP IAM, Azure AD, or HashiCorp Vault for temporary credentials valid for 15–60 minutes.
3. Trust policies on the cloud role restrict which repository and ref (for example, `repo:acme/payments:ref:refs/heads/main`) may assume production roles.

```yaml
# GitHub Actions OIDC exchange with AWS STS (zero static secrets)
permissions:
  id-token: write
  contents: read

jobs:
  publish:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/ci-payments-release
          aws-region: us-east-1
      - run: aws sts get-caller-identity
```

## Concurrency Control and Cancellation

Rapidly pushing commits to an active pull request queues redundant pipeline runs that waste runner capacity and can race when updating preview environments or caches. Configure explicit concurrency groups:

- **PR branches**: Enable `cancel-in-progress: true` keyed on `${workflow}-${ref}` so a new push immediately terminates superseded test runs.
- **Deployment / release branches (`main`)**: Set `cancel-in-progress: false` keyed on `${environment}` so deployments serialize cleanly instead of aborting mid-apply and leaving infrastructure half-migrated.

## Common Failure Modes

- **Autoscaler cold-start queue spikes**: When 40 developers push before lunch, a Kubernetes or cloud autoscaler spinning up nodes from zero can add 3–5 minutes of queue time. Maintain a small warm pool (or overprovisioned pause-pod buffer) sized to p50 concurrent jobs.
- **Noisy-neighbor I/O starvation**: Packing 8 concurrent compilation jobs onto one node with shared EBS/network storage causes CPU wait times to skyrocket. Enforce `requests` and `limits` for both CPU and ephemeral local NVMe storage (`ephemeral-storage`), and pin heavy linkers (`lld`, `mold`) to dedicated high-memory runners.
- **Zombie credentials on persistent runners**: A killed job leaves `~/.docker/config.json` or `~/.netrc` on disk, which the next job reads. Always wipe `$HOME` or run jobs inside ephemeral filesystems (`tmpfs` / `emptyDir`).
- **Unbounded matrix fan-out**: A pipeline with a 4x5 OS/version matrix multiplies every push into 20 jobs. Gate full matrix runs to merge queues or release tags, and run a fast representative subset on draft PRs.

Once a pipeline produces tested artifacts and OCI images, the next stage hands them off to deployment automation, covered in [GitOps Preview](05-gitops-preview.md).
