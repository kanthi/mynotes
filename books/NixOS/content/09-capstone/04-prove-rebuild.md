---
title: 'Capstone: prove rebuildability'
---

# Capstone: prove rebuildability

A host that builds once on a developer's machine is not proven rebuildable. Rebuildability requires automated behavioral tests (`nixosTest`) that boot the configuration in a clean QEMU VM, assert real network and secret decryption behavior, and fail loudly when a module regresses—paired with an operational runbook (`docs/RUNBOOK.md`) and architecture diagram that an on-call engineer can execute under pressure.

## Writing a behavioral nixosTest

Evaluation checks (`nix flake check` building `toplevel`) only prove that Nix expressions type-check and compile. They do not catch a broken systemd unit ordering, a missing firewall port, a wrong secret file owner, or a misconfigured Caddy route. A `nixosTest` derivation boots one or more NixOS VMs inside QEMU and runs a Python test driver against the live services.

Create `tests/capstone-integration.nix` using `pkgs.testers.runNixOSTest`:

```nix
# tests/capstone-integration.nix
{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "capstone-a-integration";

  nodes.server = { pkgs, ... }: {
    imports = [
      ../modules/nixos/capstone-app.nix
      ../modules/nixos/front-door.nix
    ];

    # Override sops-nix in the isolated test VM with a deterministic test fixture
    sops.age.sshKeyPaths = pkgs.lib.mkForce [ ];
    systemd.tmpfiles.rules = [
      "d /run/secrets 0755 root root -"
      "f /run/secrets/app_api_token 0400 capstone capstone - test-token-value"
    ];
    systemd.services.sops-nix.enable = false;

    services.capstoneApp = {
      enable = true;
      port = 8080;
      domain = "app.lab.internal";
    };
  };

  testScript = ''
    start_all()

    server.wait_for_unit("capstone-app.service")
    server.wait_for_unit("caddy.service")
    server.wait_for_open_port(443)
    server.wait_for_open_port(8080)

    # Verify backend does not listen on 0.0.0.0
    listen_out = server.succeed("ss -tlnH sport = :8080")
    assert "127.0.0.1:8080" in listen_out, f"Unexpected bind address: {listen_out}"

    # Verify reverse proxy front door returns 200 on /healthz
    health = server.succeed(
        "curl -sk --resolve app.lab.internal:443:127.0.0.1 https://app.lab.internal/healthz"
    )
    assert health.strip() == "ok", f"Unexpected health response: {health}"

    # Verify firewall blocks direct external access to backend port 8080
    fw_rules = server.succeed("nft list ruleset")
    assert "8080" not in fw_rules, "Backend port 8080 leaked into firewall allowlist"
  '';
}
```

Wire the integration test into `flake.nix` under `checks.x86_64-linux`:

```nix
# flake.nix (checks excerpt)
checks.${system}.integration = import ./tests/capstone-integration.nix {
  inherit pkgs;
};
```

Run the test suite and save the output:

```bash
nix build .#checks.x86_64-linux.integration --print-build-logs \
  2>&1 | tee ~/lab/nixos/capstone/prove/nixos-test.log
```

## Proving the test catches real regressions

A test suite that always passes provides zero confidence until it is observed failing on a real defect. Introduce a temporary regression—such as removing `443` from `networking.firewall.allowedTCPPorts` or changing `LoadCredential` to an unreadable path—and confirm `nix build .#checks.x86_64-linux.integration` fails with a clear diagnostic.

```bash
# 1. Temporarily break modules/nixos/front-door.nix (comment out port 443)
# 2. Run the check and confirm it fails at wait_for_open_port or firewall assertion
nix build .#checks.x86_64-linux.integration --print-build-logs \
  2>&1 | tee ~/lab/nixos/capstone/prove/regression-fail.log || true

# 3. Revert the intentional break and re-run to confirm green
git checkout -- modules/nixos/front-door.nix
nix build .#checks.x86_64-linux.integration --print-build-logs
```

> [!IMPORTANT]
> Never leave a bypassed or commented-out assertion in `testScript` to make CI pass. If a service takes longer to bind under heavy VM load, use `wait_for_open_port` or `wait_until_succeeds` rather than `time.sleep` or removing the check.

## Interactive debugging of failing VM tests

When a `nixosTest` fails, launching the interactive driver avoids rebuilding from scratch on every edit. Build the `.driverInteractive` attribute and step through the Python shell:

```bash
nix run .#checks.x86_64-linux.integration.driverInteractive
```

Inside the interactive prompt, start the VM (`start_all()`), inspect journal logs (`server.succeed("journalctl -u caddy -n 30")`), or open a shell on the guest (`server.shell_interact()`). See [NixOS tests](../07-ops-and-fleet/08-nixos-tests.md) for advanced multi-node test patterns and subtest structuring.

## Completing ARCHITECTURE.md and RUNBOOK.md

Documentation written after a failure is too late. Update `docs/ARCHITECTURE.md` with the exact host roles, network CIDR (`10.77.0.0/24`), trust boundaries, and data flows between `nix-dev` (builder/cache) and `nix-target-01`.

Author `docs/RUNBOOK.md` as a copy-pasteable operational manual with zero ambiguity:

```markdown
# RUNBOOK.md — nix-target-01

## Health verification
1. Front door probe:
   `curl -sk --resolve app.lab.internal:443:10.77.0.20 https://app.lab.internal/healthz`
2. Systemd unit status:
   `ssh ops@10.77.0.20 "systemctl status capstone-app caddy sops-nix --no-pager"`

## Standard deploy
1. Verify clean git tree and passing checks: `nix flake check`
2. Deploy with automatic rollback: `nix run nixpkgs#deploy-rs -- .#nix-target-01`
3. Re-run front door health probe.

## Emergency rollback
1. List generations: `ssh ops@10.77.0.20 "sudo nix-env --list-generations -p /nix/var/nix/profiles/system"`
2. Switch to previous generation:
   `ssh ops@10.77.0.20 "sudo /nix/var/nix/profiles/system/bin/switch-to-configuration switch"`
   (or `sudo nixos-rebuild switch --rollback` on the host)
3. Verify `/healthz` returns `200 ok`.
```

## Rebuildability verification failure modes

| Failure symptom | Underlying cause | Fix |
| :--- | :--- | :--- |
| `nixosTest` fails immediately with `Could not access KVM kernel module` | `/dev/kvm` missing or user not in `kvm` group | Add operator to `kvm` group or enable nested virtualization on hypervisor |
| `sops-nix` fails inside `nixosTest` VM | Test VM lacks `/etc/ssh/ssh_host_ed25519_key` matching `.sops.yaml` | Stub `/run/secrets/` via `systemd.tmpfiles.rules` or inject a test `age` key |
| `wait_for_open_port(443)` times out | `caddy.service` failed to bind or crashed on invalid Caddyfile syntax | Run `driverInteractive` and inspect `server.succeed("journalctl -u caddy")` |
| `RUNBOOK.md` commands fail during drill | Documented IP, user, or flake attribute name drifted from `flake.nix` | Execute every runbook command verbatim and commit corrections immediately |

With behavioral tests and the operational runbook verified, move to [Optional multi-node bar](05-optional-multi-node.md) to freeze a tagged baseline before running destructive disaster recovery drills.
