---
title: Gitea vs Forgejo vs GitLab
---

# Gitea vs Forgejo vs GitLab

Choosing between Gitea, Forgejo, and GitLab is an architectural decision about operational budget, scaling ceiling, and governance risk. Gitea and Forgejo optimize for minimal resource consumption and rapid single-binary administration; GitLab optimizes for an all-in-one, multi-service DevSecOps platform capable of scaling to tens of thousands of seats.

## Architectural and Operational Comparison

| Dimension | Gitea | Forgejo | GitLab (CE / EE) |
| :--- | :--- | :--- | :--- |
| **Runtime Architecture** | Single Go binary | Single Go binary | Multi-service (Puma, Sidekiq, Gitaly, Workhorse, Nginx, PG, Redis) |
| **Minimum Production RAM** | ~512 MB – 1 GB | ~512 MB – 1 GB | 4 GB absolute floor; 8–16 GB recommended |
| **Cold Start Time** | < 1 second | < 1 second | 60–180 seconds |
| **Git Storage Layer** | Local POSIX / NFS + `os/exec` | Local POSIX / NFS + `os/exec` | Gitaly (gRPC Git storage daemon + Praefect HA) |
| **CI/CD Engine** | Gitea Actions (`act_runner`) | Forgejo Actions (`forgejo-runner`) | GitLab CI/CD (`gitlab-runner`) |
| **Workflow Syntax** | GitHub Actions YAML compatible | GitHub Actions YAML compatible | `.gitlab-ci.yml` (native DAG, environments, Auto DevOps) |
| **Package Registries** | OCI, npm, PyPI, Go, Maven, Cargo, etc. | OCI, npm, PyPI, Go, Maven, Cargo, etc. | OCI, npm, PyPI, Go, Maven, NuGet, Terraform, etc. |
| **HA & Multi-Region** | External DB/Redis + shared NFS | External DB/Redis + shared NFS | Native Gitaly Cluster (Praefect) + GitLab Geo |
| **Licensing Model** | MIT core + commercial Enterprise | MIT + GPLv3+ (100% open source) | Open-core (MIT CE + proprietary EE features) |

## CI/CD Model: Actions Compatibility vs. Native Pipelines

Gitea Actions and Forgejo Actions adopt the GitHub Actions workflow schema (`.gitea/workflows/*.yml` or `.forgejo/workflows/*.yml`, with `.github/workflows` fallback). This lowers migration friction from GitHub, allowing teams to reuse standard YAML syntax and many marketplace actions.

```yaml
# .forgejo/workflows/build.yml (compatible with Forgejo / Gitea Actions)
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run unit tests
        run: go test -race ./...
```

However, GitHub Actions compatibility is not 100% identical:

- **Marketplace action assumptions**: Actions that hardcode `api.github.com` URLs or rely on GitHub-specific OIDC token claims (`actions/id-token`) fail unless rewritten or pointed at the local forge API.
- **Container-in-Docker networking**: Self-hosted `act_runner` and `forgejo-runner` instances execute jobs inside Docker or LXC containers; service containers and DinD (`docker:dind`) require explicit runner configuration (`[container] network` and volume mounts).

GitLab CI/CD does not attempt GitHub compatibility. Instead, `.gitlab-ci.yml` provides deeply integrated native primitives—review apps, environment deployment approvals, parent-child dynamic pipelines, and dependency proxy caching—that neither Gitea nor Forgejo matches natively.

## Scaling Ceilings and Operational Complexity

The divergence between a Go single binary and GitLab's multi-service architecture becomes stark under two opposing failure modes:

1. **Resource Starvation on Small Infrastructure**: Running GitLab on an undersized 4 GB VM causes Sidekiq and Puma workers to thrash swap, triggering 502 Bad Gateway errors from Workhorse during routine `git push` or merge request diffs. Gitea or Forgejo on the same hardware handles dozens of concurrent developers with headroom to spare.
2. **NFS Bottleneck at Enterprise Scale**: Because Gitea and Forgejo access Git repositories over POSIX filesystem paths, scaling beyond one compute node requires mounting repositories over NFS/EFS. Under heavy monorepo CI cloning, NFS metadata locks and `stat()` latency degrade performance. GitLab solves this with **Gitaly** (keeping Git repositories on fast local NVMe disks behind a gRPC boundary) and **Praefect** (replicating writes across Gitaly nodes).

## Decision Matrix

- **Choose Forgejo** when you want 100% open-source governance without commercial feature gating, strong SSRF/security defaults, ActivityPub federation roadmap, and low-footprint self-hosting for teams up to several hundred developers.
- **Choose Gitea** when you want the same single-binary footprint and GitHub Actions compatibility, but prefer MIT licensing or intend to purchase Gitea Enterprise commercial support and SCIM/audit features.
- **Choose GitLab** when you need native enterprise DevSecOps (SAST/DAST, compliance frameworks, Gitaly HA clustering, multi-region Geo replication) and have dedicated platform engineering capacity to operate a multi-service stack.

## Benchmarking Baseline Footprint

Before committing to a platform, measure baseline memory and startup behavior under identical container constraints:

```bash
# Inspect live memory usage across running forge containers
docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}"

# Verify Gitea/Forgejo readiness vs GitLab multi-service health
curl -sf http://localhost:3000/api/healthz && echo "Single-binary forge ready"
curl -sf http://localhost:8080/-/readiness | jq .
```

> [!TIP]
> If your primary goal is Git hosting + PR review + lightweight CI for fewer than 500 engineers, start with Forgejo or Gitea backed by managed PostgreSQL and S3. Only absorb GitLab's operational footprint when you actively require its integrated security scanning, Gitaly replication, or advanced pipeline governance.
