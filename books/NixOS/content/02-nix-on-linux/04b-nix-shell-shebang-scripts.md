---
title: 'Self-contained scripts with #! nix-shell / #! nix'
---

# Self-contained scripts with `#! nix-shell` / `#! nix`

A standalone operational script often needs `jq`, `curl`, `age`, or specific Python libraries that are absent from a minimal Linux host. Instead of maintaining a `flake.nix` and `flake.lock` for a single 40-line utility, you can embed the dependency list directly in the script's `#!` header so any host with Nix can run `./script` directly.

## How a Nix shebang starts

Linux `execve(2)` only parses the first line of an executable script (`#!/usr/bin/env nix` or `#!/usr/bin/env nix-shell`). When `nix` or `nix-shell` starts, it re-reads the script file, collects all subsequent `#! nix` or `#! nix-shell` directive lines, realizes the required `/nix/store` closure, and then `exec`s the target interpreter on the script:

![Execution flow of a #! nix-shell or #! nix shebang script from kernel execve through Nix store realization to interpreter launch](../../images/diagram-nix-shebang.svg)

Because `#` starts a comment in Bash, Python, Ruby, and Perl, the `#! nix` / `#! nix-shell` lines are ignored by the final interpreter when the script runs.

## Modern `#! nix` shebangs (flakes-native)

When `nix-command` and `flakes` are enabled, `#!/usr/bin/env nix` provides concise, flake-backed dependency resolution with automatic evaluation caching.

### Bash script with CLI dependencies

```bash
#!/usr/bin/env nix
#! nix shell nixpkgs#bash nixpkgs#curl nixpkgs#jq --command bash

set -euo pipefail

curl -fsSL https://api.github.com/zen | jq -R '{quote: .}'
```

Make it executable and run it:

```bash
chmod +x ./zen-quote
./zen-quote
```

### Python script with third-party packages

```python
#!/usr/bin/env nix
#! nix shell nixpkgs#python3Packages.httpx nixpkgs#python3Packages.rich --command python3

import httpx
from rich import print

resp = httpx.get("https://httpbin.org/json", timeout=10.0)
print(resp.json())
```

### Pinning `nixpkgs` inside `#! nix`

Referencing `nixpkgs#...` resolves against the host's flake registry, which can differ across machines. For deterministic execution on any host, pin a specific `nixpkgs` commit SHA directly in the header:

```bash
#!/usr/bin/env nix
#! nix shell github:NixOS/nixpkgs/e5a8c9f5b7d2c1a4e8b9f0d1c2a3b4e5f6071829#bash github:NixOS/nixpkgs/e5a8c9f5b7d2c1a4e8b9f0d1c2a3b4e5f6071829#jq --command bash

set -euo pipefail
echo '{"status":"pinned"}' | jq .
```

## Classic `#! nix-shell` shebangs

`#!/usr/bin/env nix-shell` remains widely used because it works even on hosts where `flakes` are disabled, and it supports `--pure` to scrub host environment variables.

### Bash and Python with `#! nix-shell`

```bash
#!/usr/bin/env nix-shell
#! nix-shell -i bash -p jq age
#! nix-shell --pure

set -euo pipefail
jq --version
age --version
```

For Python packages, pass a `python3.withPackages` expression quoted in `-p`:

```python
#!/usr/bin/env nix-shell
#! nix-shell -i python3 -p "python3.withPackages (ps: [ ps.httpx ps.pyyaml ])"

import yaml
import httpx

print(yaml.safe_dump({"httpx_version": httpx.__version__}))
```

### Pinning `nixpkgs` in `#! nix-shell`

Pass `-I nixpkgs=...` pointing to an immutable GitHub archive URL:

```bash
#!/usr/bin/env nix-shell
#! nix-shell -i bash -p jq
#! nix-shell -I nixpkgs=https://github.com/NixOS/nixpkgs/archive/e5a8c9f5b7d2c1a4e8b9f0d1c2a3b4e5f6071829.tar.gz

jq --version
```

> [!TIP]
> Passing `--pure` to `#! nix-shell` strips the host's `PATH`, `PYTHONPATH`, and `LD_LIBRARY_PATH`. If the script still needs a specific host variable (such as `KUBECONFIG` or `AWS_PROFILE`), preserve it explicitly with `--keep KUBECONFIG`.

## When to graduate to `flake.nix`

Shebang scripts are ideal for single-file utilities, dotfiles helpers, and quick automation. Graduate a script to a proper `flake.nix` using `pkgs.writeShellApplication` or a `devShell` when any of the following apply:

- The script grows into multiple files or needs unit tests (`nix flake check`).
- You want `flake.lock` version-bump automation rather than editing commit hashes inside script headers.
- The script runs in high-frequency loops where even cached flake evaluation overhead (~100 ms) is undesirable; a built `writeShellApplication` binary in `/nix/store` starts in `< 5 ms`.

## Common failure modes

### Forgetting `--command <interpreter>` in `#! nix shell`

Writing `#! nix shell nixpkgs#bash nixpkgs#jq` without `--command bash` causes `nix shell` to spawn an interactive subshell instead of executing the script body. Always end the `#! nix shell` line with `--command <interpreter>` (or `-i <interpreter>` in `#! nix-shell`).

### Host `PYTHONPATH` or `NODE_PATH` leaking into the script

Without `--pure` (in `nix-shell`) or explicit environment hygiene, host variables like `PYTHONPATH` can cause Nix's Python interpreter to import incompatible host wheels compiled against the host's `glibc`. Use `--pure` with `#! nix-shell`, or pass `--ignore-environment` (with `env`) when running `#! nix` in dirty host shells.

### CRLF line endings or missing execute bit

Windows-style `\r\n` line endings break Linux shebang parsing with `/usr/bin/env: ‘nix\r’: No such file or directory`. Ensure scripts use LF line endings and `chmod +x` before execution.

### Languages where `#` is not a comment

Languages such as JavaScript, TypeScript, or Go reject `#!` lines after line 1 as syntax errors. For those languages, use a `bash` shebang wrapper or package the tool as a flake derivation instead.
