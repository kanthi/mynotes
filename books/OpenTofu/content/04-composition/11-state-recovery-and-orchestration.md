---
title: State Recovery, Splitting, and Multi-Root Orchestration
---

# State Recovery, Splitting, and Multi-Root Orchestration

Teams rarely start with clean root-module boundaries. Most begin with one repository and one state file that grows until `tofu plan` takes ten minutes and a database team is blocked behind a Kubernetes ingress change. This chapter covers how to split a monolith state safely, recover from stuck locks or corrupted state files, and coordinate dozens of small roots with Terragrunt, CI DAGs, or TACOS platforms.

![Splitting a monolithic OpenTofu state via backup and state mv into isolated network, database, and app roots coordinated by a DAG orchestrator.](../../images/diagram-opentofu-state-split-orchestration.svg)

## Learning goals

- Split a monolithic state into blast-radius-isolated roots without recreating live resources
- Recover cleanly from orphaned state locks, interrupted applies, and damaged state files
- Understand how Terragrunt, CI pipelines, and TACOS runners orchestrate multi-root DAGs
- Distinguish OpenTofu 1.13.2 capabilities from HashiCorp's proprietary Stacks feature

## Splitting and Merging State Safely

Before touching a single resource address in production, treat state surgery with the same discipline as a database migration.

### Rule Zero: Snapshot Every Involved State First

Always pull an offline, verified backup of both source and destination states before running `state mv` or `state rm`:

```bash
tofu state pull > "backup-source-$(date -u +%Y%m%dT%H%M%SZ).tfstate"
```

If client-side state encryption is enabled ([State Management and Backends](../03-providers-and-state/07-state-and-backends.md)), keep the passphrase or KMS access available for recovery, and remember that `tofu state pull` outputs decrypted JSON to stdout—store backups in an encrypted, access-controlled location and delete local copies when finished.

### Pattern 1: Splitting a Monolith With `tofu state mv`

Suppose `roots/monolith` currently owns a VPC, an RDS database, and an EKS cluster in one state file, and you want to extract the VPC into `roots/network`:

1. Create `roots/network/` with the exact HCL blocks for `aws_vpc`, subnets, and route tables copied from `roots/monolith/`. Run `tofu init` in `roots/network/`.
2. Pull the monolith state and the empty network state locally, or pass state files explicitly. Working against pulled files and pushing once verified prevents half-finished migrations if your network drops:

```bash
# 1. Pull both states to an encrypted temporary directory
cd roots/monolith && tofu state pull > /tmp/split/monolith.tfstate
cd ../network    && tofu state pull > /tmp/split/network.tfstate

# 2. Move the VPC module or individual resources from monolith -> network
tofu state mv \
  -state=/tmp/split/monolith.tfstate \
  -state-out=/tmp/split/network.tfstate \
  module.vpc module.vpc
```

3. Remove the VPC HCL blocks from `roots/monolith/` and replace references with a `data "terraform_remote_state" "network"` block (or explicit `data "aws_vpc"` lookup).
4. Push both modified states back (respecting serial numbers) and run `tofu plan` in **both** roots:

```bash
cd roots/network
tofu state push /tmp/split/network.tfstate
tofu plan -detailed-exitcode   # Must exit 0 (No changes)

cd ../monolith
tofu state push /tmp/split/monolith.tfstate
tofu plan -detailed-exitcode   # Must exit 0 (No changes)
```

> [!CAUTION]
> Never ignore a non-zero plan diff after a state split. If `roots/monolith` plans to destroy a subnet or `roots/network` plans to create a duplicate VPC, an address or attribute drifted during the copy. Fix the HCL or restore from `backup-source-*.tfstate` immediately before running `apply`.

### Pattern 2: Declarative Cross-Root Migration (`removed` + `import`)

When you want every step audited in Git pull requests rather than imperative `tofu state mv` commands:

1. In the source root, delete the resource block and add a `removed` block with `lifecycle { destroy = false }` ([Refactoring Without Replacement](08a-refactoring-moved-removed.md)). Apply so the source state drops ownership without touching the cloud object.
2. In the destination root, add the resource HCL and an `import` block ([Provisioners and Importing Existing Infrastructure](10-provisioners-and-import.md)). Run `tofu plan` and verify an import-only plan with zero in-place changes, then apply.

The `removed` + `import` workflow leaves a complete Git history and works natively inside GitOps PR pipelines where operators lack direct `tofu state push` permissions.

## Lock and State Corruption Recovery

### Resolving Stuck Locks Safely

When a CI runner is killed (`SIGKILL`) or loses connectivity mid-apply, the backend lock remains held and blocks subsequent runs:

```text
Error: Error acquiring the state lock
Lock Info:
  ID:        7a3f9b2c-1e4d-4c8b-9a12-0d5f3b8c9e10
  Path:      example-tofu-state/network/terraform.tfstate
  Operation: OperationTypeApply
  Who:       runner@ci-node-04
  Created:   2026-11-28 08:14:22 UTC
```

Before unlocking, follow this three-step check:

1. **Confirm no process is still running.** Inspect CI job logs or check with the team named in `Who`. Unlocking while an apply is actually in flight causes two concurrent writers to race and corrupt state.
2. **Unlock using the exact Lock ID:**

