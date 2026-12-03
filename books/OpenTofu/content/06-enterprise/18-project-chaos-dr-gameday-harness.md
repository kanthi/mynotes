---
title: 'Project: Chaos & Full Disaster Recovery "Game Day" Automation Harness'
---

# Project: Chaos & Full Disaster Recovery "Game Day" Automation Harness

Disaster recovery (DR) runbooks fail in production for predictable reasons: cross-region IAM permissions drift, KMS key policies omit the secondary region, DNS health checks point at stale endpoints, and state locks remain held when an engineer's laptop disconnects mid-failover. A Game Day automation harness turns DR verification into repeatable code by provisioning an isolated multi-region topology, injecting controlled faults with AWS Fault Injection Service (FIS), triggering automated failover, measuring Recovery Time Objective (RTO) and Recovery Point Objective (RPO), and tearing down the entire sandbox cleanly.

## Architecture and Repository Layout

The harness separates the **infrastructure under test** from the **fault-injection definitions** and the **orchestration runner**. Keeping FIS experiment templates in their own root module prevents an accidental `tofu destroy` of the chaos layer from tearing down the workload, while allowing the runner to target a disposable environment per Game Day execution.

```text
gameday-harness/
├── Makefile
├── scripts/
│   └── run_gameday.py
├── stacks/
│   └── workload/
│       ├── versions.tf
│       ├── providers.tf
│       ├── variables.tf
│       ├── network_data.tf
│       ├── failover.tf
│       └── checks.tf
└── chaos/
    ├── versions.tf
    ├── main.tf
    └── variables.tf
```

> [!IMPORTANT]
> Never run destructive Game Day experiments against a shared production state file. Always isolate Game Day runs using a dedicated AWS account or a distinct state key prefix (`gameday/<run-id>/terraform.tfstate`) enforced by IAM role session policies.

## Multi-Region Workload Stack with Encrypted State

OpenTofu 1.7+ introduced native client-side state encryption, and OpenTofu 1.10+ added native S3 lockfiles (`use_lockfile = true`) that remove the need for a separate DynamoDB lock table. Combining both ensures that DR state files—which often contain endpoint metadata and failover configuration—remain encrypted at rest even if bucket policies are misconfigured, and that state locking survives regional DynamoDB outages when the state bucket resides in a neutral third region (`us-central` / `eu-central-1`).

### Provider and Backend Configuration

```hcl
# stacks/workload/versions.tf
terraform {
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.90"
    }
    http = {
      source  = "hashicorp/http"
      version = "~> 3.4"
    }
  }

  backend "s3" {
    # Bucket, key, and region supplied via -backend-config at runtime
    encrypt      = true
    use_lockfile = true
  }

  encryption {
    key_provider "pbkdf2" "gameday" {
      passphrase = var.state_encryption_passphrase
    }

    method "aes_gcm" "state" {
      keys = key_provider.pbkdf2.gameday
    }

    state {
      method   = method.aes_gcm.state
      enforced = true
    }

    plan {
      method   = method.aes_gcm.state
      enforced = true
    }
  }
}
```

> [!TIP]
> In CI/CD Game Day pipelines, inject `TF_VAR_state_encryption_passphrase` from an OIDC-fetched secret or use `key_provider "aws_kms"` backed by a multi-region KMS key (`mrk-*`) so state remains decryptable if the primary KMS region is impaired.

### Dual-Region Providers and Ephemeral Secrets

Using provider aliases separates primary (`us-east-1`) and secondary (`us-west-2`) API calls cleanly. For database credentials, OpenTofu's `ephemeral` block (introduced in OpenTofu 1.10) generates a temporary master password during `apply` without persisting the plaintext secret into `terraform.tfstate`.

```hcl
# stacks/workload/providers.tf
provider "aws" {
  alias  = "primary"
  region = var.primary_region

  default_tags {
    tags = {
      Project   = "gameday-dr"
      RunID     = var.run_id
      ManagedBy = "opentofu"
    }
  }
}

provider "aws" {
  alias  = "secondary"
  region = var.secondary_region

  default_tags {
    tags = {
      Project   = "gameday-dr"
      RunID     = var.run_id
      ManagedBy = "opentofu"
    }
  }
}
```

