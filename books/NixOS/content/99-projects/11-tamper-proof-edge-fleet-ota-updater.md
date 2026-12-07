---
title: '11. Project: Tamper-Proof Edge Fleet OTA Updater in Rust and NixOS'
---

# Project: Tamper-Proof Edge Fleet OTA Updater in Rust and NixOS

Autonomous edge nodes operating behind cellular NAT, intermittent SATCOM links, or air-gapped forward relays cannot rely on inbound SSH push deployments (`colmena` or `deploy-rs`). At the same time, running `nixos-rebuild --update-input` on unattended field hardware creates unacceptable risks: unsigned mirror tampering, downgrade replay attacks, evaluation out-of-memory kills, and bricked units that never recover if a bad firewall or service breaks connectivity.

This project builds **`edge-ota-agent`**, a lightweight Rust OTA daemon packaged in a Nix flake. It fetches an **Ed25519-signed release manifest**, pulls **signed NixOS system closures** from a Harmonia or Attic binary cache (established in [Project 10 — Monorepo build farm](10-nixos-monorepo-build-farm-binary-cache.md)), activates the generation atomically, verifies `systemd` and application health probes, and automatically reverts via `switch-to-configuration` if any post-upgrade probe fails.

```text
Signed Release Manifest (Ed25519 + monotonic epoch)
        │
        ▼ (1. Verify signature & epoch > local state)
Signed Binary Cache (Harmonia / Attic)
        │
        ▼ (2. nix copy --from + nix store verify, require-sigs = true)
Edge Node /nix/store
        │
        ▼ (3. Snapshot prev closure ─▶ nixos-rebuild switch / set profile)
Post-Upgrade Probes (systemctl is-system-running + HTTP /healthz)
   ├── PASS ──▶ Commit state.json (new epoch)
   └── FAIL ──▶ Restore prev profile ─▶ <prev>/bin/switch-to-configuration switch ─▶ Quarantine epoch
```

---

## Threat Model and Manifest Chain of Trust

A binary cache signature alone proves *who compiled a store path*, not *whether that closure is still authorized for this fleet today*. Without a signed release manifest enforcing monotonic epochs, an attacker intercepting HTTP traffic could replay a valid, cache-signed closure from six months ago containing a known CVE (a **rollback/downgrade attack**).

Pair two independent cryptographic checks before touching `/nix/var/nix/profiles/system`:

1. **Release Manifest Signature (Ed25519)**: Signed offline or in CI HSM (`manifest.json` + `manifest.json.sig`), pinning `epoch` (strictly increasing integer), `role`, `toplevel` store path, optional `flake_ref`, and `probe_url`.
2. **Nix Store Closure Signature (`narinfo`)**: Enforced by Nix (`require-sigs = true` and pinned `trusted-public-keys`) during `nix copy` and `nix store verify --recursive`.

```json
{
  "epoch": 42,
  "version": "2026.12.07-a1b2c3d",
  "role": "edge-gateway",
  "toplevel": "/nix/store/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx-nixos-system-edge-gw-26.05",
  "flake_ref": "https://ota.internal.example/releases/a1b2c3d/flake.tar.gz#edge-gw",
  "health_probe_url": "http://127.0.0.1:8080/healthz",
  "required_units": ["edge-telemetry.service", "wireguard-wg0.service"]
}
```

> [!CAUTION]
> Never pass `--no-check-sigs` or `--option require-sigs false` inside an OTA agent, even on private mesh networks. Always verify both the manifest Ed25519 signature and the Nix store signatures before linking any path into `/nix/var/nix/profiles/system`.

---

## Repository Layout

Keep the Rust crate, NixOS module, signing helper, and VM integration test inside a single flake:

```text
edge-ota/
├── flake.nix
├── flake.lock
├── Cargo.toml
├── Cargo.lock
├── src/
│   └── main.rs                # Tamper-proof Rust OTA daemon
├── modules/
│   └── edge-ota.nix           # Hardened NixOS service & timer module
└── tests/
    └── ota-rollback-test.nix  # Multi-VM runNixOSTest (cache + edge node)
```

