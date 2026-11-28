# Chapter 34 — Building an Automation Practice

## Why Technology Is Only 30% of the Problem

Most stalled network automation initiatives do not fail because Ansible or NetBox lacked a feature. They fail because one enthusiastic engineer built a brilliant repository in isolation, nobody else on the team trusted or understood it, and everyone reverted to manual SSH during the first high-pressure incident.

Sustaining automation in production is an **organizational and workflow engineering** problem: shared ownership, low friction for daily tasks, clear rollback paths, and measurable operational reliability.

## Phased Team Adoption Roadmap

Do not pitch "zero-touch autonomous self-healing CI/CD" on day one. Sequence adoption so every phase delivers immediate relief without scaring cautious operators:

| Phase | Scope | Primary Playbooks | Trust Builder |
|---|---|---|---|
| **Phase 0: Read-Only Visibility** | Inventory, backups, fact gathering, NTP/ACL drift audits | `backup.yml`, `audit_facts.yml`, `compliance.yml` | Zero write risk; proves Ansible matches CLI truth and eliminates manual spreadsheet audits |
| **Phase 1: Low-Risk Hygiene** | Base management standards (NTP, syslog, SNMPv3, banners, DNS) | `base_mgmt` role with `--check --diff` | Small, reversible deltas; engineers learn PR reviews and Jinja2 on simple configs |
| **Phase 2: Repeatable Provisioning** | Campus VLAN/port profiles, BGP peer templates, pre-change CI validation | `campus_access.yml`, `deploy_bgp.yml` | Turns 2-hour maintenance windows into 5-minute peer-reviewed pushes |
| **Phase 3: Closed-Loop CI/CD** | Containerlab / Batfish gates, AWX surveys, post-change validation & remediation | `netops-ci.yml`, `validate.yml` | Automated pre/post assertions catch mistakes before humans ever log in |

## Winning Team Adoption

1. **Solve real pain first, not shiny tech:** Automate the tedious tasks every engineer hates—nightly backups, VLAN provisioning across 20 switches, pre-upgrade flash checks, and P1 triage bundles—before pitching full zero-touch CI/CD.
2. **Make the automated path easier than manual SSH:** If running a playbook takes 20 minutes of fighting Python virtualenvs while SSH takes 2 minutes, engineers will SSH. Wrap common tasks in a `Makefile`, a pinned Execution Environment (EE), or an AWX web survey.
3. **Pair-program and review together:** Treat pull request reviews as collaborative design sessions, not gatekeeping exams. Every engineer who reviews a Jinja2 template learns how the system works.
4. **Document runbooks inside the repo:** Keep a crisp `README.md` with exact copy-pasteable commands for onboarding, dry runs, rollbacks, and emergency break-glass procedures.

### Pull Request Review Checklist for Network Engineers

Keep PR reviews focused on operational safety rather than formatting nitpicks (let `yamllint` and `ansible-lint` handle formatting):

- **Blast radius:** Does `--limit` or the inventory group target only the intended site/role?
- **Dry-run diff attached:** Did CI (or the author) attach `--check --diff` output showing the exact intended CLI/XML lines?
- **Idempotency & ordering:** Will a second run report `changed=0`? Are disruptive operations (like `overridden` or interface `shutdown`) guarded?
- **Validation & rollback:** Are post-change BGP/OSPF/interface assertions included, and is a rollback path (`configure replace`, `commit confirmed`, or Git revert) ready?

## Handling Break-Glass Manual Changes Without Drift

Outages happen at 03:00. When an on-call engineer must apply an emergency manual CLI hotfix, **never punish them for bypassing Git**—instead, define a clean reconciliation loop:

```bash
# 1. Capture the live post-incident config immediately after stabilizing the network
ansible-playbook playbooks/backup.yml --limit rtr-edge-01

# 2. Diff intended config vs. live backup to see what the emergency hotfix changed
diff -u intended/configs/rtr-edge-01.cfg backups/rtr-edge-01.cfg

# 3. Backport the legitimate fix into group_vars/host_vars or templates via PR,
#    or revert a temporary workaround cleanly by re-running the playbook in --check --diff first
ansible-playbook playbooks/site.yml --limit rtr-edge-01 --check --diff
```

> [!IMPORTANT]
> **Reconciliation SLA:** Require emergency manual overrides to be reconciled back into Git/Source of Truth within **24–48 hours** (while the incident context is still fresh), before the next scheduled compliance run flags or overwrites them.

## Measuring What Actually Matters

Track four concrete operational metrics to demonstrate value to leadership and guide where to invest next:

| Metric | How to Measure | Target Trend |
| :--- | :--- | :--- |
| **Change failure rate** | % of network changes causing rollbacks or P1/P2 incidents | Downward toward <2% |
| **Configuration drift score** | % of fleet passing nightly golden-config compliance checks | Upward toward >98% |
| **Mean Time to Deploy (MTTD)** | Time from approved ticket to verified production completion | Hours/days → minutes |
| **Automation coverage** | % of recurring operational changes executed via Git/AWX instead of manual CLI | Steady quarterly growth |

## Sustaining the Practice Over Years

- **Budget 15–20% maintenance time:** Pin and upgrade `ansible-core`, vendor collections (`collections/requirements.yml`), and Execution Environments on a predictable quarterly cadence—test upgrades against your Containerlab/Molecule suite before merging.
- **Retire manual habits deliberately:** Once an automated workflow is proven reliable for a domain (e.g., NTP, DNS, campus VLANs), revoke routine manual write habits and route all updates through Git so drift never creeps back in.
- **Invest in shared skills:** Rotate ownership of roles, Jinja2 templates, and CI pipelines across the team so no single engineer becomes a bottleneck or single point of failure.

## Related Reading

- [Chapter 31 — CI/CD for Network Configuration](31-cicd-for-network-configuration.md)
- [Chapter 33 — Secrets, Security and Governance](33-secrets-security-and-governance.md)
- [Afterword — What This Was Really About](35-afterword-what-this-was-really-about.md)
