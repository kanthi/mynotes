---
title: Architecture and Core Concepts
---

# Architecture and Core Concepts

OpenTofu is not a monolithic cloud SDK. It is a **graph-based state-reconciliation engine** (`tofu` core) paired with out-of-process **provider plugins** that translate declarative resource schemas into cloud, SaaS, or local API calls. Separating the orchestration engine from API-specific logic allows OpenTofu Core to evolve independently of thousands of providers.

![OpenTofu core execution architecture showing HCL configuration files loaded by tofu core, state backend and lock, gRPC provider plugins, and target APIs.](../../images/diagram-opentofu-architecture.svg)

## OpenTofu Core and Provider Plugins

When you invoke `tofu plan` or `tofu apply`, two distinct process layers collaborate over local loopback gRPC:

1. **OpenTofu Core (`tofu`)**: Parses `.tofu`/`.tf` HCL files, resolves module trees, evaluates expressions, loads and locks state from the configured backend, constructs the Directed Acyclic Graph (DAG), computes diffs, and schedules operations.
2. **Provider Plugins (`terraform-provider-*`)**: Standalone Go binaries downloaded into `.terraform/providers/` during `tofu init`. Core spawns each required provider as a subprocess and communicates using HashiCorp's `go-plugin` protocol (plugin protocol v5 or v6 over gRPC).

Providers expose four primary RPC contracts to Core:
- **Schema**: Declares resource types, data sources, ephemeral resources, attribute types, sensitivity flags, and `ForceNew` (replacement-triggering) constraints.
- **Validate**: Checks configuration blocks statically before state or network calls occur.
- **PlanResourceChange**: Takes prior state and proposed configuration, returning the planned new state and which attributes require in-place update vs replacement.
- **ApplyResourceChange**: Executes the actual `Create`, `Read`, `Update`, or `Delete` HTTP/gRPC calls against the target API and returns the authoritative resulting state.

> [!IMPORTANT]
> OpenTofu Core never makes cloud API calls for resources directly. Every AWS, Azure, GCP, Kubernetes, or DNS call is executed by a provider plugin binary, except for **state backend** operations (such as reading/writing S3 or GCS state files), which Core handles itself.

## The Dependency Graph (DAG)

OpenTofu models every configuration element as a node in a Directed Acyclic Graph:
- **Resource nodes** (`aws_vpc.main`, `aws_subnet.private`)
- **Data source nodes** (`data.aws_ami.ubuntu`)
- **Provider configuration nodes** (`provider.aws`)
- **Variable, local, and output nodes**
- **Module expansion nodes**

Core infers edges automatically whenever one block references an attribute of another (for example, `vpc_id = aws_vpc.main.id`). When `tofu apply` walks the graph, independent branches execute concurrently—controlled by `-parallelism=N` (default `10`)—while dependent nodes wait for their upstream predecessors to finish.

You can inspect the exact graph OpenTofu constructs without touching any infrastructure:

```bash
tofu graph -type=plan | dot -Tsvg > plan-graph.svg
```

If two resources have a hidden runtime dependency that is not expressed through an attribute reference (such as an IAM policy attachment required before a Lambda function can invoke a KMS key), you declare an explicit edge using `depends_on`.

## State and Distributed Locking

Cloud APIs are eventually consistent and rarely store metadata about which IaC workspace owns a resource or why it was configured a certain way. **State** (`terraform.tfstate`) bridges that gap by recording:
- The mapping between HCL resource addresses (`aws_s3_bucket.logs`) and real-world IDs (`acme-prod-logs-01`).
- The last known attributes of each managed resource.
- Metadata such as dependencies, schema versions, and `sensitive` / `moved` / `removed` tracking.

In team and CI/CD environments, state must live in a remote **backend** (such as S3, GCS, AzureRM, or PostgreSQL) that supports **atomic locking**. Before `tofu plan` or `tofu apply` mutates anything, Core acquires a lock. If another engineer or pipeline holds the lock, OpenTofu aborts immediately rather than allowing two concurrent writes to corrupt the state file.

> [!CAUTION]
> Never use `tofu apply -lock=false` in shared environments unless you have verified that no other process is running and you are actively recovering from a wedged lock. Disabling locking allows concurrent applies to overwrite each other's state, leaving orphaned cloud resources that OpenTofu can no longer track.

## The Four-Phase Execution Lifecycle

Every infrastructure change follows four discrete phases:

```text
  tofu init  ──▶  tofu plan -out=tfplan  ──▶  tofu apply tfplan  ──▶  tofu destroy
      │                    │                          │                    │
  Downloads            Reads state,               Walks DAG in         Reverses DAG
  providers &          refreshes live APIs,       topological order,   order to tear
  modules;             computes diff,             mutates APIs,        down managed
  initializes          writes binary plan         updates state        resources
  backend
```

1. **`tofu init`**: Initializes the backend, downloads module sources into `.terraform/modules/`, and installs provider plugins matching `.terraform.lock.hcl`.
2. **`tofu plan`**: Acquires a state lock, queries providers to refresh current live attributes (`Read`), compares desired HCL against refreshed state, and prints a human-readable diff (`+` create, `~` update in-place, `-` destroy, `-/+` destroy and recreate, `+/-` create before destroy). Saving the plan with `-out=tfplan` guarantees that `apply` executes the exact diff reviewed during `plan`.
3. **`tofu apply`**: Executes the saved plan (or computes and confirms a fresh one interactively). After each resource operation completes, Core updates the in-memory state and persists it to the backend.
4. **`tofu destroy`**: Computes a plan where every managed resource in state is marked for deletion and walks the DAG in reverse dependency order.

### Refresh-Only and Targeted Runs

When resources are modified outside OpenTofu (console hotfixes, emergency CLI changes), use a refresh-only plan to reconcile state without changing infrastructure:

```bash
# Inspect drift between state and live APIs without proposing resource edits
tofu plan -refresh-only

# Sync state to match live APIs after reviewing the diff
tofu apply -refresh-only
```

Avoid `-target=aws_instance.web` in routine workflows. Targeted applies create partial state convergence where upstream or downstream resources remain out of sync, often causing confusing diffs on the next full `tofu plan`.

## Common Architectural Failure Modes

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| **State Lock Contention** | A previous CI job crashed (`SIGKILL`) before releasing its backend lock. | Confirm no job is active, then run `tofu force-unlock <LOCK_ID>`. |
| **Partial Apply** | Resource 4 of 10 fails (e.g., quota exceeded or invalid IAM policy); resources 1–3 are already created. | OpenTofu persists resources 1–3 to state so the next `tofu apply` resumes rather than duplicating them. |
| **Out-of-Band Drift** | Manual console edits diverge from HCL and state. | Run `tofu plan -refresh-only` to inspect drift, then either import/adopt changes in HCL or re-apply. |
| **Provider Schema Mismatch** | Upgraded provider binary alters attribute types or removes deprecated fields. | Pin provider versions in `required_providers` and `.terraform.lock.hcl`; test upgrades in staging first. |

For deeper coverage of the language and state subsystems, see [HCL Syntax and Language Fundamentals](../02-language/04-hcl-syntax.md), [Providers, Resources, and Data Sources](../03-providers-and-state/06-providers-resources-data-sources.md), and [State and Backends](../03-providers-and-state/07-state-and-backends.md).
