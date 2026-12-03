---
title: Secrets Management in CI
---

# Secrets Management in CI

Every file copied into `/nix/store` receives world-readable permissions (`0444` or `0555`) and is potentially uploaded to shared binary caches. Any secret referenced by `builtins.readFile`, `pkgs.writeText`, or derivation environment variables becomes part of the `.drv` file and its store outputs, leaking permanently into build logs, local stores, and remote caches. Production Nix CI pipelines enforce a strict boundary between **build-time credentials** (used by `nix` or CI runners during evaluation and cache upload) and **runtime secrets** (encrypted at rest in Git and decrypted only on target hosts).

## The Store Leak Anti-Pattern

Consider a derivation or NixOS module that embeds an API token directly:

```nix
# NEVER DO THIS: embeds the secret into /nix/store/*.drv and /nix/store/*-config.env
environment.etc."app/env".text = ''
  API_TOKEN=${builtins.readFile ./secrets/api-token.txt}
'';
```

Even if `./secrets/api-token.txt` is excluded from Git and injected by CI right before `nix build`, evaluation copies its contents into `/nix/store/<hash>-env` and records the plaintext string inside `/nix/store/<hash>.drv`. When CI pushes the system closure to Cachix, Attic, or an S3 binary cache, every developer and runner with read access to that cache can read the plaintext secret.

> [!CAUTION]
> Never pass plaintext credentials through `flake.nix` inputs, `builtins.getEnv` with `--impure`, or `writeText` calls. Once a store path is pushed to a binary cache, deleting it from Git history does not purge it from cache mirrors or downstream `/nix/store` directories.

## Build-Time Credentials Without Store Leakage

CI pipelines legitimately need credentials at build time for three operations: fetching private Git repositories or tarballs, signing store paths, and authenticating to binary caches or remote builders.

### Private Fetches via `netrc-file`

When a flake input or `fetchurl` points to a private HTTPS repository or artifact registry, configure `nix` to read credentials from an out-of-store `netrc` file rather than embedding tokens in URLs:

```bash
# In CI step (permissions must be 0600)
umask 077
cat <<EOF > "$RUNNER_TEMP/netrc"
machine github.com
login x-access-token
password ${GITHUB_TOKEN}
EOF

nix --option netrc-file "$RUNNER_TEMP/netrc" build .#private-app
```

Because `netrc-file` is read by the `nix` fetcher outside the build sandbox, the credentials never enter the `.drv` hash or the resulting store path. The fixed-output derivation hash depends only on the fetched content.

### Private Git Inputs via SSH Agent Forwarding

For `git+ssh://` flake inputs, forward an ephemeral `ssh-agent` socket rather than copying private keys into the Nix daemon's environment:

```bash
eval "$(ssh-agent -s)"
printf '%s\n' "$DEPLOY_SSH_KEY" | ssh-add -
mkdir -p ~/.ssh
ssh-keyscan -H github.com >> ~/.ssh/known_hosts

nix flake metadata
```

If the build runs via `nix-daemon` in multi-user mode, the daemon process runs as `root` and does not inherit the invoking user's `SSH_AUTH_SOCK` for `builtins.fetchGit` unless evaluation happens in the client or the daemon is configured with an explicit SSH key. In ephemeral single-user CI containers (or Determinate Nix / `nix-installer-action` setups), verify whether `nix` runs in daemon mode or local-store mode before relying on `SSH_AUTH_SOCK`.

### Binary Cache Signing Keys

Never place a binary cache private key inside a Nix expression. Sign store paths post-build using `nix store sign`, passing the key file from `$RUNNER_TEMP`:

```bash
umask 077
printf '%s\n' "$NIX_SIGNING_KEY" > "$RUNNER_TEMP/cache.key"

nix build .#packages.x86_64-linux.app --json | jq -r '.[].outputs.out' | xargs \
  nix store sign --key-file "$RUNNER_TEMP/cache.key" --recursive

nix copy --to "s3://my-nix-cache?region=us-east-1" ./result
```

## Replacing Static Tokens with OIDC Federation

Long-lived static tokens stored in CI project variables pose a high blast radius if leaked. Modern CI platforms (GitHub Actions, GitLab CI, Buildkite) issue short-lived OpenID Connect (OIDC) JWTs scoped to a specific repository, branch, and workflow run.

### GitHub Actions OIDC to AWS S3 Binary Cache

