---
title: Unattended upgrades (system.autoUpgrade)
---

# Unattended upgrades (system.autoUpgrade)

Pull-based unattended upgrades let NixOS hosts converge to new configurations on a timer without an external SSH orchestrator. Enabling `system.autoUpgrade` generates a `nixos-upgrade.service` unit and a `nixos-upgrade.timer` unit that run `nixos-rebuild` on a schedule and, optionally, reboot the host when the kernel or initrd changes.

## Flake-Based `system.autoUpgrade`

There are two fundamentally different ways to configure `system.autoUpgrade` with flakes: **CI-gated convergence** (recommended for production) and **direct upstream tracking** (acceptable only for single-user labs).

### CI-Gated Convergence (Recommended)

Point every host at your Git repository's `main` (or `prod`) branch without `--update-input`. Because your CI pipeline already tests `flake.lock` updates and populates your binary cache (see [CI pipelines for flakes](10-ci-pipeline.md)), hosts only download prebuilt, verified closures:

```nix
{
  system.autoUpgrade = {
    enable = true;
    flake = "github:my-org/nixos-fleet";
    operation = "switch"; # Use "boot" if you want updates staged for the next reboot
    dates = "04:00";
    randomizedDelaySec = "45min";

    allowReboot = true;
    rebootWindow = {
      lower = "02:00";
      upper = "05:30";
    };
  };
}
```

`randomizedDelaySec = "45min"` prevents an entire fleet from hitting GitHub and your binary cache at the exact same second.

### Direct Upstream Tracking (Lab Only)

If a standalone machine tracks `nixpkgs` directly without a CI pipeline, pass `--update-input nixpkgs` and `--no-write-lock-file` (or `--commit-lock-file` for local flakes):

```nix
{
  system.autoUpgrade = {
    enable = true;
    flake = "/etc/nixos#lab-node";
    flags = [
      "--update-input"
      "nixpkgs"
      "--no-write-lock-file"
    ];
    dates = "weekly";
  };
}
```

> [!WARNING]
> Running `--update-input nixpkgs` unattended in production bypasses CI testing and `nix store diff-closures` review. A breaking module option rename or service regression in `nixos-unstable` will apply directly to your live hosts.

## How `allowReboot` Decides to Reboot

When `allowReboot = true`, `nixos-upgrade.service` does **not** reboot after every rebuild. After `nixos-rebuild boot` or `switch` completes, the service compares the booted system's kernel, initrd, and kernel modules against the newly built system:

- `/run/booted-system/initrd` vs `/run/current-system/initrd`
- `/run/booted-system/kernel` vs `/run/current-system/kernel`
- `/run/booted-system/kernel-modules` vs `/run/current-system/kernel-modules`

If any of those store paths differ—and the current time falls inside `rebootWindow`—the service schedules `systemctl reboot`. Pure userspace updates (for example, an `nginx` or `caddy` bump) are activated immediately by `switch` without a reboot.

> [!NOTE]
> `rebootWindow` uses the host's local timezone (`time.timeZone`). If `dates` is `"04:00"` and `randomizedDelaySec` is `"45min"`, ensure `rebootWindow.upper` is well past `04:45` (such as `"05:30"`) so a delayed upgrade does not miss its reboot window.

## Pull-Based GitOps Alternative: `comin`

For machines behind NAT or air-gapped subnets that need GitOps semantics beyond `system.autoUpgrade`, `services.comin` polls a Git repository on a short interval, supports separate `testing` and `main` branches, and exposes Prometheus metrics and automatic rollback hooks:

```nix
{ inputs, ... }:
{
  imports = [ inputs.comin.nixosModules.comin ];

  services.comin = {
    enable = true;
    remotes = [
      {
        name = "origin";
        url = "https://github.com/my-org/nixos-fleet.git";
        branches.main.name = "main";
      }
    ];
  };
}
```

## Failure Modes and Operational Safeguards

| Failure Mode | Symptom | Root Cause & Mitigation |
| :--- | :--- | :--- |
| **Evaluation OOM on small VPS** | `nixos-upgrade.service` killed with `status=137` | Evaluating `nixpkgs` on a 1 GiB RAM host exhausts memory. Build in CI and push to a binary cache, or add zram/swap and cap `nix.settings.max-jobs = 1`. |
| **Unwanted daytime reboot** | Host reboots during business hours | `allowReboot = true` without `rebootWindow`, or `dates` set outside `rebootWindow` while `operation = "boot"` queued a kernel change. Always pair `allowReboot` with `rebootWindow`. |
| **Stateful service disruption** | Active database connections or jobs dropped on reboot | `nixos-upgrade` reboots without application-level draining. Keep `allowReboot = false` on stateful database primaries and reboot them manually in maintenance windows. |
| **Silent upgrade drift** | Host stays weeks behind `main` | `nixos-upgrade.service` failed (e.g., transient DNS error or flake evaluation error) and nobody checks `systemctl status nixos-upgrade`. Add `OnFailure=` alerting or monitor `systemd_unit_state{name="nixos-upgrade.service"}`. |
| **GitHub API rate limits** | `HTTP 403 rate limit exceeded` on fleet nodes | Many hosts polling `github:org/repo` unauthenticated from a shared NAT IP. Serve the flake over `git+https://` from a self-hosted mirror or configure `access-tokens` in `nix.settings`. |