```hcl
# stacks/workload/variables.tf
variable "run_id" {
  type        = string
  description = "Unique identifier for this Game Day execution."

  validation {
    condition     = can(regex("^[a-z0-9-]{4,24}$", var.run_id))
    error_message = "run_id must be 4-24 lowercase alphanumeric characters or hyphens."
  }
}

variable "environment" {
  type        = string
  description = "Must be 'gameday' or 'sandbox' to block accidental production runs."

  validation {
    condition     = contains(["gameday", "sandbox"], var.environment)
    error_message = "Refusing to run chaos harness outside 'gameday' or 'sandbox' environments."
  }
}

variable "primary_region" {
  type    = string
  default = "us-east-1"
}

variable "secondary_region" {
  type    = string
  default = "us-west-2"
}

variable "domain_name" {
  type        = string
  description = "Hosted zone domain used for Route 53 failover records."
}

variable "hosted_zone_id" {
  type        = string
  description = "Route 53 Hosted Zone ID."
}

variable "state_encryption_passphrase" {
  type      = string
  sensitive = true
  ephemeral = true
}
```

### Active-Passive Compute, Global Database, and DNS Failover

The workload stack provisions an Aurora Global Database spanning `us-east-1` and `us-west-2`, an Application Load Balancer (ALB) health endpoint in each region (represented here by lightweight target groups and health-checked endpoints), and Route 53 failover routing policies.

```hcl
# stacks/workload/network_data.tf
resource "aws_rds_global_cluster" "main" {
  provider                  = aws.primary
  global_cluster_identifier = "gameday-${var.run_id}-global"
  engine                    = "aurora-postgresql"
  engine_version            = "16.4"
  database_name             = "appdb"
  storage_encrypted         = true
}

resource "aws_rds_cluster" "primary" {
  provider                  = aws.primary
  cluster_identifier        = "gameday-${var.run_id}-primary"
  engine                    = aws_rds_global_cluster.main.engine
  engine_version            = aws_rds_global_cluster.main.engine_version
  global_cluster_identifier = aws_rds_global_cluster.main.id
  master_username           = "appadmin"
  manage_master_user_password = true
  skip_final_snapshot       = true
}

resource "aws_rds_cluster_instance" "primary" {
  provider           = aws.primary
  identifier         = "gameday-${var.run_id}-primary-1"
  cluster_identifier = aws_rds_cluster.primary.id
  instance_class     = "db.t4g.medium"
  engine             = aws_rds_cluster.primary.engine
  engine_version     = aws_rds_cluster.primary.engine_version
}

resource "aws_rds_cluster" "secondary" {
  provider                  = aws.secondary
  cluster_identifier        = "gameday-${var.run_id}-secondary"
  engine                    = aws_rds_global_cluster.main.engine
  engine_version            = aws_rds_global_cluster.main.engine_version
  global_cluster_identifier = aws_rds_global_cluster.main.id
  skip_final_snapshot       = true

  depends_on = [aws_rds_cluster_instance.primary]
}

resource "aws_rds_cluster_instance" "secondary" {
  provider           = aws.secondary
  identifier         = "gameday-${var.run_id}-secondary-1"
  cluster_identifier = aws_rds_cluster.secondary.id
  instance_class     = "db.t4g.medium"
  engine             = aws_rds_cluster.secondary.engine
  engine_version     = aws_rds_cluster.secondary.engine_version
}
```

Route 53 health checks evaluate the primary and secondary regional endpoints independently. When FIS blackholes traffic or degrades the primary region, Route 53 flips DNS resolution to the secondary record within the health check failure threshold (`failure_threshold * request_interval`).