---

## Implementing the Rust OTA Agent

Keep dependencies minimal (`ed25519-dalek`, `hex`, `serde`, `serde_json`, `ureq`) so cross-compiling to `aarch64-linux` or `x86_64-linux` with `buildRustPackage` stays fast and deterministic.

```toml
# Cargo.toml
[package]
name = "edge-ota-agent"
version = "0.1.0"
edition = "2021"

[dependencies]
ed25519-dalek = "2.1"
hex = "0.4"
serde = { version = "1.0", features = ["derive"] }
serde_json = "1.0"
ureq = "2.10"
```

### Core Verification, Activation, and Rollback Loop (`src/main.rs`)

The agent loads the pinned Ed25519 verifying key from disk, checks the remote manifest, refuses replays or quarantined epochs, pulls the signed closure from the binary cache, runs `nixos-rebuild switch` (or sets the pulled closure directly when zero-evaluation mode is configured), probes `systemd` and HTTP health, and rolls back automatically using `switch-to-configuration` if any check fails:

```rust
// src/main.rs
use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread::sleep;
use std::time::{Duration, Instant};

const SYSTEM_PROFILE: &str = "/nix/var/nix/profiles/system";

#[derive(Debug, Deserialize)]
struct ReleaseManifest {
    epoch: u64,
    version: String,
    role: String,
    toplevel: String,
    flake_ref: Option<String>,
    health_probe_url: Option<String>,
    required_units: Vec<String>,
}

#[derive(Debug, Default, Serialize, Deserialize)]
struct AgentState {
    current_epoch: u64,
    quarantined_epochs: HashSet<u64>,
}

#[derive(Debug, Deserialize)]
struct AgentConfig {
    manifest_url: String,
    signature_url: String,
    cache_url: String,
    cache_trusted_key: String,
    manifest_pubkey_hex: String,
    expected_role: String,
    state_file: PathBuf,
    probe_timeout_secs: u64,
}

fn run_cmd(prog: &str, args: &[&str]) -> Result<String, String> {
    let out = Command::new(prog)
        .args(args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .output()
        .map_err(|e| format!("failed to spawn {prog}: {e}"))?;

    if out.status.success() {
        Ok(String::from_utf8_lossy(&out.stdout).into_owned())
    } else {
        Err(format!(
            "{prog} {:?} exited {}: {}",
            args,
            out.status,
            String::from_utf8_lossy(&out.stderr)
        ))
    }
}

fn verify_manifest(raw_json: &[u8], sig_hex: &str, pubkey_hex: &str) -> Result<ReleaseManifest, String> {
    let pk_bytes: [u8; 32] = hex::decode(pubkey_hex.trim())
        .map_err(|e| format!("invalid pubkey hex: {e}"))?
        .try_into()
        .map_err(|_| "manifest pubkey must be 32 bytes".to_string())?;
    let sig_bytes: [u8; 64] = hex::decode(sig_hex.trim())
        .map_err(|e| format!("invalid signature hex: {e}"))?
        .try_into()
        .map_err(|_| "manifest signature must be 64 bytes".to_string())?;

    let vk = VerifyingKey::from_bytes(&pk_bytes).map_err(|e| format!("bad pubkey: {e}"))?;
    let sig = Signature::from_bytes(&sig_bytes);
    vk.verify(raw_json, &sig)
        .map_err(|e| format!("manifest signature verification failed: {e}"))?;

    serde_json::from_slice(raw_json).map_err(|e| format!("invalid manifest json: {e}"))
}

fn pull_and_verify_closure(cfg: &AgentConfig, toplevel: &str) -> Result<(), String> {
    if !toplevel.starts_with("/nix/store/") || toplevel.contains("..") {
        return Err(format!("refusing untrusted store path: {toplevel}"));
    }

    run_cmd(
        "nix",
        &[
            "copy",
            "--from",
            &cfg.cache_url,
            "--option",
            "require-sigs",
            "true",
            "--option",
            "trusted-public-keys",
            &cfg.cache_trusted_key,
            toplevel,
        ],
    )?;

    run_cmd(
        "nix",
        &[
            "store",
            "verify",
            "--recursive",
            "--trusted-public-keys",
            &cfg.cache_trusted_key,
            toplevel,
        ],
    )?;
    Ok(())
}

fn apply_update(cfg: &AgentConfig, manifest: &ReleaseManifest) -> Result<(), String> {
    if let Some(flake_ref) = &manifest.flake_ref {
        run_cmd(
            "nixos-rebuild",
            &[
                "switch",
                "--flake",
                flake_ref,
                "--no-write-lock-file",
                "--option",
                "require-sigs",
                "true",
                "--option",
                "substituters",
                &cfg.cache_url,
                "--option",
                "trusted-public-keys",
                &cfg.cache_trusted_key,
            ],
        )?;
    } else {
        // Zero-eval path for RAM-constrained devices: activate pre-pulled closure directly
        run_cmd("nix-env", &["-p", SYSTEM_PROFILE, "--set", &manifest.toplevel])?;
        let switch_bin = format!("{}/bin/switch-to-configuration", manifest.toplevel);
        run_cmd(&switch_bin, &["switch"])?;
    }
    Ok(())
}

fn verify_post_upgrade_health(manifest: &ReleaseManifest, timeout_secs: u64) -> Result<(), String> {
    let deadline = Instant::now() + Duration::from_secs(timeout_secs);
    loop {
        let mut all_ok = true;

        // 1. Ensure systemd reached clean running state (not degraded or maintenance)
        match run_cmd("systemctl", &["is-system-running"]) {
            Ok(state) if state.trim() == "running" => {}
            Ok(state) => all_ok = false_msg(&format!("systemd state: {}", state.trim())),
            Err(e) => all_ok = false_msg(&e),
        }

        // 2. Verify every required service unit is active
        if all_ok {
            for unit in &manifest.required_units {
                if run_cmd("systemctl", &["is-active", "--quiet", unit]).is_err() {
                    all_ok = false_msg(&format!("unit {unit} is not active"));
                    break;
                }
            }
        }

        // 3. Exercise application HTTP probe if configured
        if all_ok {
            if let Some(url) = &manifest.health_probe_url {
                if ureq::get(url).timeout(Duration::from_secs(3)).call().is_err() {
                    all_ok = false_msg(&format!("HTTP health probe failed: {url}"));
                }
            }
        }

        if all_ok {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err(format!("post-upgrade probe timed out after {timeout_secs}s"));
        }
        sleep(Duration::from_secs(2));
    }
}

fn false_msg(msg: &str) -> bool {
    eprintln!("probe pending: {msg}");
    false
}

fn rollback_to(prev_closure: &Path) -> Result<(), String> {
    let prev_str = prev_closure.to_string_lossy();
    run_cmd("nix-env", &["-p", SYSTEM_PROFILE, "--set", &prev_str])?;
    let switch_bin = prev_closure.join("bin/switch-to-configuration");
    let switch_str = switch_bin.to_string_lossy();
    run_cmd(&switch_str, &["switch"])?;
    Ok(())
}

fn load_state(path: &Path) -> AgentState {
    fs::read(path)
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default()
}

fn save_state(path: &Path, state: &AgentState) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let tmp = path.with_extension("json.tmp");
    fs::write(&tmp, serde_json::to_vec_pretty(state).unwrap()).map_err(|e| e.to_string())?;
    fs::rename(&tmp, path).map_err(|e| e.to_string())
}

fn main() {
    let cfg_path = env::args().nth(1).unwrap_or_else(|| "/etc/edge-ota/config.json".to_string());
    let cfg: AgentConfig = serde_json::from_slice(&fs::read(&cfg_path).expect("read config"))
        .expect("parse config");

    let mut state = load_state(&cfg.state_file);

    let raw_manifest = ureq::get(&cfg.manifest_url)
        .call()
        .expect("fetch manifest")
        .into_string()
        .expect("manifest utf8");
    let sig_hex = ureq::get(&cfg.signature_url)
        .call()
        .expect("fetch signature")
        .into_string()
        .expect("signature utf8");

    let manifest = verify_manifest(raw_manifest.as_bytes(), &sig_hex, &cfg.manifest_pubkey_hex)
        .expect("reject tampered manifest");

    if manifest.role != cfg.expected_role {
        panic!("role mismatch: got {}, expected {}", manifest.role, cfg.expected_role);
    }
    if state.quarantined_epochs.contains(&manifest.epoch) {
        eprintln!("epoch {} is quarantined; skipping", manifest.epoch);
        return;
    }
    if manifest.epoch <= state.current_epoch {
        println!("up to date at epoch {}", state.current_epoch);
        return;
    }

    let prev_closure = fs::canonicalize(SYSTEM_PROFILE).expect("resolve active system closure");
    if prev_closure.to_string_lossy() == manifest.toplevel {
        state.current_epoch = manifest.epoch;
        save_state(&cfg.state_file, &state).expect("persist epoch");
        return;
    }

    println!("updating to {} (epoch {})", manifest.version, manifest.epoch);
    pull_and_verify_closure(&cfg, &manifest.toplevel).expect("pull signed closure");
    apply_update(&cfg, &manifest).expect("apply nixos update");

    if let Err(err) = verify_post_upgrade_health(&manifest, cfg.probe_timeout_secs) {
        eprintln!("post-upgrade verification failed ({err}); rolling back to {:?}", prev_closure);
        rollback_to(&prev_closure).expect("CRITICAL: rollback failed");
        state.quarantined_epochs.insert(manifest.epoch);
        save_state(&cfg.state_file, &state).expect("persist quarantined epoch");
        std::process::exit(1);
    }

    state.current_epoch = manifest.epoch;
    save_state(&cfg.state_file, &state).expect("persist updated epoch");
    println!("upgrade to epoch {} verified and committed", manifest.epoch);
}
```

