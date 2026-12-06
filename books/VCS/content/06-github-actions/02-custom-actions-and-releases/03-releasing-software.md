---
title: Releasing Software
---

# Releasing Software

A production release pipeline turns a tagged commit into reproducible, cross-platform artifacts with cryptographic provenance and verifiable checksums. Treating releases as an automated, tag-triggered workflow eliminates manual local builds and guarantees that every published binary maps to an exact Git commit and build log.

## Tag-Triggered Release Architecture

Release workflows typically trigger on semantic version tags (`v*.*.*`) and optionally support `workflow_dispatch` for dry runs:

```yaml
# .github/workflows/release.yml
name: Release

on:
  push:
    tags:
      - 'v[0-9]+.[0-9]+.[0-9]+'
      - 'v[0-9]+.[0-9]+.[0-9]+-*'

permissions:
  contents: read

jobs:
  build:
    runs-on: ${{ matrix.os }}
    strategy:
      fail-fast: false
      matrix:
        include:
          - os: ubuntu-latest
            goos: linux
            goarch: amd64
          - os: ubuntu-latest
            goos: linux
            goarch: arm64
          - os: macos-latest
            goos: darwin
            goarch: arm64
          - os: windows-latest
            goos: windows
            goarch: amd64
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: actions/setup-go@d35c59abb061a4a6fb18e82ac0862c26744d6ab5 # v5.5.0
        with:
          go-version: '1.24'

      - name: Build binary
        shell: bash
        env:
          GOOS: ${{ matrix.goos }}
          GOARCH: ${{ matrix.goarch }}
          CGO_ENABLED: '0'
          VERSION: ${{ github.ref_name }}
        run: |
          set -euo pipefail
          ext=""
          [[ "$GOOS" == "windows" ]] && ext=".exe"
          out="dist/mytool-${VERSION}-${GOOS}-${GOARCH}${ext}"
          mkdir -p dist
          go build -trimpath -ldflags "-s -w -X main.version=${VERSION}" -o "$out" ./cmd/mytool

      - uses: actions/upload-artifact@ea165f8d65b6e75b5404e7e9b741863f8551ae4c # v4.6.2
        with:
          name: bin-${{ matrix.goos }}-${{ matrix.goarch }}
          path: dist/*
```

Using `-trimpath` removes local runner filesystem paths from the compiled binary, and `-ldflags "-s -w -X main.version=${VERSION}"` strips debug symbol tables while embedding the tag name directly into the binary.

## Checksums, SBOMs, and Build Provenance

Publishing raw binaries without integrity metadata forces users to trust the download channel blindly. A release job should assemble all matrix artifacts, compute a unified `checksums.txt`, generate a Software Bill of Materials (SBOM), and attach **SLSA v1.0 build provenance** using GitHub's native attestation action.

```yaml
  publish:
    needs: build
    runs-on: ubuntu-latest
    permissions:
      contents: write
      id-token: write
      attestations: write
    steps:
      - uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093 # v4.3.0
        with:
          path: release-assets
          merge-multiple: true

      - name: Generate SHA-256 checksums
        working-directory: release-assets
        run: |
          set -euo pipefail
          sha256sum mytool-* > checksums.txt

      - name: Attest build provenance
        uses: actions/attest-build-provenance@c074443f1aee894aee19f5eda4a0395617e094a4 # v2.2.3
        with:
          subject-path: 'release-assets/mytool-*'

      - name: Create GitHub Release
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          TAG: ${{ github.ref_name }}
        run: |
          set -euo pipefail
          prerelease_flag=""
          if [[ "$TAG" == *-* ]]; then
            prerelease_flag="--prerelease"
          fi
          gh release create "$TAG" release-assets/* \
            --verify-tag \
            --generate-notes \
            $prerelease_flag
```

Downstream consumers can verify both the checksum and the GitHub-signed Sigstore provenance before running the binary:

```bash
sha256sum -c checksums.txt --ignore-missing
gh attestation verify mytool-v1.2.0-linux-amd64 --owner my-org
```

