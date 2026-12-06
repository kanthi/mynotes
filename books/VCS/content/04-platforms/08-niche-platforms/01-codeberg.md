---
title: Codeberg
---

# Codeberg

Codeberg (`codeberg.org`) is a public, non-profit Git hosting platform operated by **Codeberg e.V.**, a registered non-profit association in Berlin, Germany. Powered by **Forgejo** (see [The Forgejo Fork](../04-gitea-and-forgejo/02-forgejo-fork.md)), Codeberg provides a GitHub-familiar web interface, issue tracker, package registry, and static site hosting strictly for free and open-source software (FLOSS), open hardware, and open-data projects under EU GDPR jurisdiction.

## Governance, Jurisdiction, and Legal Boundaries

Codeberg's architecture is standard Forgejo, but its differentiator is legal and organizational governance:

- **Non-profit ownership**: Codeberg e.V. is funded by member dues and donations rather than venture capital or cloud upsells. Its bylaws prohibit selling user data, injecting tracking telemetry, or monetizing hosted code for proprietary AI model training.
- **FLOSS-only Terms of Use**: Repositories hosted on `codeberg.org` must be licensed under an OSI-approved open-source license, a Creative Commons license, or a recognized open-data/hardware license. Private repositories are permitted for staging open-source releases or security embargoes, not for hosting closed-source commercial codebases.
- **GDPR-native operations**: Servers run in the European Union under German data-protection law, avoiding US CLOUD Act exposure for European contributors and public-sector projects.

> [!IMPORTANT]
> Codeberg is not a free private cloud for proprietary company repos. If your organization needs private commercial hosting with Forgejo's stack, self-host Forgejo on your own infrastructure instead.

## Platform Capabilities and CI Ecosystem

Codeberg exposes Forgejo's core feature set alongside community-operated infrastructure:

- **Git, SSH, and Web UI**: Full Git over SSH and HTTPS, pull requests, protected branches, organization teams, GPG/SSH commit signature verification, and built-in GitHub/GitLab repository migration tools.
- **Codeberg Pages**: Static site hosting served from `pages` branches or dedicated `pages` repositories at `https://<user>.codeberg.page/<repo>/`, with custom domain support via a `.domains` file and DNS `CNAME`/`TXT` verification.
- **Package Registry**: Built-in Forgejo registries for container images (OCI), Cargo, Go, npm, PyPI, Maven, and generic packages, subject to fair-use storage quotas.
- **Continuous Integration**: Codeberg supports **Woodpecker CI** (`ci.codeberg.org`, requiring separate approval for public FOSS projects) and **Forgejo Actions** (`.forgejo/workflows/*.yml`), though shared runner concurrency is intentionally rationed to prevent crypto-mining and abuse. Teams with heavy CI loads attach their own self-hosted `forgejo-runner` instances to their repositories or organizations.

## Hands-On: Migrating, Configuring Pages, and Running Actions

### Pushing and Configuring a Custom Domain on Codeberg Pages

Create a repository on `codeberg.org`, push your static site to a `pages` branch (or a repository named `pages` under your account), and bind a custom domain:

```bash
# Add Codeberg remote alongside or replacing an existing remote
git remote add codeberg ssh://git@codeberg.org/youruser/docs-site.git
git push -u codeberg main

# Create and push a minimal static site to the pages branch
git checkout --orphan pages
git reset --hard
echo "docs.example.org" > .domains
echo "<h1>Project Documentation</h1>" > index.html
git add .domains index.html
git commit -m "Publish initial Codeberg Pages site"
git push -u codeberg pages
```

Point your DNS `CNAME` record for `docs.example.org` to `youruser.codeberg.page.` (or `A`/`AAAA` records as documented by Codeberg Pages) so TLS certificates provision automatically via ACME.

### Attaching a Self-Hosted Forgejo Runner

For predictable CI throughput without waiting on shared community runners, register a self-hosted `forgejo-runner` against your Codeberg repository or organization:

```bash
# Generate a registration token in Codeberg:
# Repository/Org -> Settings -> Actions -> Runners -> Create new Runner

# Register and start the runner locally (Docker-capable host)
forgejo-runner register \
  --no-interactive \
  --instance https://codeberg.org \
  --token "<REGISTRATION_TOKEN>" \
  --name "eu-hetzner-runner-01" \
  --labels "ubuntu-latest:docker://node:22-bookworm"

forgejo-runner daemon
```

Then define `.forgejo/workflows/ci.yml`:

```yaml
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: https://code.forgejo.org/actions/checkout@v4
      - run: npm ci && npm test
```

> [!TIP]
> Reference actions by full URL (for example `https://code.forgejo.org/actions/checkout@v4`) rather than short `actions/checkout@v4` names when targeting Forgejo Actions, so workflows do not depend on implicit GitHub mirroring.

## Failure Modes and Operational Boundaries

- **Abuse-driven CI and registration friction**: Because public free CI attracts cryptominers and spam accounts, Codeberg periodically tightens CAPTCHA/verification on new accounts and restricts shared runner access. Production projects should run their own `forgejo-runner` nodes.
- **Large binary and LFS bloat**: Storing multi-gigabyte release artifacts, raw datasets, or unpruned container layers in Git or LFS quickly hits fair-use storage limits and degrades clone times. Offload large binaries to dedicated object storage or release mirrors.
- **Split-brain dual mirroring**: Mirroring `codeberg.org` and `github.com` bidirectionally without designating one forge as canonical for issues and PRs leads to diverged commit histories and lost review threads. Keep one forge as the single source of truth and configure the other as a read-only push mirror.
- **Action compatibility assumptions**: Not every GitHub Actions marketplace step works unmodified on Forgejo Actions; actions relying on GitHub-specific APIs (`GITHUB_TOKEN` permissions extensions, OIDC cloud-provider federation) may require replacement with standard shell steps.
