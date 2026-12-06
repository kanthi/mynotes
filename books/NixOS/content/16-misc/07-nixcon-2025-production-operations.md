# NixCon 2025: operating NixOS in production

Operating a fleet of NixOS machines in production requires separating **build-time evaluation** from **runtime activation**, gating rollouts behind canary health checks, and ensuring every change—including kernel, systemd unit, and secret updates—can roll back automatically if a node loses connectivity or fails readiness probes.

![Production NixOS fleet operations pipeline from flake eval to binary cache and canary switch](../../images/diagram-nixos-fleet-ops-pipeline.svg)

## End-to-End Fleet Rollout Pipeline

Production NixOS teams treat configuration deployment as a four-stage immutable artifact pipeline rather than running `nixos-rebuild` directly on live servers:

1. **Pinned Evaluation**: CI evaluates `nixosConfigurations.<host>.config.system.build.toplevel` from a locked `flake.lock` commit.
2. **Pre-Build and Cache Publication**: CI builds all system closures on dedicated builders and pushes signed `.narinfo` + `.nar.zst` artifacts to an internal binary cache (`harmonia`, `attic`, or `s3://`). Production hosts never compile packages locally.
3. **Canary Activation**: A subset of non-critical or canary hosts pulls the pre-built `toplevel` store path and runs `switch-to-configuration`.
4. **Health Verification and Fleet Expansion**: Automated probes verify systemd units, HTTP/TCP endpoints, and error rates before promoting the same Git SHA to the remaining fleet.

## Push vs Pull Fleet Convergence

Two primary operational models govern how hosts receive new generations:

### Push-Based Deployment (`deploy-rs` and `colmena`)

Push tools orchestrate rollouts from a CI runner or operator workstation over SSH:

- **`colmena`**: Evaluates the entire fleet in one pass, builds closures, copies them in parallel, and applies `switch` or `boot` across tagged node groups (`colmena apply --on @canary`).
- **`deploy-rs`**: Adds **magic rollback**: after activating a new profile, `deploy-rs` waits for the controller to confirm SSH reachability and delete a sentinel. If a firewall typo or broken network config severs SSH, the target host automatically reverts to the previous generation after a timeout (default 240 seconds).

```nix
# Example deploy-rs node definition in flake.nix
{
  deploy.nodes.edge-01 = {
    hostname = "edge-01.prod.internal";
    sshUser = "deploy";
    magicRollback = true;
    autoRollback = true;
    confirmTimeout = 120;
    profiles.system = {
      user = "root";
      path = deploy-rs.lib.x86_64-linux.activate.nixos
        self.nixosConfigurations.edge-01;
    };
  };
}
```

### Pull-Based GitOps (`comin`)

For hosts behind NAT, dynamic IPs, or intermittent edge links, `comin` runs as a systemd service on each NixOS host, polling a Git repository (and optionally a `testing` branch for canaries) on a schedule, fetching pre-built closures from the binary cache, and switching locally.

```nix
{
  services.comin = {
    enable = true;
    remotes = [{
      name = "origin";
      url = "https://git.internal.example/infra/nixos-fleet.git";
      branches.main.name = "main";
      poller.period = 300;
    }];
  };
}
```

> [!IMPORTANT]
> When using `comin`, disable ad-hoc manual `nixos-rebuild switch` on managed hosts and configure `nix.settings.builders = ""` on edge nodes so they fail fast if a closure is missing from the binary cache rather than attempting to compile locally.

## Safe Activation and Zero-Downtime Switches

Running `switch-to-configuration switch` diffs the running `/run/current-system` against the new `toplevel` and restarts only changed systemd units. Controlling blast radius relies on three NixOS primitives:

- **`systemd.services.<name>.restartTriggers` / `reloadTriggers`**: Explicitly bind a service restart or `SIGHUP` reload to config file derivations rather than relying on implicit unit file changes.
- **`systemd.services.<name>.restartIfChanged = false;`**: Prevent disruptive restarts of stateful databases or VPN tunnels during minor package bumps; schedule those restarts during maintenance windows via `nixos-rebuild boot` + planned reboot.
- **`nix store diff-closures`**: Always inspect the exact package and kernel delta before promoting a build from canary to production:

```bash
# Compare the currently booted system against a newly built closure
nix store diff-closures /run/current-system ./result
```

## Secrets Management and Hardware Attestation

Anything placed inside a Nix expression ends up world-readable inside `/nix/store`. Production fleets keep plaintext secrets out of the store using two patterns:

- **`sops-nix` / `agenix`**: Secrets are encrypted in Git using `age` or GPG keys and decrypted at activation time into `/run/secrets` (`ramfs`/`tmpfs`) using the host's SSH Ed25519 host key or an age key provisioned at install time.
- **TPM2-Sealed Credentials (`systemd-creds`)**: On bare-metal hosts with TPM 2.0 and Secure Boot (`lanzaboote`), bind disk encryption and service credentials to TPM PCRs (`systemd-cryptenroll --tpm2-device=auto`) so stolen disks cannot decrypt secrets offline.

## Post-Incident Forensics and Rollback Hygiene

Because every NixOS generation is an immutable symlink in `/nix/var/nix/profiles/system-*-link`, incident recovery is deterministic:

```bash
# List available generations with NixOS version and kernel
sudo nix-env --list-generations --profile /nix/var/nix/profiles/system

# Roll back immediately to the previous generation
sudo nixos-rebuild switch --rollback

# Or activate a specific known-good generation directly
sudo /nix/var/nix/profiles/system-42-link/bin/switch-to-configuration switch
```

To prevent garbage collection from deleting your last known-good generation while keeping `/boot` from overflowing:

```nix
{
  boot.loader.systemd-boot.configurationLimit = 10;
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 30d";
  };
}
```

## Production Failure Modes

| Failure Mode | Cause | Diagnosis & Mitigation |
| :--- | :--- | :--- |
| **`deploy-rs` triggers false-positive rollback** | Activation succeeded, but restarting `sshd` or `nftables` took longer than `confirmTimeout`, or SSH multiplexing stalled. | Increase `confirmTimeout` to 180–240s, avoid restarting `sshd` unnecessarily, and verify `ControlMaster` isn't holding stale sockets. |
| **Edge host OOMs during `comin` pull** | CI failed to push the closure to the binary cache, so the small edge node fell back to local evaluation/compilation. | Set `nix.settings.max-jobs = 0;` on resource-constrained edge nodes and gate `comin` branch promotion on CI cache upload success. |
| **Secret leaked into `/nix/store`** | A secret was passed via `pkgs.writeText` or `builtins.readFile` directly inside a NixOS module. | Audit `/nix/store` references; always pass file paths (e.g., `config.sops.secrets.db_pass.path` pointing to `/run/secrets/...`), never file contents. |
| **Service runs stale config after `switch`** | Config file is referenced by path outside the unit's `ExecStart` environment, so systemd sees no unit diff. | Add the config derivation to `systemd.services.<name>.restartTriggers` or `reloadTriggers`. |
| **Unbootable `/boot` full during security patch** | Unbounded kernel generations filled a small 512 MiB ESP. | Enforce `boot.loader.systemd-boot.configurationLimit = 8;` and run `nix-collect-garbage -d` followed by `nixos-rebuild boot` to prune stale kernels. |