> [!NOTE]
> Running `nix-env -p /nix/var/nix/profiles/system --set <closure>` followed by `<closure>/bin/switch-to-configuration switch` executes the exact activation and bootloader registration phases of `nixos-rebuild switch` without requiring `nixpkgs` evaluation on 512 MiB edge gateways. Using `test` instead of `switch` prior to verification leaves the bootloader untouched until probes pass, preventing a power cut mid-probe from booting an unverified generation.

---

## Packaging the Agent and Hardening the NixOS Module

Package `edge-ota-agent` via `rustPlatform.buildRustPackage` and wrap runtime dependencies (`nix`, `nixos-rebuild`, `systemd`) into `PATH` via `makeWrapper` so the service never depends on interactive shell profiles.

```nix
# flake.nix (packaging excerpt)
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
    in
    {
      packages.${system}.edge-ota-agent = pkgs.rustPlatform.buildRustPackage {
        pname = "edge-ota-agent";
        version = "0.1.0";
        src = ./.;
        cargoLock.lockFile = ./Cargo.lock;

        nativeBuildInputs = [ pkgs.makeWrapper ];
        postFixup = ''
          wrapProgram $out/bin/edge-ota-agent \
            --prefix PATH : ${pkgs.lib.makeBinPath [ pkgs.nix pkgs.nixos-rebuild pkgs.systemd ]}
        '';
      };

      nixosModules.edge-ota = import ./modules/edge-ota.nix;
      checks.${system}.ota-rollback = import ./tests/ota-rollback-test.nix {
        inherit pkgs;
        agentPkg = self.packages.${system}.edge-ota-agent;
        brokenToplevel = self.nixosConfigurations.edge-broken-fixture.config.system.build.toplevel;
        testKeys = import ./tests/lib/mk-test-keys.nix {
          inherit pkgs;
          brokenToplevel = self.nixosConfigurations.edge-broken-fixture.config.system.build.toplevel;
        };
      };
    };
}
```

