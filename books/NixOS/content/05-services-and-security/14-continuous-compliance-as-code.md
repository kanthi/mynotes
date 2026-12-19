---
title: Continuous Compliance as Code (SOC 2, HIPAA, GDPR)
---

# Continuous Compliance as Code (SOC 2, HIPAA, GDPR)

In regulated environments—such as healthcare platforms running isolated single-tenant cloud stacks and on-premises hospital servers—compliance cannot rely on annual spreadsheets or post-incident host audits. NixOS turns technical controls for **SOC 2 Type 2**, **HIPAA**, and **GDPR** into declarative invariants verified at three stages: **evaluation time** (NixOS module `assertions`), **build and CI time** (`pkgs.testers.runNixOSTest` and SBOM/VEX checks), and **runtime** (continuous audit logging, posture metrics, and automated restore drills).

![Three-layer continuous compliance as code on NixOS: evaluation-time assertions, CI runNixOSTest and SBOM/VEX checks, and runtime posture metrics, immutable logs, and restore drills](../../images/diagram-nixos-continuous-compliance.svg)

> [!IMPORTANT]
> Compliance as code proves *technical control state and drift resistance*—it does not replace organizational requirements such as Business Associate Agreements (BAAs), vendor risk reviews, employee security training, or formal incident-response tabletop exercises.

## Why single-tenant NixOS fits regulated workloads

When every customer or hospital receives an isolated single-tenant environment—one VPC/project, one WireGuard mesh, one authoritative DNS zone, and on-site appliances—the platform avoids multi-tenant blast radius by construction. Combined with NixOS:

- **Single source of truth for audits:** Auditors can inspect one pinned `flake.lock` commit and the shared NixOS module tree instead of sampling dozens of drifted VMs.
- **No orchestration tax for small per-tenant stacks:** When a tenant runs a handful of declarative `systemd` units across cloud VMs and on-prem GPU servers (rather than hundreds of ephemeral microservices), NixOS + WireGuard + `nftables` delivers tighter isolation and smaller audit surface than a full Kubernetes control plane per tenant.
- **Immutable evidence:** Every deployed host maps directly to a reproducible `system.build.toplevel` closure and an exact runtime CycloneDX SBOM (see [Vulnerability Inventory across Profiles and Images](13-vuln-inventory-across-profiles.md)).

## Mapping regulatory controls to NixOS

The table below maps common technical controls across SOC 2 Type 2, HIPAA, and GDPR to concrete NixOS mechanisms and automated checks.

| Control area | Frameworks | NixOS / platform mechanism | Continuous check |
| :--- | :--- | :--- | :--- |
| Access control & MFA | SOC 2 CC6.1, HIPAA §164.312(a)(1) | Key-only SSH, `PermitRootLogin = "no"`, named operator keys, no shared passwords | Eval assertion on `services.openssh.settings` + `runNixOSTest` SSH auth check |
| Encryption in transit | SOC 2 CC6.7, HIPAA §164.312(e)(1), GDPR Art. 32 | WireGuard mesh (`wg0`), internal TLS/mTLS, DNSSEC validation | Eval assertion on interface-scoped firewall + CI VM TLS handshake test |
| Encryption at rest | SOC 2 CC6.7, HIPAA §164.312(a)(2)(iv), GDPR Art. 32 | LUKS2 / `disko` encrypted volumes on on-prem appliances, CMEK on cloud disks | Eval assertion on storage config + `lsblk`/cloud policy check |
| Data residency | GDPR Art. 44–49 | Single-tenant `site.region` pinned in Terranix/OpenTofu; no cross-region replication | Eval assertion verifying allowed regions list before `tofu plan` |
| Audit logging & retention | SOC 2 CC7.2, HIPAA §164.312(b) | `security.auditd.enable = true`, `journald` forwarding to VictoriaLogs/Loki over `wg0` | Eval assertion on log sink + runtime ingestion alert |
| Network segmentation | SOC 2 CC6.6, HIPAA §164.312(e)(1) | Default-deny `networking.nftables.enable = true`, admin ports bound to `wg0` only | CI `runNixOSTest` verifying external port probes are dropped |
| Vulnerability management | SOC 2 CC7.1, HIPAA §164.308(a)(5)(ii)(B) | Runtime CycloneDX SBOM via `sbomnix` + OpenVEX triage per host closure | CI policy gate failing unmitigated `CRITICAL` CVEs |
| Backup & recovery | SOC 2 A1.2, HIPAA §164.308(a)(7)(ii)(A) | Scheduled encrypted backups (`restic` / `pgBackRest`) with append-only target | Automated periodic restore drill exporting last-success timestamp metric |

## Layer 1: Evaluation-time compliance profile module

