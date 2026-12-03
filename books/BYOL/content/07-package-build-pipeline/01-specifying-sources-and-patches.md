---
title: Specifying Sources, Dependencies, and Patches
---

# Specifying Sources, Dependencies, and Patches

Every distribution package build starts from a declarative recipe—a Debian source package (`debian/control` + `debian/rules`), an RPM `.spec` file, an Alpine `APKBUILD`, or an Arch `PKGBUILD`. That recipe must pin exact upstream sources, verify their cryptographic and hash integrity, classify build-time versus runtime dependencies for isolated sandboxes, and apply distribution patches deterministically without silent misapplication.

## Anatomy of a Package Recipe

Despite syntax differences, all major packaging formats declare the same four core sections:

| Concern | Debian (`debian/`) | RPM (`.spec`) | Alpine (`APKBUILD`) | Arch (`PKGBUILD`) |
| :--- | :--- | :--- | :--- | :--- |
| Upstream sources | `debian/watch`, `.orig.tar.*` | `Source0`, `Source1` | `source="..."` | `source=(...)` |
| Integrity verification | `.dsc` + `debian/upstream/signing-key.asc` | Lookaside cache SHA-512 + `Source99` GPG | `sha512sums="..."` | `b2sums=(...)` + `validpgpkeys=(...)` |
| Build dependencies | `Build-Depends`, `Build-Depends-Arch` | `BuildRequires` | `makedepends`, `checkdepends` | `makedepends`, `checkdepends` |
| Patch application | `debian/patches/series` (`quilt`) | `Patch0:` + `%autosetup -p1` | `prepare()` + `patch` | `prepare()` + `patch` |

## Fetching and Verifying Upstream Sources

Hermetic distro builders (`sbuild`, `koji`/`mock`, `abuild`, `devtools`) fetch sources in an outer phase, verify checksums and signatures, and then disable network access completely during compilation.

### Immutable Tarballs vs Floating Archives

Never point `Source0` or `source=` at a mutable Git branch archive such as `https://github.com/org/proj/archive/refs/heads/main.tar.gz`. Even GitHub's tag-based `/archive/refs/tags/v1.2.3.tar.gz` URLs are generated dynamically by `git archive` and have historically changed byte-for-byte when upstream Git compression settings changed.

Prefer:

1. **Signed release tarballs** uploaded explicitly as release assets (`proj-1.2.3.tar.xz` + `proj-1.2.3.tar.xz.asc`).
2. **Pinned Git commits** when no release tarball exists, verified by commit hash rather than a mutable tag name.

### Cryptographic Verification and Checksums

Modern recipes pair strong content hashes (`SHA-512` or `BLAKE2b`) with upstream OpenPGP or Sigstore verification:

- **Debian**: Store the upstream maintainer's minimized public key in `debian/upstream/signing-key.asc` and configure `pgpsigurlmangle=s/$/.asc/` in `debian/watch` so `uscan` verifies every new tarball before importing it.
- **Arch Linux**: Populate `validpgpkeys=('...')` alongside `b2sums=(...)` in `PKGBUILD`; `makepkg` rejects the build if the `.sig`/`.asc` signature does not match an authorized fingerprint.
- **Alpine `abuild`**: Run `abuild checksum` to update `sha512sums` in `APKBUILD`.

```bash
# Example APKBUILD header with pinned tarball, SHA-512 verification, and separated dependencies
pkgname=minihttp
pkgver=1.4.2
pkgrel=0
pkgdesc="Minimal HTTP/2 static file server"
url="https://example.org/minihttp"
arch="all"
license="MIT"
makedepends="meson ninja openssl-dev zlib-dev"
checkdepends="curl"
source="https://example.org/releases/minihttp-$pkgver.tar.xz"

prepare() {
	default_prepare
}

build() {
	abuild-meson -Db_lto=true . output
	meson compile -C output
}

check() {
	meson test --no-rebuild --print-errorlogs -C output
}

package() {
	DESTDIR="$pkgdir" meson install --no-rebuild -C output
}

sha512sums="
9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08...  minihttp-1.4.2.tar.xz
"
```

### Handling Vendored Dependencies for Offline Builds

Language ecosystems (`cargo`, `go`, `npm`) fetch transitive dependencies from public registries during build time by default, which fails inside network-isolated distro sandboxes. Production distribution pipelines handle this by creating a secondary vendor tarball (`Source1: vendor.tar.zst`) alongside the upstream source:

- **Go**: Run `go mod vendor` when packaging, ship `vendor/` as `Source1`, and build with `-mod=vendor`.
- **Rust**: Run `cargo vendor` and configure `.cargo/config.toml` to point `[source.crates-io]` to `replace-with = "vendored-sources"` with `--offline --locked`.

## Classifying Build and Runtime Dependencies

Conflating host build tools with target libraries breaks cross-compilation and bloats minimal runtime images.

### Build-Host vs Target-Host Dependencies

When cross-compiling a `riscv64` package on an `x86_64` builder:

- **Build-machine tools** (`meson`, `cmake`, `pkgconf`, `bison`, `python3-native`) must execute on `x86_64`. In Debian `debian/control`, annotate these with `:native` (for example, `python3:native`). In Alpine `APKBUILD`, separate host tools into `makedepends_build` and target libraries into `makedepends_host`.
- **Target libraries** (`openssl-dev`, `zlib-dev`, `libssl-dev`) must match the target architecture (`riscv64`) so headers and `.so` symlinks resolve against the target sysroot.
- **Test-only dependencies** (`checkdepends` in Alpine/Arch, `<!nocheck>` build profiles in Debian `Build-Depends`, `%bcond_with check` in RPM) allow bootstrapping cycles to skip test suites when breaking circular dependencies.

### Automatic Shared-Library Dependency Extraction

Never hardcode shared library SONAMEs like `libssl3` or `libz.so.1` in runtime `Depends` unless the dependency is loaded dynamically via `dlopen()`. Package builders inspect ELF `DT_NEEDED` headers in the staging directory (`$pkgdir` / `%{buildroot}`) automatically:

- **Debian**: `dpkg-shlibdeps` reads ELF binaries and populates `${shlibs:Depends}` in `debian/control`.
- **RPM**: `rpmdeps` generates `libssl.so.3()(64bit)` `Requires` automatically during `%install` post-processing.
- **Alpine**: `abuild`'s `scanelf` pass populates `so:libssl.so.3` dependencies automatically.

> [!IMPORTANT]
> Only add explicit runtime `Depends` for interpreted scripts (Python, shell helpers), `dlopen()` plugins, D-Bus services, or runtime data packages that ELF `DT_NEEDED` scanning cannot detect.

## Patch Management and Hygiene

Distribution packages carry patches for three reasons: backporting security fixes without bumping major versions, fixing downstream filesystem paths or compiler flags, and temporarily working around upstream bugs.

### Strict Patch Application with `quilt` and `%autosetup`

Traditional `patch -p1` defaults to `--fuzz=2`, allowing a patch to apply even when surrounding context lines no longer match. Silent fuzz offsets can inject a security fix into the wrong function after an upstream refactor. Always enforce zero fuzz (`-F0` / `--fuzz=0`):

```ini
# RPM .spec using git-backed %autosetup with strict patch ordering
Name:           minihttp
Version:        1.4.2
Release:        1%{?dist}
License:        MIT
URL:            https://example.org/minihttp
Source0:        https://example.org/releases/%{name}-%{version}.tar.xz
Source1:        https://example.org/releases/%{name}-%{version}.tar.xz.asc
Patch0:         0001-fix-http2-stream-reset-dos.patch

BuildRequires:  gcc
BuildRequires:  meson
BuildRequires:  openssl-devel

%prep
%autosetup -p1 -S git
```

In Debian packaging, manage patches with `quilt` under `debian/patches/` listed in `debian/patches/series`, and include **DEP-3** metadata headers so future maintainers know whether a patch can be dropped on the next upstream release:

```diff
Description: Reject malformed HTTP/2 RST_STREAM frames before allocating state
Origin: upstream, https://example.org/minihttp/commit/a1b2c3d4
Bug: https://bugs.example.org/show_bug.cgi?id=4821
Applied-Upstream: 1.4.3
Last-Update: 2026-02-14
---
--- a/src/h2_stream.c
+++ b/src/h2_stream.c
@@ -114,6 +114,9 @@ int h2_handle_rst_stream(struct h2_conn *c, uint32_t sid) {
+    if (sid == 0 || sid > c->max_stream_id) {
+        return -EINVAL;
+    }
     return h2_close_stream(c, sid);
 }
```

### Automating Clean Patch Creation with `quilt`

```bash
export QUILT_PATCHES=debian/patches
quilt new 0002-use-system-ca-bundle.patch
quilt add src/tls_config.c
# Edit src/tls_config.c
quilt refresh -p ab --no-timestamps --no-index
quilt header -e  # Add DEP-3 Origin/Forwarded/Last-Update headers
```

Using `--no-timestamps --no-index` keeps patches minimal and reproducible across rebases.

## Common Failure Modes

- **Dirty host environment masking missing `BuildRequires`**: Building with `dpkg-buildpackage` or `rpmbuild` directly on a developer workstation succeeds because `libfoo-dev` happens to be installed locally, then fails in clean `sbuild`/`mock`/`abuild` chroots. Always validate recipes inside a clean chroot or container builder.
- **Floating tarball checksum drift**: Upstream re-tagging a release or GitHub changing gzip headers breaks `sha512sums` across rebuilds. Mirror verified tarballs to your distribution's own lookaside cache (`fedpkg`, `apt` source pool, or object storage).
- **Patch fuzz silent corruption**: Applying patches without `--fuzz=0` during a minor version bump can apply a hunk several lines off, compiling cleanly while introducing logic bugs or regressions.
- **Network calls during `%build` or `%check`**: Submodules, `pip`, `cargo`, or unit tests attempting DNS lookups fail in hermetic build environments. Patch tests to skip live network checks or vendor dependencies into `Source1`.

Related chapters: [Build Systems: Autotools, Meson, and CMake](02-build-systems-autotools-meson-cmake.md), [Cross-Compilation of Packages](03-cross-compilation-of-packages.md), and [Reproducible Builds and Determinism](04-reproducible-builds-and-determinism.md).