```hcl
# stacks/workload/failover.tf
resource "aws_route53_health_check" "primary" {
  fqdn              = "primary-${var.run_id}.${var.domain_name}"
  port              = 443
  type              = "HTTPS"
  resource_path     = "/healthz"
  failure_threshold = 2
  request_interval  = 10

  tags = {
    Name = "gameday-${var.run_id}-primary-hc"
  }
}

resource "aws_route53_health_check" "secondary" {
  fqdn              = "secondary-${var.run_id}.${var.domain_name}"
  port              = 443
  type              = "HTTPS"
  resource_path     = "/healthz"
  failure_threshold = 2
  request_interval  = 10

  tags = {
    Name = "gameday-${var.run_id}-secondary-hc"
  }
}

resource "aws_route53_record" "api_primary" {
  zone_id        = var.hosted_zone_id
  name           = "api-${var.run_id}.${var.domain_name}"
  type           = "A"
  ttl            = 10
  set_identifier = "primary"
  records        = [var.primary_ingress_ip]
  health_check_id = aws_route53_health_check.primary.id

  failover_routing_policy {
    type = "PRIMARY"
  }
}

resource "aws_route53_record" "api_secondary" {
  zone_id        = var.hosted_zone_id
  name           = "api-${var.run_id}.${var.domain_name}"
  type           = "A"
  ttl            = 10
  set_identifier = "secondary"
  records        = [var.secondary_ingress_ip]
  health_check_id = aws_route53_health_check.secondary.id

  failover_routing_policy {
    type = "SECONDARY"
  }
}
```

### Continuous Assertions with `check` Blocks

OpenTofu `check` blocks execute during `tofu plan` and `tofu apply` without blocking state convergence, emitting structured warnings when invariants fail. During a Game Day, running `tofu plan -refresh-only` evaluates these assertions against live endpoints.

```hcl
# stacks/workload/checks.tf
check "api_endpoint_healthy" {
  data "http" "api_health" {
    url = "https://api-${var.run_id}.${var.domain_name}/healthz"

    retry {
      attempts     = 3
      min_delay_ms = 1000
    }
  }

  assert {
    condition     = data.http.api_health.status_code == 200
    error_message = "API health endpoint returned ${data.http.api_health.status_code}; failover may be incomplete."
  }
}

check "secondary_cluster_available" {
  assert {
    condition     = length(aws_rds_cluster_instance.secondary.endpoint) > 0
    error_message = "Secondary Aurora instance endpoint is missing; DR promotion cannot proceed."
  }
}
```

## Fault Injection Layer with AWS FIS

Defining chaos experiments in OpenTofu ensures fault scenarios are version-controlled, peer-reviewed, and bound to strict blast-radius stop conditions (CloudWatch alarms that abort the experiment if unrelated services degrade).

```hcl
# chaos/main.tf
resource "aws_iam_role" "fis" {
  name = "gameday-${var.run_id}-fis-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "fis.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "fis_rds" {
  name = "gameday-${var.run_id}-fis-rds"
  role = aws_iam_role.fis.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "rds:FailoverDBCluster",
        "rds:DescribeDBClusters",
        "ec2:DescribeSubnets",
        "ec2:CreateNetworkAcl",
        "ec2:ReplaceNetworkAclAssociation"
      ]
      Resource = "*"
      Condition = {
        StringEquals = {
          "aws:ResourceTag/RunID" = var.run_id
        }
      }
    }]
  })
}

resource "aws_fis_experiment_template" "region_blackhole" {
  description = "Simulate primary DB cluster failover and network degradation for RunID ${var.run_id}"
  role_arn    = aws_iam_role.fis.arn

  stop_condition {
    source = "aws:cloudwatch:alarm"
    value  = var.safety_stop_alarm_arn
  }

  action {
    name      = "failover-primary-aurora"
    action_id = "aws:rds:failover-db-cluster"

    target {
      key   = "Clusters"
      value = "primary-aurora"
    }
  }

  target {
    name           = "primary-aurora"
    resource_type  = "aws:rds:cluster"
    selection_mode = "ALL"

    resource_tag {
      key   = "RunID"
      value = var.run_id
    }
  }

  tags = {
    RunID = var.run_id
  }
}

output "experiment_template_id" {
  value = aws_fis_experiment_template.region_blackhole.id
}
```

> [!WARNING]
> Always scope FIS IAM permissions with `aws:ResourceTag/RunID` conditions. Without tag-based ABAC conditions, a misconfigured `selection_mode = "ALL"` target can affect co-located workloads in the same AWS account.

## Automated Game Day Orchestrator

The Python runner coordinates OpenTofu provisioning, fault injection, RTO measurement, and guaranteed teardown inside a `try ... finally` block so failed experiments never leave orphaned NAT Gateways or RDS clusters accruing charges.

