---
title: How Nix computes a store path
---

# How Nix computes a store path

Every object in `/nix/store` has a path of the form `<storeDir>/<32-char-nixbase32>-<name>`, such as `/nix/store/4y5...x9q-hello-2.12.1`. That 32-character prefix is not a random UUID and is not always a direct hash of the output files. For input-addressed derivations, Nix computes the output path **before the build ever runs**, using a deterministic pipeline of fingerprint formatting, SHA-256 hashing, 160-bit XOR folding, and Nix-specific base-32 encoding.

![Pipeline diagram showing inner fingerprint, inner digest, outer fingerprint, SHA-256, 20-byte XOR-fold compression, and Nix base-32 encoding into a store path](../../images/diagram-store-path-computation.svg)

## Step 1: Build the outer fingerprint string

Nix constructs a colon-delimited ASCII fingerprint string whose prefix depends on the **store path kind**:

### Text paths (`builtins.toFile` and `.drv` files)

For plain text files written directly to the store (including `.drv` ATerm files):

```text
text:<sha256-hex(contents)>:<storeDir>:<name>
```

If the text file references other store paths (sorted lexicographically), each reference is appended before `<sha256-hex>`:

```text
text:<ref1>:<ref2>:...:<sha256-hex(contents)>:<storeDir>:<name>
```

### Fixed-output and source paths (`builtins.path`, FODs, CA outputs)

For a recursive directory/file serialized as a **NAR** (Nix Archive):

```text
fixed:r:sha256:<nar-sha256-hex>:<storeDir>:<name>
```

For a **flat** single file (non-recursive, `outputHashMode = "flat"`):

```text
fixed:sha256:<file-sha256-hex>:<storeDir>:<name>
```

If the path has no references, `source:sha256:<nar-sha256-hex>:<storeDir>:<name>` is used for imported sources (`nix store add-path` / path literals).

### Input-addressed derivation outputs (`out`, `dev`, `lib`, ...)

For a standard derivation output named `<outputName>` (e.g., `out`):

```text
output:<outputName>:sha256:<inner-digest-hex>:<storeDir>:<name>
```

Notice what is **not** in the outer fingerprint: the actual build result. Instead, `<inner-digest-hex>` is the SHA-256 of the **inner fingerprint** (`hashDerivationModulo`):
1. Take the `.drv` ATerm representation.
2. Clear every output path field in the `outputs` list to `""` (empty string) and clear the corresponding `env` output variables to `""`.
3. Recursively replace every input derivation path in `inputDrvs` with its own 64-character hex `hashDerivationModulo` digest.
4. Compute SHA-256 over the resulting normalized ATerm bytes.

Because step 3 recurses through every `inputDrv`, changing a single flag in `glibc` or `gcc` changes the inner digest of every downstream `.drv`, cascading new `/nix/store` output paths across the entire dependency graph before a single compiler runs.

> [!NOTE]
> For **content-addressed (CA) derivations**, the output path is not known at instantiation time. During the build, Nix uses a placeholder hash; after the build finishes, it computes the NAR hash of the output and derives the final store path using `fixed:r:sha256:<nar-sha256-hex>:<storeDir>:<name>`, recording the mapping in the realisations table. See [CA derivations](05-ca-derivations.md).

## Step 2: Hash, XOR-fold to 160 bits, and Nix base-32 encode

Once the outer fingerprint string `fp` is constructed, Nix turns it into the 32-character store hash in three deterministic steps:

1. **SHA-256**: Compute the 32-byte digest `h = sha256(fp)`.
2. **XOR-fold (`compressHash` to 20 bytes)**: Fold the 32 bytes down to 20 bytes (160 bits) by XORing bytes `20..31` onto `0..11`:
   ```text
   out[i % 20] ^= h[i]   for i in 0..31
   ```
3. **Nix base-32 encoding**: Encode the 20-byte (160-bit) buffer into 32 characters (`160 / 5 = 32`) using Nix's custom alphabet:
   ```text
   0123456789abcdfghijklmnpqrsvwxyz
   ```
   Nix omits `e`, `o`, `u`, and `t` to avoid accidental English profanity in generated store paths, and processes the 20-byte buffer from **most-significant byte (index 19) down to least-significant byte (index 0)**.

## Runnable verification against `nix`

The following Python script implements the exact `compressHash` + Nix base-32 algorithm and verifies it against `builtins.toFile` (a `text:` store path):

```python
#!/usr/bin/env python3
import hashlib
import subprocess

NIX_BASE32 = "0123456789abcdfghijklmnpqrsvwxyz"

def compress_hash(digest: bytes, size: int = 20) -> bytes:
    out = bytearray(size)
    for i, b in enumerate(digest):
        out[i % size] ^= b
    return bytes(out)

def nix_base32_encode(data: bytes) -> str:
    # 160 bits -> 32 base-32 chars, MSB-first (index 31 down to 0)
    chars = []
    num_chars = (len(data) * 8 - 1) // 5 + 1
    for n in range(num_chars - 1, -1, -1):
        b = n * 5
        i = b // 8
        j = b % 8
        c = (data[i] >> j) & 0x1F
        if i + 1 < len(data):
            c |= (data[i + 1] << (8 - j)) & 0x1F
        chars.append(NIX_BASE32[c])
    return "".join(chars)

def compute_text_store_path(name: str, content: bytes, store_dir: str = "/nix/store") -> str:
    content_hash = hashlib.sha256(content).hexdigest()
    fingerprint = f"text:sha256:{content_hash}:{store_dir}:{name}".encode("utf-8")
    compressed = compress_hash(hashlib.sha256(fingerprint).digest(), 20)
    return f"{store_dir}/{nix_base32_encode(compressed)}-{name}"

if __name__ == "__main__":
    name = "hello-probe.txt"
    content = b"nix-store-path-check\n"
    computed = compute_text_store_path(name, content)

    actual = subprocess.check_output(
        ["nix", "eval", "--raw", "--impure", "--expr",
         f'builtins.toFile "{name}" "nix-store-path-check\n"'],
        text=True,
    ).strip()

    print(f"Computed: {computed}")
    print(f"Actual:   {actual}")
    assert computed == actual, "Mismatch!"
    print("Exact byte-for-byte match.")
```

Run it in any environment with `nix` and `python3`:

```bash
python3 verify_store_path.py
```

## Failure modes and edge cases

- **Non-default `storeDir` (`NIX_STORE`)**: Because `<storeDir>` is baked directly into the outer fingerprint string, changing the store directory from `/nix/store` to `/opt/nix/store` changes every single store path hash, making upstream binary caches (`cache.nixos.org`) unusable without recompiling everything.
- **Invalid characters in `name`**: Nix store path names only allow `[0-9a-zA-Z+\-_?=.]` and cannot start with `.`. Passing spaces, slashes, or trailing newlines (for example from an untrimmed `builtins.readFile`) fails store path validation at evaluation time.
- **Collision resistance**: Compressing 256 bits to 160 bits via XOR folding preserves 80-bit collision resistance (`2^80` birthday bound)—adequate against accidental collisions, though `ValidPaths` in `db.sqlite` always stores the full 256-bit `narHash` for cryptographic verification.

> [!IMPORTANT]
> Never truncate or hand-edit store path hashes in scripts; always let `nix hash` or the daemon compute and register paths. See [store and daemon](03-store-daemon.md) for how `ValidPaths` stores the full `narHash` alongside the path, and [CA derivations](05-ca-derivations.md) for post-build path resolution.
