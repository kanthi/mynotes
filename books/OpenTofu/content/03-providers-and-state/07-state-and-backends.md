---
title: State Management and Backends
---

# State Management and Backends

OpenTofu state maps resource addresses such as `aws_vpc.main` to remote object identities. Each snapshot has a **lineage** identifying its history and a **serial** identifying a revision within that history. The serial advances as new snapshots are written. A higher number from another lineage tells you nothing about which deployment is newer.

## Remote Backends and Native Locking

The [local backend](https://opentofu.org/docs/language/settings/backends/local/) uses operating-system locking. Two runners with separate copies of the same file can each acquire a local lock while making incompatible changes. Teams need a shared state location with appropriate access controls, locking and recovery history. Verify what the chosen backend supports.

### Compare snapshots before recovery

Suppose a failed job left a local snapshot and a colleague has already restarted the pipeline. Pause writers and confirm the backend and workspace before comparing metadata.

| Remote | Local | Interpretation |
| --- | --- | --- |
| A, serial 42 | A, serial 41 | The local snapshot is older. It could discard a later update. |
| A, serial 42 | B, serial 99 | Different histories. Check the workspace and backend selection. |
| A, serial 42 | A, serial 43 | A candidate for investigation. Verify the failed operation and actual remote objects before deciding which snapshot to retain. |

These are diagnostic examples. A serial alone never authorizes overwriting state. Read the [state push safeguards](https://opentofu.org/docs/cli/commands/state/push/) before planning recovery.

### S3 Backend with Native S3 Locking

Since OpenTofu 1.10, the `s3` backend supports native S3 conditional-write locking (`use_lockfile = true`), eliminating the legacy DynamoDB lock table:

```hcl
terraform {
  backend "s3" {
    bucket       = "acme-platform-tofu-state"
    key          = "prod/network/terraform.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}
```

OpenTofu creates a `.tflock` object alongside the state file using S3 conditional `If-None-Match: *` requests during `plan` and `apply`, and removes it when the operation finishes.

Pair the backend configuration with these storage-layer controls on the bucket itself:

- **Versioning enabled**: Every `apply` writes a new object version, enabling point-in-time recovery after an accidental deletion or corrupted write.
- **Public access blocked** and **TLS-only bucket policy**: Rejects non-HTTPS requests (`aws:SecureTransport = false`).
- **Partial backend configuration**: Keep `backend "s3" {}` empty in shared modules or environment templates and pass environment-specific keys at `tofu init -backend-config=envs/prod.s3.tfbackend`.

> [!NOTE]
> OpenTofu 1.11+ also supports S3 object tagging on state files via `state_tags` in the `s3` backend block, allowing FinOps and security scanners to classify state objects by environment or compliance tier.

### Sharing Outputs Without terraform_remote_state

The `terraform_remote_state` data source reads another root module's entire state file. This pattern introduces two operational hazards:

1. **Over-privileged IAM**: Reading `terraform_remote_state` requires read access to the upstream state file, which may contain secrets or unrelated resource attributes.
2. **Blast-radius coupling**: If the upstream state is encrypted or refactored, downstream plans break.

Prefer publishing explicit integration values (VPC IDs, subnet lists, OIDC issuer URLs) into SSM Parameter Store, Consul, or an internal catalog and reading them via targeted `data` sources.

## Client-Side State and Plan Encryption

Server-side encryption (such as S3 SSE-KMS) protects disks at rest, but anyone with `s3:GetObject` and KMS decrypt permissions—or anyone who downloads a local `tfplan` artifact—can read plaintext state and plan contents. OpenTofu solves this with **client-side encryption** before bytes ever leave the runner:

![OpenTofu client-side state and plan encryption using AES-GCM with KMS, OpenBao, or PBKDF2 before uploading to a locked, versioned remote backend.](../../images/diagram-opentofu-state-encryption.svg)

Encryption is configured inside the `terraform` block using a `key_provider`, an encryption `method`, and bindings for `state` and `plan`:

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "state_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/1234abcd-12ab-34cd-56ef-1234567890ab"
      region     = "us-east-1"
    }

    method "aes_gcm" "encrypted" {
      keys = key_provider.aws_kms.state_key
    }

    state {
      method   = method.aes_gcm.encrypted
      enforced = true
    }

    plan {
      method   = method.aes_gcm.encrypted
      enforced = true
    }
  }
}
```

OpenTofu supports multiple `key_provider` plugins:

- **`aws_kms`**, **`gcp_kms`**, **`azure_vault`**: Cloud KMS envelope encryption using IAM/OIDC runner identity.
- **`openbao`**: Transit secrets engine integration for self-hosted or multi-cloud environments.
- **`pbkdf2`**: Passphrase-derived key for air-gapped or local workflows (supplied via `TF_VAR_*` or environment variables, never hardcoded).

### Zero-Downtime Migration and Key Rotation with fallback

Enabling `enforced = true` on an existing unencrypted state fails immediately because OpenTofu cannot decrypt the prior plaintext state. Use a `fallback` block during migration or key rotation:

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "new_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/new-key-id"
      region     = "us-east-1"
    }

    key_provider "aws_kms" "old_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/old-key-id"
      region     = "us-east-1"
    }

    method "aes_gcm" "primary" {
      keys = key_provider.aws_kms.new_key
    }

    method "aes_gcm" "previous" {
      keys = key_provider.aws_kms.old_key
    }

    # For migrating from unencrypted state, use method "unencrypted" "migrate" {}
    state {
      method = method.aes_gcm.primary

      fallback {
        method = method.aes_gcm.previous
      }
    }
  }
}
```

