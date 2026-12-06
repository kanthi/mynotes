---
title: Air-Gapped Deployments
---

# Air-Gapped Deployments

Operating a version control platform in an air-gapped network—such as a defense enclave, financial core, or isolated OT/ICS environment—requires replacing every cloud-native assumption with self-hosted, verifiable equivalents. Everything from Git object transport and LFS storage to container registries, package mirrors, and TLS PKI must run inside the enclave without external DNS or internet egress.

## Architecture of an Air-Gapped Forge

A production air-gapped VCS stack consists of four co-located subsystems:

1. **Self-hosted Git forge**: GitLab Self-Managed, Gitea/Forgejo, or GitHub Enterprise Server (GHES) deployed on internal VMs or an offline Kubernetes cluster.
2. **Artifact and dependency mirrors**: An OCI registry (such as Zot, Harbor, or GitLab Registry) and language package proxies/caches as described in [self-hosted registries](../04-packages/04-self-hosted-registry.md).
3. **Internal PKI and NTP**: An offline Root CA + online Intermediate CA (HashiCorp Vault PKI or `step-ca`) and a local Stratum-1/2 NTP pool.
4. **Transfer staging pipeline**: A low-side (connected) staging host that fetches, scans, bundles, and signs updates, paired with a high-side (enclave) ingestion host that verifies and imports them.

> [!NOTE]
> Choose a forge distribution with first-class offline installation support (single-binary Go servers like Forgejo/Gitea, or Omnibus/appliance images like GitLab and GHES). Avoid Helm charts that pull sidecar images dynamically from `docker.io` or `quay.io` at pod startup unless every image reference is rewritten to your internal registry.

## Incremental Git Mirroring with `git bundle`

When no network link connects upstream to the enclave, `git bundle` is the canonical mechanism for transporting Git history. A bundle file packages a packfile together with a header listing prerequisites (commits that must already exist in the destination repository) and target refs.

### Low-Side Export Script

On the connected staging host, maintain a bare mirror of the upstream repository and track exported commits using a dedicated namespace (`refs/exported/*`) so each transfer contains only new objects:

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/srv/staging/mirrors/core-platform.git"
OUT_DIR="/srv/transfer/outbound/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT_DIR"

git -C "$REPO_DIR" fetch --prune origin '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'

BUNDLE_FILE="$OUT_DIR/core-platform.bundle"
MANIFEST_FILE="$OUT_DIR/SHA256SUMS"

if git -C "$REPO_DIR" show-ref --quiet --verify refs/exported/last_sync; then
  # Incremental bundle: only objects reachable from heads/tags but not from last_sync
  git -C "$REPO_DIR" bundle create "$BUNDLE_FILE" \
    --branches --tags ^refs/exported/last_sync
else
  # Initial full bundle
  git -C "$REPO_DIR" bundle create "$BUNDLE_FILE" --all
fi

# Advance high-water mark for the next export
HEAD_OID=$(git -C "$REPO_DIR" rev-parse HEAD)
git -C "$REPO_DIR" update-ref refs/exported/last_sync "$HEAD_OID"

(cd "$OUT_DIR" && sha256sum core-platform.bundle > "$MANIFEST_FILE")
echo "Exported bundle to $BUNDLE_FILE"
```

### High-Side Verification and Import

Inside the enclave, verify both the SHA-256 checksum and the bundle's prerequisite commits before updating any repository ref. Never overwrite local enclave branches silently; import upstream branches into a dedicated namespace (`refs/upstream/*`) or fast-forward only when clean.

```bash
#!/usr/bin/env bash
set -euo pipefail

IN_DIR="/srv/transfer/inbound/latest"
DEST_REPO="/var/opt/forge/repositories/core-platform.git"

(cd "$IN_DIR" && sha256sum -c SHA256SUMS)

# Verify prerequisite commits exist in DEST_REPO before touching refs
git -C "$DEST_REPO" bundle verify "$IN_DIR/core-platform.bundle"

# Fetch into a separate upstream namespace to avoid clobbering enclave hotfixes
git -C "$DEST_REPO" fetch "$IN_DIR/core-platform.bundle" \
  'refs/heads/*:refs/upstream/heads/*' \
  'refs/tags/*:refs/tags/*'
```

> [!CAUTION]
> If an upstream branch was force-pushed (non-fast-forward), an incremental bundle anchored at `^refs/exported/last_sync` may still succeed, or it may fail if `last_sync` was pruned. Always keep `refs/exported/*` anchored to an immutable ref until the high-side confirms ingestion, and use `+` refspecs only on `refs/upstream/*`.

## Mirroring Dependencies, LFS, and Containers

Git bundles do not carry Git LFS binaries, container images, or language dependencies. Pair every repository transfer with its runtime closure:

- **Git LFS**: Export LFS objects referenced by new commits using `git lfs fetch --all` on the low side, archive `.git/lfs/objects`, and copy them into the enclave's LFS storage bucket before pushing refs.
- **OCI images**: Use `skopeo copy` or `oras` to mirror images by digest into an OCI layout directory, transfer the directory, and push to the internal registry.
- **Language dependencies**: Pre-populate a `GOPROXY=file:///srv/mirrors/gomod` directory, run `cargo vendor` for Rust workspaces, or host an internal DevPI/Verdaccio instance for Python and Node.js.

```bash
# Export an OCI runner image to a portable directory for offline transfer
skopeo copy \
  docker://ghcr.io/actions/runner:2.321.0 \
  oci:/srv/transfer/outbound/runner-image:2.321.0

# Inside the enclave, push from the transferred OCI directory to the internal registry
skopeo copy \
  oci:/srv/transfer/inbound/runner-image:2.321.0 \
  docker://registry.enclave.internal/ci/runner:2.321.0
```

## Internal PKI and Runner Network Isolation

Configure every Git client, CI runner, and forge service to trust the enclave Root CA explicitly:

```bash
# System-wide Git trust configuration on enclave runners and workstations
git config --system http.sslCAInfo /etc/ssl/certs/enclave-root-ca.pem
git config --system http.sslVerify true
```

On Kubernetes-hosted CI runners, enforce a default-deny egress `NetworkPolicy` that permits traffic only to the internal forge, internal registry, internal package mirror, and internal DNS/NTP—eliminating accidental external lookups and catching unvendored dependencies immediately during build testing.

## Failure Modes in Air-Gapped Operations

- **Shallow-clone bundle gaps**: Generating a bundle from a shallow mirror (`--depth=1`) produces bundles that fail `git bundle verify` on full repositories or miss merge bases. Always maintain a full bare mirror (`git clone --mirror`) on the low-side staging host.
- **Stale CRL / OCSP timeouts**: If the internal CA embeds an unreachable external CRL URL, Windows/Schannel or strict TLS clients stall for 15–30 seconds per `git fetch`. Strip external AIA/CDP extensions or host the CRL on an internal HTTP endpoint reachable by all enclave subnets.
- **CI runner cache drift**: Runners that rely on mutable tags like `:latest` fail unpredictably after a transfer. Pin every runner image and build tool by immutable SHA-256 digest (`@sha256:...`).

For the foundational principles behind closed-universe dependency closure, see [Theory: Air-Gap is a Closed Universe of Bytes](00-theory.md).
