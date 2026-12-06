---
title: Language Package Managers
---

# Language Package Managers

Unlike OCI registries, which share a single wire protocol across runtimes, language package managers each implement their own metadata formats, dependency resolution rules, and integrity verification schemes on top of HTTP blob storage. Operating private or proxied registries requires understanding how each client resolves names, verifies hashes, and handles upstream fallbacks.

## Ecosystem Protocols and Integrity Models

| Ecosystem | Metadata / Index Mechanism | Artifact Format | Integrity Verification |
| :--- | :--- | :--- | :--- |
| **npm / pnpm** | JSON metadata (`GET /<pkg>`) with `dist-tags` and version map | `.tgz` tarball | Subresource Integrity (`sha512-...`) in `package-lock.json` / `pnpm-lock.yaml` |
| **PyPI (`uv` / `pip`)** | PEP 503 Simple HTML & PEP 691 JSON (`/simple/<pkg>/`) | `.whl` (wheel), `.tar.gz` (sdist) | SHA-256 hashes in `uv.lock` / `requirements.txt --require-hashes` |
| **Go (`GOPROXY`)** | REST endpoints (`/@v/list`, `.info`, `.mod`, `.zip`) | Versioned `.zip` | `go.sum` + transparency log (`sum.golang.org`) |
| **Cargo** | Sparse HTTP index (`index.crates.io/<prefix>/<pkg>`) | `.crate` tarball | SHA-256 `checksum` in `Cargo.lock` |
| **Maven / Gradle** | `maven-metadata.xml` + directory layout | `.jar`, `.pom`, `.module` | `.sha256` / `.sha512` sidecars + PGP `.asc` |

### Go Modules and Transparent Checksums

Go's `GOPROXY` protocol eliminates mutable tag risk by pairing a caching proxy with a global append-only cryptographic transparency log (`GOSUMDB=sum.golang.org`). Even if a proxy is compromised, `go build` rejects any `.zip` whose hash mismatches the signed Merkle tree entry. For internal repositories that must never leak module paths to the public `sum.golang.org` log, set `GOPRIVATE` (which sets both `GONOPROXY` and `GONOSUMDB`):

```bash
export GOPROXY="https://proxy.acme.internal,https://proxy.golang.org,direct"
export GOPRIVATE="git.acme.internal/*,github.com/acme/*"
```

### Cargo Sparse Index vs Legacy Git Index

Prior to Rust 1.68, Cargo cloned the entire `crates.io-index` Git repository (hundreds of megabytes of history) on every CI runner. Modern Cargo defaults to the **sparse HTTP index** (`sparse+https://index.crates.io/`), fetching only the individual JSON-lines metadata files needed for dependencies in `Cargo.toml`. Self-hosted Cargo registries (Cloudsmith, Artifactory, Kellnr, Shipyard) should expose the sparse protocol to cut CI dependency resolution from minutes to sub-second HTTP requests.

## Dependency Confusion Attacks

A **dependency confusion** attack exploits package managers that query both a private internal registry and a public registry (npmjs.org, PyPI) and pick whichever has the highest version number.

If your internal app depends on `acme-auth-utils` (version `1.4.0` in your private registry) and an attacker registers `acme-auth-utils` on public PyPI or npm with version `99.0.0`, an unconfigured client will download and execute the public `99.0.0` package—including its `postinstall` or `setup.py` scripts—on developer laptops and CI runners.

```text
Unprotected Client
  ├──► Private Registry: acme-auth-utils @ 1.4.0
  └──► Public PyPI:      acme-auth-utils @ 99.0.0  ◄── Client picks highest version!
```

### Concrete Defenses

1. **Always use scoped namespaces in npm**: Bind `@acme:registry=https://npm.acme.internal/` in `.npmrc` so `@acme/*` packages never route to `registry.npmjs.org`.
2. **Route through a single virtual/proxy registry with namespace routing**: Configure `pip`/`uv`, npm, and Maven clients to talk *only* to your internal registry proxy (`--index-url` instead of `--extra-index-url`). Configure the proxy to block upstream lookups for internal prefixes (`acme-*`, `internal-*`).
3. **Enforce lockfiles with hash verification in CI**:
   - `npm ci` (never `npm install` in CI)
   - `pnpm install --frozen-lockfile`
   - `uv sync --locked` (or `pip install --require-hashes -r requirements.txt`)
   - `cargo build --locked`
4. **Claim placeholder names on public registries** if you cannot rename legacy unscoped internal packages.

> [!CAUTION]
> Never use `pip install --extra-index-url https://pypi.acme.internal/simple` alongside the default public PyPI index. `pip` treats `--index-url` and `--extra-index-url` as equal peers and selects the highest version across both, making it vulnerable to dependency confusion by design. Always use a single `--index-url` pointing to an internal proxy that enforces package-ownership rules.

## Deterministic Builds and Immutable Releases

In Python, publishing a source distribution (`.tar.gz` sdist) instead of a prebuilt wheel (`.whl`) forces downstream consumers and CI runners to execute `setup.py` / `pyproject.toml` build backends at install time—slowing installs and exposing build hosts to arbitrary code execution. Build and publish wheels for target platforms in CI, and prefer `--only-binary=:all:` in production container builds where possible.

Similarly, Maven `SNAPSHOT` repositories allow mutable overwrites of `1.2.0-SNAPSHOT` artifacts. Restrict `SNAPSHOT` publishing to pre-merge branches and enforce strict **write-once immutability** on release repositories.

## Common Failure Modes

- **Non-deterministic lockfile drift**: Running `npm install` or `uv lock` without `--locked` during CI silently resolves newer transitive dependencies not reviewed in the PR. Fail CI immediately if the lockfile is out of sync with the manifest.
- **Registry proxy cache poisoning or stale metadata**: When a private package is published, an upstream caching proxy with a 15-minute TTL on `/simple/<pkg>/` causes immediate downstream CI jobs to fail with `No matching distribution found`. Configure zero or short cache TTLs (under 30 seconds) on mutable metadata endpoints while caching immutable `.whl` / `.tgz` blobs indefinitely.
- **Leaked `.npmrc` or `.pypirc` tokens in container layers**: Passing registry tokens via `ARG` or `COPY .npmrc` in a `Dockerfile` bakes credentials into image history. Use BuildKit secret mounts (`RUN --mount=type=secret,id=npmrc ...`) so credentials never enter any image layer.

Next, see how to automate publishing from CI and control registry storage growth in [Retention and CI Integration](03-retention-and-ci.md).