> [!NOTE]
> `actions/attest-build-provenance` requires `id-token: write` and `attestations: write`. It records the exact repository, workflow file, and commit SHA in a Sigstore bundle, proving the artifact was built by that workflow rather than uploaded from a developer's laptop.

## Releasing Container Images to GHCR

For containerized services, push multi-architecture images (`linux/amd64`, `linux/arm64`) to GitHub Container Registry (`ghcr.io`) and sign the resulting **image digest**—not the mutable tag—with `cosign` using keyless OIDC:

```yaml
  container:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      packages: write
      id-token: write
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2
      - uses: docker/setup-qemu-action@29109295f81e9208d7d86ff1c6c12d2833863392 # v3.6.0
      - uses: docker/setup-buildx-action@b5ca514318bd6ebac0fb2aedd5d36ec1b5c232a2 # v3.10.0

      - uses: docker/login-action@74a5d142397b4f367a81961eba4e8cd7edddf772 # v3.4.0
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - id: meta
        uses: docker/metadata-action@902fa8ec7d6ecbf8d84d538b9b233a880e428804 # v5.7.0
        with:
          images: ghcr.io/${{ github.repository }}
          tags: |
            type=semver,pattern={{version}}
            type=semver,pattern={{major}}.{{minor}}

      - id: push
        uses: docker/build-push-action@14487ce63c7a62a4a32457e97086d6b8e2c56370 # v6.15.0
        with:
          context: .
          platforms: linux/amd64,linux/arm64
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max

      - uses: sigstore/cosign-installer@3454372f43185e4742ac3c5261144be6a6d09957 # v3.8.1
      - env:
          DIGEST: ${{ steps.push.outputs.digest }}
          IMAGE: ghcr.io/${{ github.repository }}
        run: cosign sign --yes "${IMAGE}@${DIGEST}"
```

Notice `cache-from: type=gha` and `cache-to: type=gha,mode=max`: BuildKit stores intermediate layer caches in the GitHub Actions cache backend so multi-arch builds don't recompile base dependencies on every release.

## Automated Versioning and the `GITHUB_TOKEN` Loop Guard

Tools such as `release-please` or Changesets open a "Release PR" that bumps `CHANGELOG.md` and `package.json`, then create a Git tag when that PR is merged.

A classic surprise occurs when a workflow pushes a commit or tag using `secrets.GITHUB_TOKEN`: **GitHub intentionally suppresses workflow triggers on events created by `GITHUB_TOKEN`** to prevent infinite CI loops. If your release-automation workflow creates tag `v1.2.0` with `GITHUB_TOKEN`, your `on: push: tags: 'v*'` release workflow will not fire.

Two production patterns solve this cleanly:

1. **GitHub App installation token**: Generate a short-lived token using `actions/create-github-app-token` scoped to the repository. Events created by a GitHub App token *do* trigger downstream `push` and `pull_request` workflows.
2. **Unified release workflow**: Run the build-and-publish steps directly inside the same workflow that creates the tag, or trigger the release workflow via `workflow_dispatch` after tagging.

## Common Failure Modes

| Failure Mode | Cause | Remediation |
| :--- | :--- | :--- |
| Tag push does not trigger release workflow | Tag was pushed by another workflow using `GITHUB_TOKEN` | Use a GitHub App token or run release build in the tagging workflow |
| `gh release create` fails with `403` | Job lacks `contents: write` permission | Add `permissions: contents: write` to the publish job |
| `gh release create` fails on existing tag | Re-running a failed job after partial upload | Pass `--clobber` or separate `gh release upload` from tag creation |
| Pre-release `v1.2.0-rc.1` marked as Latest | Release command didn't detect `-` suffix | Check `[[ "$TAG" == *-* ]]` and pass `--prerelease` |
| `cosign sign` fails on tag | Signed mutable tag instead of immutable digest | Sign `${IMAGE}@${{ steps.push.outputs.digest }}` |
