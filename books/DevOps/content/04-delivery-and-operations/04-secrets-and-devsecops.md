# Secrets and DevSecOps

## Turn compliance findings into reviewed changes

Configuration scanning can compare a host with a selected security baseline and produce a report of gaps. Treat that report as evidence for review, not as a command to apply every suggested change blindly: controls can conflict with an application's needs or lock an operator out. Take a recoverable snapshot, choose the intended profile, inspect each remediation, apply changes through version-controlled automation, and scan again to measure what changed.

Where a scanner can export remediation as Ansible, review the generated tasks as code. Test them on a disposable host and verify SSH, firewall, audit, mount, and service behavior before applying them to production. Keep the report and exception rationale with the change record, while removing secrets and unnecessary host details from shared artifacts. The [OpenSCAP and Ansible lab](https://medium.com/@nyb.an/openscap-a-hands-on-guide-to-auditing-and-automated-remediation-with-ansible-35c9803601d3) is the source case study for this audit-and-remediate workflow.

Security belongs throughout software delivery: source, dependencies, build agents, artifacts, deployment identities, and runtime configuration. A scanner helps find known issues, but it cannot decide whether a permission is appropriate or a secret is exposed.

## Store secrets outside source

HashiCorp Vault can provide centralized secret storage, policy, audit, and dynamic credentials. Its security depends on authentication, token lifetime, seal and recovery procedures, network access, and backup. Use policies scoped to the service and path; avoid one deployment token with broad read access.

Ansible Vault encrypts values at rest in a repository and is useful for small, reviewed inventories. It does not protect decrypted values in process memory or logs. Choose the secret mechanism based on rotation, audit, and runtime integration needs.

## Add checks at the right boundaries

Scan dependencies and images, verify signatures or provenance where available, and enforce policy before production promotion. Keep security tools pinned and review exceptions with an expiry date. Do not allow a pipeline to silently turn a failed check into success.

Use dedicated identities for build, deploy, and runtime. Avoid privileged runners and long-lived cloud credentials. For penetration testing, define authorization, target scope, and rate limits in advance; a production security exercise needs coordination and a rollback plan.

The goal is a delivery system that can show what was built, who approved it, and what identity deployed it.
