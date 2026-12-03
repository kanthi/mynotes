---
title: GitLab CI Integration
---

# GitLab CI Integration

GitLab CI pairs naturally with Nix because every job runs inside an explicit container image or a dedicated NixOS runner. However, container-based GitLab runners differ from full NixOS hosts in one critical respect: unprivileged Docker containers do not run `nix-daemon` or kernel user-namespace sandboxing by default, which requires deliberate configuration in `.gitlab-ci.yml`.

## Choosing a GitLab Runner executor

Select the runner executor based on whether your pipeline builds standard packages or full `nixosTest` VMs:

| Executor | Image / Host | Sandbox & `nix-daemon` | KVM (`nixosTest`) | Best for |
| :--- | :--- | :--- | :--- | :--- |
| **Docker (unprivileged)** | `nixos/nix:latest` | Single-user (`sandbox = false` unless configured) | No (unless `/dev/kvm` mounted) | Fast package builds, `nix flake check` without VMs |
| **NixOS Shell / Instance** | Dedicated NixOS VM | Full `nix-daemon` + strict Linux sandbox | Yes | Full fleet builds, `nixosTest`, persistent local `/nix/store` |
| **Kubernetes** | `nixos/nix` pod | Single-user unless sidecar/privileged | Rare | Elastic cloud CI backed by Attic or S3 cache |

> [!WARNING]
> Never mount a single shared host `/nix/store` into multiple concurrent **single-user** Docker jobs (`build-users-group =`). Without `nix-daemon` mediating locks and SQLite store metadata, concurrent builds corrupt `/nix/var/nix/db/db.sqlite`. Use a shared `nix-daemon` socket or keep each Docker container's `/nix/store` ephemeral and share artifacts via a binary cache.

## Configuring `.gitlab-ci.yml` for flakes

The official `nixos/nix` container image ships with classic Nix defaults. Enable `nix-command` and `flakes` via `NIX_CONFIG` (supported natively by Nix 2.4+ without editing `/etc/nix/nix.conf`), and configure `GIT_STRATEGY` so flake evaluation sees the full git tree:

```yaml
stages:
  - check
  - build
  - deploy

variables:
  NIX_CONFIG: |
    experimental-features = nix-command flakes
    extra-substituters = https://attic.example.internal/prod
    extra-trusted-public-keys = prod:9xK3...==
    accept-flake-config = false
  GIT_DEPTH: "0"

default:
  image: nixos/nix:2.24.11
  before_script:
    - nix --version

flake-check:
  stage: check
  script:
    - nix flake check --no-build --print-build-logs
    - nix build .#checks.x86_64-linux.lint --print-build-logs

build-hosts:
  stage: build
  script:
    - nix build .#nixosConfigurations.edge-01.config.system.build.toplevel -o result-edge-01
    - |
      if [ "$CI_COMMIT_BRANCH" = "$CI_DEFAULT_BRANCH" ] && [ -n "${ATTIC_TOKEN:-}" ]; then
        nix profile install nixpkgs#attic-client
        attic login prod https://attic.example.internal "$ATTIC_TOKEN"
        attic push prod:main ./result-edge-01
      fi
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
```

> [!IMPORTANT]
> Set `accept-flake-config = false` in CI unless you explicitly audit every `nixConfig` attribute in `flake.nix`. Enabling `accept-flake-config = true` allows a merge request that modifies `flake.nix` to inject arbitrary `substituters` or `plugin-files` into the CI runner.

## Persistent NixOS runners with `nix-daemon`

For organizations running self-hosted GitLab Runners on NixOS, provisioning a dedicated NixOS VM as a `shell` or `docker` (with `nix-daemon` socket bind-mounted) runner eliminates cold `/nix/store` downloads on every job.

Declare the runner service directly in NixOS:

```nix
{ config, pkgs, ... }:
{
  services.gitlab-runner = {
    enable = true;
    settings = {
      concurrent = 4;
      check_interval = 3;
    };
    services.nixos-builder = {
      authenticationTokenConfigFile = config.sops.secrets."gitlab/runner-token".path;
      executor = "shell";
      tagList = [ "nixos" "kvm" ];
      registrationFlags = [ "--run-untagged=false" ];
    };
  };

  # Allow the gitlab-runner user to run nixosTest VMs via KVM
  users.users.gitlab-runner.extraGroups = [ "kvm" ];

  # Periodic garbage collection to keep runner disk bounded
  nix.gc = {
    automatic = true;
    dates = "daily";
    options = "--delete-older-than 14d";
  };
}
```

Jobs targeting this runner inherit the host's `nix-daemon`, strict build sandbox, `/dev/kvm`, and warm `/nix/store`:

```yaml
vm-integration-tests:
  stage: check
  tags:
    - nixos
    - kvm
  script:
    - nix flake check --print-build-logs
```

## Automated deployment stage

Gate production deployments on protected branches (`main`) and use GitLab CI protected/masked variables or OIDC tokens for SSH/deploy credentials. Using `deploy-rs` with `magicRollback`:

```yaml
deploy-edge:
  stage: deploy
  tags:
    - nixos
  environment:
    name: production/edge-01
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
      when: manual
  before_script:
    - eval $(ssh-agent -s)
    - echo "$DEPLOY_SSH_KEY" | tr -d '\r' | ssh-add -
    - mkdir -p ~/.ssh && chmod 700 ~/.ssh
    - echo "$DEPLOY_KNOWN_HOSTS" > ~/.ssh/known_hosts
  script:
    - nix run github:serokell/deploy-rs -- .#edge-01
```

## Common failure modes

| Failure mode | Cause | Resolution |
| :--- | :--- | :--- |
| **`Git tree is dirty` or missing commits** | GitLab shallow clone (`GIT_DEPTH: 20`) breaks flakes reading git history or `revCount` | Set `GIT_DEPTH: "0"` in `variables:` |
| **`sandbox` error in Docker runner** | `nixos/nix` image tries to use Linux namespaces without `CAP_SYS_ADMIN` | Use `NIX_CONFIG` without `sandbox = true` on unprivileged Docker, or switch to a NixOS shell runner |
| **SQLite `database is locked` in `/nix/var/nix/db`** | Multiple jobs sharing a host `/nix/store` volume without `nix-daemon` | Never share `/nix/store` across single-user containers; use a binary cache instead |
| **Masked variable breaks `ssh-add`** | GitLab masking rejects multi-line SSH private keys | Base64-encode the key in GitLab CI variables and decode with `base64 -d \| ssh-add -` |

Even with CI runners wired to a binary cache, poorly structured derivations will still trigger full rebuilds on trivial edits. Next, see [Build Caching Strategies](04-build-caching-strategies.md) to eliminate unnecessary invalidations.
