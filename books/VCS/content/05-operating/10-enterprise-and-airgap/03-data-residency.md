---
title: Data Residency
---

# Data Residency

Data residency requirements dictate where source code, commit metadata, build logs, and developer identities are physically stored and processed. Under frameworks such as GDPR, DORA, ITAR/EAR, and sovereign-cloud procurement rules, choosing the primary database region is only the beginning: a repository stored in Frankfurt can still violate residency mandates if its CI runners execute in Virginia, its error traces ship to a US SaaS APM, or its backups replicate to an unapproved bucket.

## What Counts as Regulated Data in a VCS

Auditors evaluate the entire data footprint of a version control platform, not just Git blobs:

- **Git objects and LFS**: Proprietary algorithms, export-controlled hardware designs (ITAR), or embedded test fixtures containing customer PII.
- **Commit metadata**: Author and committer names, corporate email addresses, and GPG/SSH key fingerprints—all classified as personal data under GDPR.
- **Control-plane and audit logs**: IP addresses, SSO assertions, pull-request comments, and [compliance audit trails](../09-observability/05-compliance-frameworks.md).
- **CI/CD ephemera and AI telemetry**: Build logs, core dumps, test artifacts, and code-completion prompts sent to external LLM endpoints.

> [!IMPORTANT]
> Git commit history is append-only. Once a developer's personal email or regulated dataset is committed to a repository and replicated, erasing it for a GDPR "right to erasure" request requires rewriting history across every mirror and developer clone—which is why preventing unapproved data at commit and push time is essential.

## Architectural Controls for Regional Isolation

### Regional Storage Sharding

Enterprise VCS platforms support pinning organizations or projects to region-specific storage shards:
- **Git storage**: Route Gitaly/Git storage nodes for `eu-*` namespaces to NVMe volumes in `eu-central-1` while `us-*` namespaces land in `us-east-1`.
- **Object storage**: Pin LFS, job artifacts, and container registry layers to regional buckets with cross-region replication explicitly disabled.
- **Database partitioning**: When a single global control-plane database is unavoidable (such as GitHub Enterprise Cloud Data Residency or regional GitLab Dedicated instances), isolate regulated tenants into dedicated single-region instances rather than mixing rows in one multi-region cluster.

### Envelope Encryption with BYOK and HYOK

Bring Your Own Key (BYOK) and Hold Your Own Key (HYOK) give the data owner cryptographic control over regional boundaries:

- **BYOK**: Customer-managed KMS keys (AWS KMS, GCP Cloud KMS, Azure Key Vault) reside in the approved region and encrypt EBS volumes, RDS snapshots, and S3 buckets. Revoking key access renders all regional replicas unreadable.
- **HYOK**: The root key never leaves an on-premises HSM or sovereign key vault (such as HashiCorp Vault Enterprise or Thales CipherTrust), and the cloud forge requests decrypt operations over an authenticated private link.

```hcl
# Terraform snippet: S3 bucket for Git LFS locked to eu-central-1 with regional KMS
resource "aws_s3_bucket" "vcs_lfs_eu" {
  bucket = "acme-vcs-lfs-eu-central-1"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "vcs_lfs_eu" {
  bucket = aws_s3_bucket.vcs_lfs_eu.id
  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.eu_residency_key.arn
      sse_algorithm     = "aws:kms"
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_policy" "deny_non_eu_kms" {
  bucket = aws_s3_bucket.vcs_lfs_eu.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyUnencryptedOrWrongKey"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:PutObject"
      Resource  = "${aws_s3_bucket.vcs_lfs_eu.arn}/*"
      Condition = {
        StringNotEquals = {
          "s3:x-amz-server-side-encryption-aws-kms-key-id" = aws_kms_key.eu_residency_key.arn
        }
      }
    }]
  })
}
```

## Preventing Telemetry and Runner Leakage

Even when repositories and buckets live in the right region, secondary pipelines routinely leak data across borders:

1. **Runner scheduling**: A CI job triggered by an EU repository that picks up an idle runner in `us-west-2` transfers the entire source tree and secrets out of the EU. Pin runner pools using explicit tags (`region:eu-central`) and enforce admission checks.
2. **Webhooks and ChatOps**: Sending full commit diffs or PR titles to a global Slack/Teams workspace or an external SaaS ticketing tool exports regulated metadata. Strip payloads to opaque URLs and IDs (`repo_id`, `pr_number`) for cross-border notifications.
3. **Observability sinks**: Route OpenTelemetry traces, Sentry error reports, and SIEM logs to regional ingestion endpoints.

### Policy-as-Code Runner Gate (OPA Rego)

Use an Open Policy Agent (OPA) check in your CI admission controller or deployment pipeline to reject any runner pod or job targeting a regulated repository outside approved regions:

```rego
package vcs.residency

default allow = false

approved_regions := {
  "eu-regulated": {"eu-central-1", "eu-west-1"},
  "us-itar":      {"us-gov-west-1", "us-gov-east-1"},
}

allow {
  classification := input.repo.classification
  runner_region := input.runner.region
  approved_regions[classification][runner_region]
}

deny[msg] {
  not allow
  msg := sprintf(
    "Residency violation: repo class %q cannot execute on runner in region %q",
    [input.repo.classification, input.runner.region],
  )
}
```

## Failure Modes in Data Residency

- **Out-of-region backups and support bundles**: Automated disaster-recovery snapshots or vendor support diagnostics uploaded to a US support portal often contain unredacted database dumps, author emails, and CI logs. Encrypt backups with regional KMS keys and scrub support bundles before export.
- **Developer endpoint bypass**: Locking server storage to Frankfurt does not prevent a contractor on an unapproved laptop from running `git clone` into a non-compliant jurisdiction. Combine server-side residency with conditional access (device posture + VPN/Zero Trust checks) on [multi-cloud and hybrid](02-multi-cloud-hybrid.md) endpoints.
- **Cross-region search indexes**: Global Elasticsearch/Zoekt code-search clusters replicate repository tokens and file contents across availability zones or regions for low-latency search. Deploy separate code-search indexes per residency zone.