```bash
tofu force-unlock 7a3f9b2c-1e4d-4c8b-9a12-0d5f3b8c9e10
```

3. **Run `tofu plan` immediately.** An interrupted apply often leaves one resource half-created (or created in the cloud API before OpenTofu wrote its ID to state). A fresh `tofu plan` tells you whether the next step is a normal apply or an `import` of the orphaned object.

### Recovering a Corrupted or Accidentally Overwritten State

If someone ran `tofu state rm` on the wrong module or pushed a truncated file:

1. **Restore from backend versioning.** S3 object versioning, GCS object generations, and Azure Blob soft-delete keep prior snapshots. Download the last known-good version from the bucket console/CLI.
2. **Inspect the serial number.** OpenTofu refuses `tofu state push` if the uploaded file's `"serial"` is lower than the remote state's current serial (preventing accidental rollbacks). If you must restore an older snapshot, increment `"serial"` by 1 above the current remote serial—or pass `-force` only after verifying nobody else has written valid newer resources.
3. **Refresh and reconcile.** Run `tofu plan -refresh-only` first to inspect what changed in the cloud between the backup timestamp and now, then apply the refresh before resuming normal changes.

## Multi-Root Orchestration Patterns

Splitting a large estate into 20 or 100 small roots solves blast radius, but creates an orchestration problem: how do you pass outputs between roots and apply them in dependency order?

### Terragrunt (DRY Configs and DAG Execution)

[Terragrunt](https://terragrunt.gruntwork.io/) wraps the `tofu` binary to keep backend/provider boilerplate DRY and execute a dependency graph across directories:

```hcl
# live/prod/app/terragrunt.hcl
terraform {
  source = "oci://ghcr.io/acme/tofu-modules/app?tag=2.1.0"
}

include "root" {
  path = find_in_parent_folders("root.hcl")
}

dependency "network" {
  config_path = "../network"
  mock_outputs = {
    vpc_id     = "vpc-00000000"
    subnet_ids = ["subnet-00000001", "subnet-00000002"]
  }
  mock_outputs_allowed_terraform_commands = ["validate", "plan"]
}

inputs = {
  vpc_id     = dependency.network.outputs.vpc_id
  subnet_ids = dependency.network.outputs.subnet_ids
}
```

Point Terragrunt explicitly at OpenTofu (`export TERRAGRUNT_TFPATH=tofu` or `terraform_binary = "tofu"` in `root.hcl`), then run `terragrunt run-all plan` or `terragrunt run-all apply`. Terragrunt builds the DAG from `dependency` blocks, applies `network` before `app`, and fails downstream nodes if an upstream apply fails.

### OpenTofu vs Terraform Stacks

> [!IMPORTANT]
> **Compatibility note.** HashiCorp introduced "Stacks" (`.tfcomponent.hcl` / `.tfdeploy.hcl`) as a commercial workflow in HCP Terraform and Terraform CLI 1.9+. **OpenTofu 1.13.2 does not implement Stacks.** Do not copy `.tfcomponent.hcl` files into an OpenTofu repository. In OpenTofu, multi-environment and multi-component orchestration is handled by root-per-environment directories driven by Terragrunt, CI DAG workflows (`needs:` matrices), or an external TACOS platform.

### Atlantis and TACOS (OpenTofu Automation Platforms)

For teams operating Git-driven pull-request workflows across many roots without wrapping HCL in Terragrunt:

- **Atlantis** runs as a self-hosted webhook server that listens to pull requests, locks a root directory per PR until merged or unlocked, posts `tofu plan` diffs as PR comments, and runs `tofu apply` when an authorized reviewer comments `atlantis apply`. Configure `atlantis.yaml` with `execution_order_group` to sequence `network` before `app` and use `tofu` as the default executable.
- **TACOS platforms** (Spacelift, Scalr, env0, Digger) extend that PR loop with managed runner pools, OPA/Conftest policy gates, scheduled drift detection, cross-stack output triggers, and per-root OIDC role assumption.

Whichever orchestrator you pick, keep the underlying OpenTofu roots plain, runnable directly with `tofu plan` during an outage if the orchestrator itself is down.

## Verification Checklist for State Splits and Recovery

- Every state surgery starts with `tofu state pull > backup.tfstate` stored outside the repo.
- Both source and destination roots produce exit code `0` on `tofu plan -detailed-exitcode` immediately after the split.
- `tofu force-unlock` is executed only after confirming no runner process is still mutating state.
- Orchestrators (`terragrunt`, Atlantis, or CI DAGs) enforce `network -> data -> app` ordering and never share a single state lock across unrelated environments.

## Summary

- Split oversized states carefully with offline backups + `tofu state mv` or declarative `removed` + `import` blocks, proving correctness with empty plans on both sides.
- Treat `force-unlock` and `state push` as break-glass operations preceded by process verification and followed by `tofu plan -refresh-only`.
- Coordinate multiple roots with Terragrunt DAGs, CI `needs:` pipelines, or Atlantis/TACOS—remembering that OpenTofu 1.13.2 uses root modules and external orchestration rather than HashiCorp's proprietary Stacks syntax.