### Critical `systemd` Self-Preservation Flags

When `edge-ota.service` invokes `switch-to-configuration switch` while an update alters `edge-ota`'s own unit or config, `systemd` would ordinarily stop and restart `edge-ota.service` mid-execution—terminating the process before it can probe health or perform rollback!

Set `stopIfChanged = false;`, `restartIfChanged = false;`, and `reloadIfChanged = false;` on the OTA unit so `switch-to-configuration` leaves the active OTA transaction uninterrupted:

```nix
# modules/edge-ota.nix
{ config, lib, pkgs, ... }:
let
  cfg = config.services.edgeOta;
  cfgFile = pkgs.writeText "edge-ota-config.json" (builtins.toJSON {
    inherit (cfg)
      manifest_url
      signature_url
      cache_url
      cache_trusted_key
      manifest_pubkey_hex
      expected_role
      probe_timeout_secs
      ;
    state_file = "/var/lib/edge-ota/state.json";
  });
in
{
  options.services.edgeOta = {
    enable = lib.mkEnableOption "Tamper-proof NixOS edge OTA agent";
    manifest_url = lib.mkOption { type = lib.types.str; };
    signature_url = lib.mkOption { type = lib.types.str; };
    cache_url = lib.mkOption { type = lib.types.str; };
    cache_trusted_key = lib.mkOption { type = lib.types.str; };
    manifest_pubkey_hex = lib.mkOption { type = lib.types.str; };
    expected_role = lib.mkOption { type = lib.types.str; };
    probe_timeout_secs = lib.mkOption {
      type = lib.types.ints.positive;
      default = 45;
    };
    package = lib.mkOption {
      type = lib.types.package;
    };
  };

  config = lib.mkIf cfg.enable {
    nix.settings = {
      require-sigs = true;
      trusted-public-keys = [ cfg.cache_trusted_key ];
    };

    systemd.services.edge-ota = {
      description = "Tamper-Proof Edge OTA Updater";
      after = [ "network-online.target" "nix-daemon.service" ];
      wants = [ "network-online.target" "nix-daemon.service" ];

      # Prevent switch-to-configuration from killing the running OTA probe/rollback loop
      stopIfChanged = false;
      restartIfChanged = false;
      reloadIfChanged = false;

      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${cfg.package}/bin/edge-ota-agent ${cfgFile}";
        StateDirectory = "edge-ota";
        ProtectHome = true;
        PrivateTmp = true;
        NoNewPrivileges = false;
      };
    };

    systemd.timers.edge-ota = {
      wantedBy = [ "timers.target" ];
      timerConfig = {
        OnBootSec = "2min";
        OnUnitActiveSec = "5min";
        RandomizedDelaySec = "30s";
      };
    };
  };
}
```