Encode non-negotiable baseline controls in a shared NixOS module imported by every production and tenant host. Using `assertions` stops `nix build`, `nixos-rebuild`, and CI evaluation *before* a misconfigured host can ever produce a closure.

```nix
# modules/compliance-baseline.nix
{ config, lib, pkgs, ... }:

let
  cfg = config.platform.compliance;
in
{
  options.platform.compliance = {
    enable = lib.mkEnableOption "regulated baseline controls (SOC 2 / HIPAA / GDPR)";

    region = lib.mkOption {
      type = lib.types.str;
      description = "Deployment region identifier used for data-residency assertions.";
    };

    allowedRegions = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ "europe-west1" "europe-west3" "europe-west4" ];
      description = "Permitted regions when strict GDPR residency is enabled.";
    };

    requireGdprResidency = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Fail evaluation if site region falls outside allowedRegions.";
    };

    auditLogSinkUrl = lib.mkOption {
      type = lib.types.str;
      description = "Private mesh endpoint receiving shipped journald and auditd records.";
    };
  };

  config = lib.mkIf cfg.enable {
    # Hardened defaults enforced declaratively
    networking.nftables.enable = lib.mkDefault true;
    networking.firewall.enable = lib.mkDefault true;

    services.openssh = {
      enable = lib.mkDefault true;
      settings = {
        PasswordAuthentication = lib.mkDefault false;
        KbdInteractiveAuthentication = lib.mkDefault false;
        PermitRootLogin = lib.mkDefault "no";
        AllowAgentForwarding = lib.mkDefault false;
        X11Forwarding = lib.mkDefault false;
      };
    };

    # Kernel audit trail for privileged actions and auth events
    security.auditd.enable = true;
    security.audit.enable = true;
    security.audit.rules = [
      "-w /etc/ssh/sshd_config -p wa -k sshd_config"
      "-w /etc/passwd -p wa -k identity"
      "-w /etc/shadow -p wa -k identity"
      "-a always,exit -F arch=b64 -S execve -F euid=0 -k root_exec"
    ];

    # Guarantee systemd-journald persists locally even during temporary WAN loss
    services.journald.extraConfig = ''
      Storage=persistent
      SystemMaxUse=4G
      MaxRetentionSec=30day
    '';

    # Evaluation-time guardrails that fail the build on control drift
    assertions = [
      {
        assertion = config.networking.firewall.enable && config.networking.nftables.enable;
        message = "Compliance violation: default-deny nftables firewall must be enabled.";
      }
      {
        assertion = !config.services.openssh.settings.PasswordAuthentication;
        message = "Compliance violation: SSH password authentication must remain disabled.";
      }
      {
        assertion = config.services.openssh.settings.PermitRootLogin == "no";
        message = "Compliance violation: SSH root login must be disabled.";
      }
      {
        assertion = config.security.auditd.enable && config.security.audit.enable;
        message = "Compliance violation: auditd kernel auditing must be enabled.";
      }
      {
        assertion = (!cfg.requireGdprResidency) || (lib.elem cfg.region cfg.allowedRegions);
        message = "GDPR residency violation: region '${cfg.region}' is not in allowedRegions.";
      }
      {
        assertion = !(lib.hasPrefix "http://" cfg.auditLogSinkUrl);
        message = "Compliance violation: auditLogSinkUrl must use HTTPS or a private encrypted transport.";
      }
    ];
  };
}
```

> [!WARNING]
> Avoid wrapping compliance `assertions` in `lib.mkForce` overrides inside individual tenant files. If a tenant genuinely needs an exception (for example, temporary break-glass access), record it as a typed module option with an explicit expiry date and reviewer comment so it appears in every PR diff.

## Layer 2: CI verification with `runNixOSTest`

Evaluation assertions prove what you *declared*; `pkgs.testers.runNixOSTest` proves what the *booted kernel and systemd units actually enforce*. Wire a lightweight compliance check into `flake.checks` alongside your application integration tests:

```nix
# checks/compliance-vm-test.nix
{ pkgs, complianceModule }:

pkgs.testers.runNixOSTest {
  name = "compliance-baseline-check";

  nodes.target = { ... }: {
    imports = [ complianceModule ];

    platform.compliance = {
      enable = true;
      region = "europe-west3";
      requireGdprResidency = true;
      auditLogSinkUrl = "https://logs.mesh.internal:9428";
    };

    # Expose a dummy admin port only on loopback to confirm firewall drops external probes
    networking.firewall.allowedTCPPorts = [ ];
  };

  nodes.scanner = { ... }: {
    environment.systemPackages = [ pkgs.netcat pkgs.openssh ];
  };

  testScript = ''
    start_all()
    target.wait_for_unit("sshd.service")
    target.wait_for_unit("auditd.service")
    target.wait_for_unit("nftables.service")

    # Confirm audit rules actually loaded into the kernel
    rules = target.succeed("auditctl -l")
    assert "root_exec" in rules, f"Missing root_exec audit rule: {rules}"
    assert "identity" in rules, f"Missing identity audit rule: {rules}"

    # Confirm sshd effective config rejects password and root login
    sshd_cfg = target.succeed("sshd -T")
    assert "passwordauthentication no" in sshd_cfg.lower()
    assert "permitrootlogin no" in sshd_cfg.lower()

    # Confirm unauthorized external TCP access fails (default-deny firewall)
    scanner.fail("nc -z -w 2 target 9428")
  '';
}
```

