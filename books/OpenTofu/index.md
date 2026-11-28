---
unnumbered: true
---

# OpenTofu

Infrastructure as code for modern cloud and on-premises environments. This book starts from what a configuration means and ends at a production change pipeline.

The command is `tofu`. Examples target **OpenTofu 1.13.2** (the 1.13 series, supported until 1 August 2027). The block that declares versions is still named `terraform`, so existing modules keep loading. Worked commands assume Linux. Chapter 3 also gives the macOS, Windows, and container installs.

> [!NOTE]
> OpenTofu is a community fork of Terraform, published under the Mozilla Public License 2.0 and hosted by the Linux Foundation. It is not a HashiCorp product. Where the two tools have diverged, this book says so.


## What you will be able to do

- Explain why OpenTofu exists, and when a Terraform 1.6+ feature will not load
- Write HCL that plans the same way twice: variables, locals, outputs, structural types, `dynamic` blocks, and continuous `check` assertions
- Configure providers, OCI module registries, air-gapped mirrors, remote state, locking, and client-side state encryption
- Import an existing resource, split and recover state safely, orchestrate multi-root DAGs, and test a module with `tofu test`
- Keep credentials out of state reviews, write a custom Go provider, run plan/apply from a pipeline with a human gate, and execute enterprise capstone drills

## How the parts are organized

| Part | Coverage | You leave able to |
|------|----------|-------------------|
| **01 First principles** | Architecture & setup | Install 1.13.2 and explain plan, apply, state, and providers |
| **02 Language** | HCL, types, `convert`, `check` | Read and write strict HCL, `for_each`, `dynamic` blocks, and assertions |
| **03 Providers and state** | Providers, backends, OCI & mirrors | Pin providers, store encrypted remote state, and run offline mirrors |
| **04 Composition** | Modules, import, state surgery, DAGs | Build modules, refactor/split state safely, and coordinate multi-root pipelines |
| **05 Confidence** | Testing, OPA, secrets, ephemeral values | Format, test with mocks, scan, and keep secrets out of state and git |
| **06 Enterprise** | CI/CD, custom Go providers, capstones & close | Run GitOps pipelines, build custom providers, and deliver production DR/BYOC/policy projects |

## The running example

Chapters that need a real apply use the `hashicorp/random` provider and a `random_pet` resource. That needs no cloud account. AWS, Azure, and GCP snippets are configuration sketches: they show the arguments, and they are not a substitute for a credentials setup you have tested.

## What this book leaves out

- A certification workbook
- Click-paths in a vendor console
- HashiCorp's commercial Terraform Cloud / HCP Terraform product surface. Sentinel, in particular, does not run on OpenTofu. Chapter 11 uses Open Policy Agent instead