```python
# scripts/run_gameday.py
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import boto3


def run(cmd: list[str], cwd: Path) -> str:
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Command {' '.join(cmd)} failed:\n{proc.stderr}")
    return proc.stdout


def poll_health(url: str, timeout_sec: int = 180) -> float:
    start = time.monotonic()
    while time.monotonic() - start < timeout_sec:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    return round(time.monotonic() - start, 2)
        except Exception:
            pass
        time.sleep(2)
    raise TimeoutError(f"Endpoint {url} did not recover within {timeout_sec}s")


def main() -> int:
    run_id = os.environ["GAMEDAY_RUN_ID"]
    state_bucket = os.environ["GAMEDAY_STATE_BUCKET"]
    domain = os.environ["GAMEDAY_DOMAIN"]

    workload_dir = Path("stacks/workload")
    chaos_dir = Path("chaos")
    backend_cfg = [
        f"-backend-config=bucket={state_bucket}",
        f"-backend-config=key=gameday/{run_id}/workload.tfstate",
        "-backend-config=region=us-east-2",
    ]
    chaos_backend_cfg = [
        f"-backend-config=bucket={state_bucket}",
        f"-backend-config=key=gameday/{run_id}/chaos.tfstate",
        "-backend-config=region=us-east-2",
    ]

    try:
        run(["tofu", "init", "-reconfigure", *backend_cfg], workload_dir)
        run(["tofu", "apply", "-auto-approve", f"-var=run_id={run_id}"], workload_dir)

        run(["tofu", "init", "-reconfigure", *chaos_backend_cfg], chaos_dir)
        run(["tofu", "apply", "-auto-approve", f"-var=run_id={run_id}"], chaos_dir)

        template_id = run(["tofu", "output", "-raw", "experiment_template_id"], chaos_dir).strip()

        fis = boto3.client("fis", region_name="us-east-1")
        exp = fis.start_experiment(experimentTemplateId=template_id)
        exp_id = exp["experiment"]["id"]

        rto_seconds = poll_health(f"https://api-{run_id}.{domain}/healthz", timeout_sec=180)

        # Verify OpenTofu check blocks pass post-failover
        run(["tofu", "plan", "-refresh-only", f"-var=run_id={run_id}"], workload_dir)

        scorecard = {
            "run_id": run_id,
            "experiment_id": exp_id,
            "measured_rto_seconds": rto_seconds,
            "status": "PASS" if rto_seconds <= 90 else "SLA_BREACH",
        }
        print(json.dumps(scorecard, indent=2))
        return 0 if scorecard["status"] == "PASS" else 2
    finally:
        for directory in (chaos_dir, workload_dir):
            if (directory / ".terraform").exists():
                subprocess.run(
                    ["tofu", "destroy", "-auto-approve", f"-var=run_id={run_id}"],
                    cwd=directory,
                    check=False,
                )


if __name__ == "__main__":
    sys.exit(main())
```

## Failure Modes and Operational Guardrails

| Failure Mode | Root Cause | Mitigation in Harness |
| :--- | :--- | :--- |
| Runner crash leaves state locked | CI job killed mid-`apply` while `.tflock` exists in S3 | Capture lock ID in CI logs; run `tofu force-unlock -force <ID>` only after verifying no active runner holds the lease |
| Split-brain DNS during failover | Client DNS resolvers ignore low TTL (`10s`) and cache stale primary IP | Enforce Route 53 `ttl = 10` and test with resolver-bypassing health probes plus standard recursive DNS checks |
| Orphaned chaos resources after error | `apply` fails halfway through Aurora cluster creation | Wrap `apply` and `destroy` in `try ... finally`; tag all resources with `RunID` for scheduled reaper sweeps |
| Accidental production targeting | Operator exports wrong `TF_WORKSPACE` or `run_id` | `environment` variable validation blocks any value except `gameday` or `sandbox`; state bucket isolates keys by `run_id` |

For testing the harness logic without incurring cloud costs, combine `tofu test` with `mock_provider` definitions as covered in [Mocks and Overrides in `tofu test`](../05-confidence/11b-mocks-and-overrides-in-tofu-test.md), and review [State Recovery and Orchestration](../04-composition/11-state-recovery-and-orchestration.md) for handling partial apply failures.