Instead of storing `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` in GitHub Secrets, configure an IAM OIDC identity provider that trusts `token.actions.githubusercontent.com` and restricts `AssumeRoleWithWebIdentity` to `repo:org/infra:ref:refs/heads/main`:

```yaml
jobs:
  build-and-push:
    runs-on: ubuntu-24.04
    permissions:
      id-token: write
      contents: read
    steps:
      - uses: actions/checkout@v4

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/nix-ci-cache-writer
          aws-region: us-east-1

      - uses: DeterminateSystems/nix-installer-action@main

      - name: Build and push to S3 cache
        run: |
          nix build .#nixosConfigurations.prod.config.system.build.toplevel
          nix copy --to "s3://org-nix-cache?region=us-east-1" ./result
```

Credentials expire automatically after the job completes, and pull requests from forks cannot assume the `main`-scoped IAM role.

## Testing `sops-nix` and `agenix` in CI

Production NixOS configurations typically manage runtime secrets with `sops-nix` or `agenix`. Both tools store **ciphertext** inside the Git repository and `/nix/store`, deferring decryption to activation or systemd `LoadCredential=` on the target host:

```nix
# Safe in /nix/store: only the encrypted YAML and target path are recorded
sops.secrets."db/password" = {
  sopsFile = ./secrets/prod.yaml;
  owner = "postgres";
};
```

Because Nix only copies `./secrets/prod.yaml` (encrypted with age/GPG) into the store, `nix build .#nixosConfigurations.prod.config.system.build.toplevel` succeeds in CI without any decryption keys present.

### Supplying Ephemeral Test Keys in `nixosTest`

When an integration test (`runNixOSTest`) actually boots the service and requires decrypted secrets, do not inject production age keys into CI. Instead, generate a dedicated test-only age keypair committed as a test fixture (or generated during test setup) and override `sops.age.keyFile` or `age.identityPaths` inside the test node:

```nix
# tests/app-with-secrets.nix
{ pkgs, ... }:
pkgs.testers.runNixOSTest {
  name = "app-secret-decryption";

  nodes.app = { config, ... }: {
    imports = [ ../modules/app.nix ];

    # Override production key path with a test-only fixture key
    sops.defaultSopsFile = ./fixtures/test-secrets.yaml;
    sops.age.keyFile = "/run/test-age.key";

    # Provision the test-only key before sops-nix activation runs
    boot.initrd.postMountCommands = ''
      cp ${./fixtures/test-age.key} /mnt-root/run/test-age.key
      chmod 0400 /mnt-root/run/test-age.key
    '';
  };

  testScript = ''
    app.wait_for_unit("app.service")
    app.succeed("test -s /run/secrets/db/password")
  '';
}
```

> [!NOTE]
> Even for test-only fixtures, keep the keypair strictly isolated from any staging or production `.sops.yaml` creation rules so the test key can never decrypt real environment secrets.

## Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Remediation |
| :--- | :--- | :--- | :--- |
| `pull_request_target` exfiltration | Fork PR triggers CI with access to cache write tokens or signing keys | Workflow uses `pull_request_target` and checks out untrusted PR `HEAD` before running `nix` | Never run `nix` on untrusted PR code with write secrets; use `pull_request` with read-only cache access |
| `netrc` ignored by `nix` | Private tarball fetch returns HTTP 401/404 in CI | `nix-daemon` ignores client `$HOME/.netrc` or file permissions are wider than `0600` | Pass `--option netrc-file "$RUNNER_TEMP/netrc"` explicitly and enforce `umask 077` |
| `ssh-agent` invisible to daemon | `fetchGit` fails with `Permission denied (publickey)` | Multi-user `nix-daemon` does not inherit user's `SSH_AUTH_SOCK` | Configure SSH keys for the daemon or use HTTPS + `netrc-file` with short-lived tokens |
| `sops-nix` activation fails in VM test | `sops-install-secrets` exits non-zero in `nixosTest` | Node lacks the age key at `sops.age.keyFile` during Stage 2 boot | Override `sops.defaultSopsFile` and `sops.age.keyFile` with dedicated test fixtures |
| Store path pushed unsigned | Downstream hosts reject cached path with `cannot add path ... because it lacks a signature` | `nix copy` ran without `nix store sign` or `secret-key-files` configured | Sign outputs with `nix store sign --key-file` before `nix copy`, or configure `secret-key-files` on the builder |
