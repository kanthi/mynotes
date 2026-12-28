# `tofu init` Is an Execution Boundary: Early Evaluation and the Symlink Bypass

Most operators treat `tofu init` as a download step and `tofu plan` as the first moment third-party code runs. Since OpenTofu 1.8 that mental model is wrong. Early evaluation lets `module` `source` and `version` arguments (and backend configuration) reference variables, locals, and functions, so part of a remote module's configuration is evaluated **during installation** — before you have had any chance to inspect what was fetched. In December 2026 that boundary produced two security advisories five days apart, and together they are a compact lesson in how filesystem guardrails fail.

This chapter builds on [Security and Secrets](12-security-and-secrets.md) and the module material in [Modules](../04-composition/08-modules.md).

## What happened

- **17 December 2026 — GHSA-6v8p-grxf-g7q5** (moderate, CVSS 6.1), fixed in 1.13.12 and 1.12.14. Remote modules could use filesystem functions during early evaluation to read local files and transmit their contents during `tofu init`. The fix put guardrails around filesystem access functions for remote module sources — confining reads to the module's own package and disabling `fileset` in early evaluation.
- **22 December 2026 — GHSA-3mc8-9hxh-qf8w** (moderate, no CVE assigned), fixed in **1.13.13** and **1.12.15**. Workarounds using symlinks and specific filesystem paths bypassed those guardrails, again allowing a third-party module to obtain and transmit arbitrary local files during installation. The second fix fully resolves all symlinks during module source parsing, so the boundary checks judge the canonical target rather than the path as written.

Affected versions are **1.8.0 and later** — every release with early evaluation. Note what that means for patching: upgrading for the first advisory was not enough, and a fleet pinned to 1.13.12 or 1.12.14 for exactly one week was still exposed. CI images, devcontainers, and runner templates pin OpenTofu just as surely as workstations do; audit all of them.

```bash
tofu --version   # want 1.13.13+ on the 1.13 line, 1.12.15+ on the 1.12 line
```

## Why the first fix was not enough

The pattern is worth internalising because it recurs in every sandbox that checks paths:

1. A guardrail that inspects the path **as written** is checking a name, not a file. A symlink inside the allowed package can point anywhere on disk, so "inside the package" is only true until the filesystem resolves the link.
2. Canonicalisation has to happen **before** the boundary decision, on every path the evaluator can reach — including paths constructed from variables and function results, not just literal strings in the source.
3. The evaluation boundary is the security boundary. Once expressions run during `init`, `init` inherits the threat model of `plan`: untrusted input, local credentials in the environment, and network egress to transmit whatever was read.

> [!IMPORTANT]
> OpenTofu's own stated assumption is that you only run `tofu init` in a directory whose contents you trust. The advisories exist because the exploiting code was *not* in that directory — it was fetched from a remote source during `init` itself. The goal is that installing remote dependencies and then inspecting them locally is safe, provided everything already on local disk is trustworthy. Even on a patched version, review newly fetched packages before running `tofu plan` or any other command.

## Hardening checklist

- **Upgrade** to 1.13.13 / 1.12.15 or later everywhere OpenTofu runs, including CI images and pinned tool versions in Dockerfiles and devcontainers.
- **Pin module sources to content, not names.** If you cannot upgrade immediately, the advisory recommends source addresses that include a checksum: Git repositories pinned with `ref` to a specific commit, or OCI Distribution repositories pinned with `digest` to a specific manifest. A mutable branch or version tag lets a compromised upstream change what `init` evaluates without any diff in your repository. (Git commit IDs rest on SHA-1, which has known weaknesses — another reason to prefer digest-pinned OCI artefacts where you can.)
- **Review before `init`, not after.** For a new third-party module, read the source at the pinned revision before the first `init` that fetches it; afterwards, treat version bumps as code review, because early evaluation means the bump executes during installation.
- **Keep credentials out of the fetch step.** Run `init` for unreviewed modules in a sandbox or disposable CI job with no cloud credentials present, and scope credentials to the `plan`/`apply` jobs that need them. An exfiltration bug can only send what the process can read.
- **Mirror what you depend on.** Organisations that exclusively use in-house modules or third-party modules mirrored into locally controlled sources can lean on publication controls for those mirrors — the advisory explicitly recognises this as a valid compensating control.
- **Keep the existing supply-chain controls** from [Security and Secrets](12-security-and-secrets.md): committed `.terraform.lock.hcl`, `-lockfile=readonly` in CI, and immutable module pins. This incident is what those controls are for; the lockfile governs providers, and digest/commit pins govern modules.

## The general lesson

Any tool that evaluates expressions to decide *what to download* has moved code execution earlier than its users expect — package managers with install scripts are the familiar example, and early evaluation puts IaC module installation in the same category. When you adopt a feature like that, re-ask the boring questions: what runs, when, with which credentials in scope, and what can it read? The five-day gap between these two advisories is also the honest rhythm of hardening an evaluation boundary: the first fix defines the perimeter, and adversarial review immediately tests its edges. Plan patch cadence for your IaC toolchain the way you already do for language runtimes.

## Sources

- OpenTofu advisory GHSA-3mc8-9hxh-qf8w, 22 December 2026: <https://github.com/opentofu/opentofu/security/advisories/GHSA-3mc8-9hxh-qf8w>
- OpenTofu advisory GHSA-6v8p-grxf-g7q5, 17 December 2026: <https://github.com/opentofu/opentofu/security/advisories/GHSA-6v8p-grxf-g7q5>
- OpenTofu v1.13.13 / v1.12.15 releases, 22 December 2026 (security advisory resolution).