On the next `tofu apply`, OpenTofu decrypts the existing state with `fallback`, re-encrypts it with `primary`, and writes the new ciphertext to the backend. Once all environments have rotated, remove the `fallback` block and set `enforced = true`.

> [!CAUTION]
> Never delete or schedule deletion on a KMS key—or lose a PBKDF2 passphrase—while any state version or saved plan file encrypted with it is still needed. Client-side encryption is unrecoverable without the decryption key.

## Inspecting and Refactoring State Safely

Routine state inspection uses read-only subcommands:

```bash
tofu state list
tofu state show 'aws_vpc.main'
tofu state pull > backup.tfstate
```

For structural refactoring—renaming resources, moving resources into modules, or dropping legacy resources without destroying them—use declarative `moved` and `removed` blocks in `.tf` files rather than imperative `tofu state mv` or `tofu state rm` commands. Declarative blocks are code-reviewed, repeatable across environments, and documented in [Refactoring with `moved` and `removed`](../04-composition/08a-refactoring-moved-removed.md).

## Failure Modes and Recovery

### Stale State Locks and Split-Brain Writes

If a CI runner is terminated mid-apply (for example, `SIGKILL` or runner spot preemption), the `.tflock` object remains in S3 and subsequent runs fail with `Error acquiring the state lock`.

1. Verify no active `tofu apply` job is still running in CI or on any workstation.
2. Inspect the lock metadata (`ID`, `Who`, `Created`) printed in the error output.
3. Release the lock explicitly:

```bash
tofu force-unlock 8f3c1e2a-4b5d-6789-abcd-0123456789ef
```

> [!WARNING]
> Never pass `-lock=false` to bypass a lock in CI/CD. Concurrent writes with locking disabled overwrite each other's state snapshots, orphaning cloud resources and corrupting `serial` history.

### Decryption Failures on Remote State Data Sources

If an upstream workspace enables client-side encryption and a downstream workspace still reads it via `terraform_remote_state`, the downstream run fails with a decryption error unless you configure `remote_state_data_sources` inside the downstream `encryption` block with matching read access to the upstream key provider.

### Backend Configuration Drift After init

Changing `bucket`, `key`, or `region` inside `backend "s3"` does not take effect until `tofu init -migrate-state` (to copy state to the new location) or `tofu init -reconfigure` (to attach to an existing state at the new location without copying) is run. Running `plan` before re-initializing fails with `Backend initialization required`.