---

## Verifying Upgrade and Automatic Rollback with `runNixOSTest`

Prove both tampered-manifest rejection and automatic rollback inside an automated two-VM test: `cache` runs `services.harmonia` behind Nginx to serve signed closures directly from `/nix/store`, and `edge` runs `edge-ota-agent` with `virtualisation.writableStore = true` so `nix copy` and `switch-to-configuration` mutate the guest overlay store cleanly:

```nix
# tests/ota-rollback-test.nix
{ pkgs, agentPkg, brokenToplevel, testKeys }:

pkgs.testers.runNixOSTest {
  name = "edge-ota-signed-upgrade-and-rollback";
  node.pkgs = pkgs;

  nodes = {
    cache = { ... }: {
      networking.firewall.allowedTCPPorts = [ 80 ];
      # Keep brokenToplevel in the cache VM's store so Harmonia serves it directly
      environment.etc."ota-targets/broken-toplevel".source = brokenToplevel;

      services.harmonia = {
        enable = true;
        signKeyPaths = [ "${testKeys}/cache-priv.key" ];
        settings.bind = "127.0.0.1:5000";
      };

      services.nginx = {
        enable = true;
        virtualHosts."cache" = {
          locations."/cache/".proxyPass = "http://127.0.0.1:5000/";
          locations."/".root = "/srv/ota";
        };
      };
    };

    edge = { ... }: {
      virtualisation.writableStore = true;
      networking.firewall.allowedTCPPorts = [ 8080 ];
      services.edgeOta = {
        enable = true;
        package = agentPkg;
        manifest_url = "http://cache/manifest.json";
        signature_url = "http://cache/manifest.json.sig";
        cache_url = "http://cache/cache";
        cache_trusted_key = builtins.readFile "${testKeys}/cache-pub.key";
        manifest_pubkey_hex = builtins.readFile "${testKeys}/manifest-pub.hex";
        expected_role = "edge-gateway";
        probe_timeout_secs = 15;
      };
    };
  };

  testScript = ''
    start_all()
    cache.wait_for_unit("harmonia.service")
    cache.wait_for_unit("nginx.service")
    edge.wait_for_unit("nix-daemon.service")

    baseline = edge.succeed("readlink -f /run/current-system").strip()

    with subtest("Reject tampered manifest signature before touching system profile"):
        cache.succeed(
            "mkdir -p /srv/ota && "
            "echo '{\"epoch\":10}' > /srv/ota/manifest.json && "
            "echo '0000' > /srv/ota/manifest.json.sig"
        )
        edge.fail("systemctl start edge-ota.service")
        assert edge.succeed("readlink -f /run/current-system").strip() == baseline

    with subtest("Rollback automatically when post-upgrade probe fails and quarantine epoch"):
        cache.succeed(
            "cp ${testKeys}/broken-manifest.json /srv/ota/manifest.json && "
            "cp ${testKeys}/broken-manifest.json.sig /srv/ota/manifest.json.sig"
        )
        # Upgrade applies brokenToplevel (broken required unit), fails probe, and reverts
        edge.fail("systemctl start edge-ota.service")
        assert edge.succeed("readlink -f /run/current-system").strip() == baseline
        state = edge.succeed("cat /var/lib/edge-ota/state.json")
        assert '"quarantined_epochs": [\n    2\n  ]' in state or "2" in state
  '';
}
```

