---
title: 'Chapter 23: Scripting Introduction'
---

# Chapter 23: Scripting Introduction

A **Bash shell script** automates repeatable administrative sequences in a version-controlled text file. Writing reliable scripts means using a proper shebang, strict error modes, double-quoted variable expansions, and `shellcheck` linting.

## Anatomy of a Safe Bash Script

```bash
#!/usr/bin/env bash
# backup-etc.sh — Snapshot /etc/ssh into a dated archive

set -euo pipefail   # Fail on error, unset variable, or failed pipe stage

readonly OUT_DIR="${1:-/tmp}"
archive="${OUT_DIR}/ssh-$(date -u +%Y%m%d).tar.gz"

tar -czf "$archive" /etc/ssh
echo "Created $archive"
```

### Key Foundations

- **Shebang (`#!`):** Must be the very first two bytes of the file (`#!/usr/bin/env bash` or `#!/bin/bash`). The kernel reads it during `execve()` to invoke the interpreter.
- **Executable permission:** Run `chmod +x backup-etc.sh` and execute via `./backup-etc.sh` (current directory `.` is intentionally **not** in `$PATH` for security).
- **Executing vs. Sourcing:**
  - `./script.sh` runs in a **child subshell** (its `cd` and variable assignments vanish on exit).
  - `source script.sh` (or `. script.sh`) executes inside the **current shell** (used for `~/.bashrc`, virtualenvs, and library helper functions).
- **Debugging:** Run `bash -x ./script.sh` (trace every expanded command) and `bash -n ./script.sh` (syntax check without executing), plus install **`shellcheck`** to catch quoting and word-splitting bugs automatically.
- **Security:** Never put `.` in `$PATH`, always quote `"$var"` expansions, never make shell scripts `setuid root` (Linux ignores the setuid bit on `#!` scripts to prevent race conditions), and avoid `eval` on untrusted input.
