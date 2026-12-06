---
title: Multi-Cloud and Hybrid
---

# Multi-Cloud and Hybrid

Large engineering organizations rarely live inside a single cloud region or a single hosting perimeter. Regulatory boundaries, GPU availability, legacy on-premises build farms, and mergers force VCS platforms into multi-cloud or hybrid topologies—for example, running the primary Git forge in AWS `us-east-1` while executing heavy CI builds on on-premises bare-metal clusters or GCP TPU nodes. Designing these topologies means balancing clone latency, egress cost, and identity federation without introducing split-brain ref state.

## Topology Patterns

Three production patterns cover most multi-cloud and hybrid requirements:

| Pattern | Write Path | Read Path | Best Fit |
| --- | --- | --- | --- |
| Hub-and-Spoke | Central primary forge | Regional read-only Git mirrors | Global CI fleets, remote offices |
| Hybrid Control + Compute | Cloud or on-prem forge | Local cache + runner-side proxy | IP-sensitive builds, on-prem GPUs |
| Active-Passive Multi-Cloud | Primary cloud region | Warm standby in second cloud | Cross-cloud disaster recovery |

> [!IMPORTANT]
> Avoid active-active multi-master Git writes across high-latency WAN links. Git ref updates (`update-ref` with compare-and-swap) require synchronous consensus; without a single authoritative writer per repository, concurrent pushes to the same branch across clouds cause silent divergence or lock timeouts.

## Regional Read Replicas and Write Forwarding

In a hub-and-spoke topology, developers and CI runners in remote clouds or on-premises data centers read from a local mirror while writes route back to the primary forge. Modern enterprise forges (such as GitLab Geo) handle this natively with PostgreSQL read replicas and SSH/HTTPS write proxying. For lightweight or heterogeneous setups (such as mirroring GitHub or Gitea to an on-prem build cache), a pull-based mirror paired with Git's `insteadOf` URL rewriting keeps CI traffic local.

### Automated Regional Mirror Sync

Run a systemd timer or webhook-triggered worker on the regional mirror to keep a bare clone synchronized, and export Prometheus metrics for replication lag:

```bash
#!/usr/bin/env bash
set -euo pipefail

MIRROR_ROOT="/srv/git-mirrors"
REPO="org/monorepo.git"
PRIMARY_URL="ssh://git@vcs-primary.internal/${REPO}"
METRICS_FILE="/var/lib/node_exporter/textfile/git_mirror.prom"

mkdir -p "$(dirname "$METRICS_FILE")"

if [ ! -d "${MIRROR_ROOT}/${REPO}" ]; then
  git clone --mirror "$PRIMARY_URL" "${MIRROR_ROOT}/${REPO}"
fi

START_TS=$(date +%s)
git -C "${MIRROR_ROOT}/${REPO}" remote update --prune
END_TS=$(date +%s)

LAST_COMMIT_TS=$(git -C "${MIRROR_ROOT}/${REPO}" for-each-ref \
  --sort=-committerdate --count=1 --format='%(committerdate:unix)' refs/heads/)

cat <<EOF > "${METRICS_FILE}.tmp"
# HELP vcs_mirror_sync_duration_seconds Duration of last mirror update
# TYPE vcs_mirror_sync_duration_seconds gauge
vcs_mirror_sync_duration_seconds{repo="${REPO}"} $((END_TS - START_TS))
# HELP vcs_mirror_last_commit_timestamp_seconds Timestamp of newest commit on mirror
# TYPE vcs_mirror_last_commit_timestamp_seconds gauge
vcs_mirror_last_commit_timestamp_seconds{repo="${REPO}"} ${LAST_COMMIT_TS:-0}
EOF
mv "${METRICS_FILE}.tmp" "$METRICS_FILE"
```

On CI runners in that cloud region or on-premises cluster, configure Git to read from the local mirror while pushing only to the primary:

```bash
git config --system url."https://mirror.eu-central.internal/".insteadOf "https://vcs-primary.internal/"
git config --system url."https://vcs-primary.internal/".pushInsteadOf "https://vcs-primary.internal/"
```

This combination eliminates cross-cloud egress fees for thousands of daily CI fetches while guaranteeing that any automated push (such as release tags) goes straight to the authoritative primary.

## Identity and Network Federation

Connecting on-premises runners and multi-cloud developers to a central forge without exposing the control plane to the public internet relies on two layers:

- **Private overlay or interconnect**: Route Git SSH/HTTPS and webhook traffic over AWS PrivateLink, GCP Private Service Connect, or an encrypted WireGuard mesh (such as Tailscale or Nebula) rather than public NAT gateways.
- **Federated OIDC and short-lived certificates**: Authenticate users through a single IdP (Okta, Entra ID, Keycloak) and replace static SSH keys with short-lived SSH certificates signed by HashiCorp Vault or `step-ca`. For CI runners across clouds, use OIDC workload identity federation so runners exchange a cloud-signed JWT for a scoped, 15-minute Git read token.

## Replicating LFS and Package Artifacts

Git objects are only half of the replication equation. If a commit references a new Git LFS object or container image, the regional mirror must not advertise the ref before the binary blob is available locally, or CI jobs will fail with `404 Not Found` on checkout.

- **S3-compatible cross-region/cross-cloud sync**: Use asynchronous bucket replication (for same-cloud) or event-driven `rclone` / `minio mc mirror` workers triggered by object-creation events.
- **Pull-through caching**: For OCI registries and package managers, deploy a regional pull-through cache rather than eagerly replicating every terabyte of historical artifacts across clouds.

For deeper coverage of edge caching and geo-distribution, see [CDN and Geo-Distribution](../07-storage-and-scale/05-cdn-and-geo.md) and [Geo-Redundant Architectures](../08-ha-and-dr/03-geo-redundant.md).

## Failure Modes in Multi-Cloud and Hybrid VCS

- **Egress bill shock from uncached CI**: A 500 MB repository cloned 5,000 times a day by ephemeral runners in another cloud transfers 2.5 TB/day of cross-cloud egress. Use [blobless clones](../07-storage-and-scale/03-clone-and-fetch-performance.md) (`--filter=blob:none`) or regional mirrors to cut cross-cloud transfer by 90%+.
- **Webhook delivery blackholes**: When the primary forge lives in a private VPC and external CI runners live on-premises, webhook deliveries fail silently if NAT/firewall rules block inbound connections. Prefer pull-based runner polling (long-polling or gRPC streams from runner to forge) over inbound webhooks across corporate firewalls.
- **LFS / Ref race conditions**: Asynchronous LFS replication lagging behind Git ref replication causes transient checkout failures on fresh commits. Configure regional runners to fall back to the primary LFS endpoint on cache miss, or delay ref advertisement until LFS sync completes.