Generate `testKeys` inside a sandboxed `runCommand` test fixture (`nix-store --generate-binary-cache-key` + Python `cryptography` / `pynacl` Ed25519 signature over `broken-manifest.json` referencing `brokenToplevel` at `epoch = 2`), ensuring the test keys never collide with production fleet credentials.

---

## Failure Modes and Diagnostics

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **OTA agent killed mid-upgrade** | Rollback never runs even though new service failed | `switch-to-configuration` restarted or stopped `edge-ota.service` | Set `stopIfChanged = false;`, `restartIfChanged = false;`, and `reloadIfChanged = false;` |
| **Infinite upgrade/rollback loop** | Every 5 minutes the edge node swaps to broken release and rolls back | Failed `epoch` was not persisted after rollback | Record `quarantined_epochs` in `/var/lib/edge-ota/state.json` on rollback |
| **Negative `narinfo` cache blocks rollout** | `nix copy` reports path missing right after CI publishes | Nix cached HTTP `404` for `narinfo-cache-negative-ttl` (default `3600s`) | Pass `--option narinfo-cache-negative-ttl 0` or publish manifest **after** cache upload completes |
| **`/boot` ESP fills up over months** | `switch-to-configuration` fails writing EFI boot entries | Unbounded generations retained in `/nix/var/nix/profiles/system` | Set `boot.loader.systemd-boot.configurationLimit = 5;` and run `nix-collect-garbage --delete-older-than 14d` |
| **Rollback leaves zombie services** | Old unit fails to restart cleanly during rollback | New closure kept a broken runtime file or mutated `/var/lib` schema | Keep state schema migrations backward-compatible across adjacent epochs |

## Related Chapters

- [Project 10 — Monorepo build farm and binary cache](10-nixos-monorepo-build-farm-binary-cache.md) builds the signed Harmonia/Attic cache consumed by `edge-ota-agent`.
- [Lab P3 — Cross-compiled ARM64 edge images and systemd-sysupdate OTA](../14-production-labs/12-lab-p3-cross-compiled-edge-ota-and-sysupdate.md) covers image-based A/B partition updates when full `dm-verity` root partitions are preferred over Nix store closure switching.
- [nixos-anywhere, comin, and the NixOS Deployment Landscape](../07-ops-and-fleet/04b-nixos-anywhere-comin-and-deploy-landscape.md) compares pull-based GitOps (`comin`) against pre-built closure agents.