Run it as part of every pull request check:

```bash
# Evaluate assertions and execute the compliance VM test
nix build .#checks.x86_64-linux.compliance-baseline-check --print-build-logs
```

Because Nix caches passing derivations, unchanged compliance modules cost zero seconds on subsequent CI runs while any change to SSH, firewall, or audit modules immediately re-runs the test.

## Layer 3: Continuous runtime evidence

Auditors for **SOC 2 Type 2** and **HIPAA** care about *operating effectiveness over time*—not just that a commit passed CI six months ago. Add three recurring signals to your observability hub (such as VictoriaMetrics/Prometheus + VictoriaLogs/Grafana):

1. **Host posture heartbeat:** Run a daily `systemd` timer that writes textfile collector metrics (or pushes to your metrics endpoint) for LUKS unlock state, `auditd` active status, time-sync offset (`timedatectl`), active `/run/current-system` store hash, and disk free space.
2. **Backup and restore drill evidence:** Alert if a backup job fails, and run a periodic automated restore drill into an ephemeral VM or scratch database, emitting `backup_restore_drill_last_success_timestamp_seconds`. An untested backup does not satisfy recovery controls.
3. **Immutable audit trail export:** Ship `journald` and `auditd` streams to an append-only store separated from the workloads that generated them, with retention matching your regulatory window (often 1–6 years for HIPAA logs).

```nix
# Example: alert if a compliance posture check or backup drill goes stale
services.prometheus.rules = [
  ''
    groups:
      - name: compliance_evidence
        rules:
          - alert: AuditdInactive
            expr: node_systemd_unit_state{name="auditd.service",state="active"} != 1
            for: 5m
            labels:
              severity: critical
              control: "SOC2-CC7.2,HIPAA-164.312b"
            annotations:
              summary: "Kernel auditd stopped on {{ $labels.instance }}"

          - alert: RestoreDrillOverdue
            expr: (time() - backup_restore_drill_last_success_timestamp_seconds) > 86400 * 35
            labels:
              severity: warning
              control: "SOC2-A1.2,HIPAA-164.308a7"
            annotations:
              summary: "Automated restore drill overdue on {{ $labels.instance }}"
  ''
];
```

> [!TIP]
> Tag every compliance alert with a `control` label (for example `SOC2-CC7.2,HIPAA-164.312b`). When auditors ask for evidence of continuous monitoring during an observation window, you can export the firing/resolved alert history directly from Grafana or Alertmanager filtered by control ID.

## Audit-time evidence bundle

When an observation window closes, you can assemble a reproducible evidence package straight from Git, CI, and your observability store:

- **Change management:** Protected `main` branch PR history showing required peer review, passing `flake.checks`, and revertible commits.
- **System state:** The pinned `flake.lock` and deployed `system.build.toplevel` store paths mapped per tenant site.
- **Vulnerability posture:** Archived CycloneDX SBOMs and OpenVEX triage files for each production profile.
- **Access reviews:** Git history of SSH key / operator group definitions (`users.users.*.openssh.authorizedKeys.keys`).
- **Operational proof:** Retention verification logs, restore-drill timestamps, and incident tickets linked to control alerts.

## Related chapters

- [Service hardening](04-hardening.md) covers `systemd` unit confinement (`DynamicUser`, `ProtectSystem`, seccomp filters).
- [Firewall discipline](05-firewall-discipline.md) details interface-scoped `nftables` rules and egress restrictions.
- [Observability patterns](10-observability.md) explains `journald` shipping, metrics scraping, and alerting pipelines.
- [nixos-vex: configuration-aware VEX](12-nixos-vex.md) and [Vulnerability Inventory across Profiles and Images](13-vuln-inventory-across-profiles.md) cover closure-accurate SBOM and CVE triage.
- [Single-File Multi-Tenant NixOS with Terranix and OpenTofu](../12-iac-and-cloud/08-multi-tenant-terranix-opentofu-deployer.md) shows how per-tenant sites, GCP infrastructure, WireGuard, BIND DNSSEC, and VictoriaMetrics/VictoriaLogs fit together.
