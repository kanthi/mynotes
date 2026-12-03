---
title: 'Hands-On: Gitea and Forgejo'
---

# Hands-On: Gitea and Forgejo

A production-ready Forgejo (or Gitea) stack requires four pieces working together cleanly: the forge process backed by PostgreSQL, a TLS-terminating reverse proxy, an isolated Actions runner, and verifiable CLI/API automation. Using Forgejo as the primary example—with notes where Gitea differs—you can stand up this entire stack locally with Docker Compose, configure an organization and repository, run a CI pipeline, and verify backup integrity.

## Prerequisites and Stack Layout

Ensure Docker Engine (24+) with Compose v2, `git`, `curl`, and `jq` are installed. Create an isolated workspace directory:

```bash
mkdir -p ~/forgejo-lab/{compose,runner-config}
cd ~/forgejo-lab/compose
```

In this layout:
- **PostgreSQL 16** stores all relational state (users, issues, PRs, tokens, Actions metadata).
- **Forgejo** runs rootless (`codeberg.org/forgejo/forgejo:10-rootless` or `gitea/gitea:1.23-rootless`), exposing HTTP on `:3000` and built-in SSH on `:2222`.
- **Forgejo Runner** (`code.forgejo.org/forgejo/runner:6`) polls the forge over the internal Docker network and executes jobs in ephemeral containers.

> [!NOTE]
> For Gitea, replace the forge image with `docker.gitea.com/gitea:1.23-rootless` and the runner image with `docker.gitea.com/gitea/act_runner:latest`. The `GITEA__*` environment variable convention works identically for both Gitea and Forgejo (`FORGEJO__*` is also supported in newer Forgejo releases).

## Provisioning the Forge with Docker Compose

Create `docker-compose.yml` in `~/forgejo-lab/compose`:

```yaml
services:
  postgres:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: forgejo
      POSTGRES_PASSWORD: lab-postgres-password
      POSTGRES_DB: forgejo
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U forgejo -d forgejo"]
      interval: 5s
      timeout: 3s
      retries: 10

  forgejo:
    image: codeberg.org/forgejo/forgejo:10-rootless
    restart: unless-stopped
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      USER_UID: "1000"
      USER_GID: "1000"
      GITEA__database__DB_TYPE: postgres
      GITEA__database__HOST: postgres:5432
      GITEA__database__NAME: forgejo
      GITEA__database__USER: forgejo
      GITEA__database__PASSWD: lab-postgres-password
      GITEA__server__DOMAIN: localhost
      GITEA__server__SSH_DOMAIN: localhost
      GITEA__server__ROOT_URL: http://localhost:3000/
      GITEA__server__SSH_PORT: "2222"
      GITEA__server__START_SSH_SERVER: "true"
      GITEA__service__DISABLE_REGISTRATION: "true"
      GITEA__actions__ENABLED: "true"
      GITEA__security__INSTALL_LOCK: "true"
    ports:
      - "3000:3000"
      - "2222:2222"
    volumes:
      - forgejo_data:/var/lib/gitea
      - forgejo_config:/etc/gitea
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:3000/api/healthz"]
      interval: 10s
      timeout: 5s
      retries: 10

volumes:
  pg_data:
  forgejo_data:
  forgejo_config:
```

Start the database and forge, then wait for `/api/healthz` to report healthy:

```bash
docker compose up -d
docker compose ps
curl -s http://localhost:3000/api/healthz | jq .
```

Expected output from `/api/healthz`:

```json
{
  "status": "pass",
  "checks": {
    "database:ping": [
      {
        "status": "pass"
      }
    ]
  }
}
```

## Bootstrapping Admin, Token, and Repository via CLI and API

Because `INSTALL_LOCK` is `true` and `DISABLE_REGISTRATION` is `true`, there is no open web signup. Create the initial administrator and an API token directly inside the container using the built-in CLI:

```bash
docker compose exec -u 1000 forgejo forgejo admin user create \
  --admin \
  --username labadmin \
  --password 'LabAdminPassword!2026' \
  --email labadmin@example.local \
  --must-change-password=false
```

Generate a personal access token with `all` scope for automation:

```bash
TOKEN=$(docker compose exec -u 1000 forgejo forgejo admin user generate-access-token \
  --username labadmin \
  --token-name cli-automation \
  --scopes all \
  --raw | tr -d '\r\n')

echo "Token length: ${#TOKEN}"
```

Create an organization (`platform`) and a repository (`service-demo`) via the REST API (which shares Gitea's `/api/v1` schema):

```bash
curl -fsS -X POST "http://localhost:3000/api/v1/orgs" \
  -H "Authorization: token ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"username":"platform","visibility":"private"}' | jq '.username'

curl -fsS -X POST "http://localhost:3000/api/v1/orgs/platform/repos" \
  -H "Authorization: token ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"name":"service-demo","private":true,"default_branch":"main","auto_init":true}' | jq '.full_name'
```

## Registering and Running an Actions Runner

Generate a runner registration token on the forge:

```bash
RUNNER_TOKEN=$(docker compose exec -u 1000 forgejo forgejo actions generate-runner-token | tr -d '\r\n')
echo "Runner token acquired: ${#RUNNER_TOKEN} chars"
```

Register and run `forgejo-runner` using Docker socket access (for local lab execution) or a DinD sidecar in production. Add the `runner` service to `docker-compose.yml` or start it with a one-shot registration followed by daemon mode:

```bash
docker run --rm \
  --network compose_default \
  -v ~/forgejo-lab/runner-config:/data \
  -w /data \
  code.forgejo.org/forgejo/runner:6 \
  forgejo-runner register \
    --no-interactive \
    --instance http://forgejo:3000 \
    --token "${RUNNER_TOKEN}" \
    --name lab-runner \
    --labels "ubuntu-latest:docker://node:20-bookworm-slim"
```

Launch the runner daemon:

```bash
docker run -d --name forgejo-lab-runner \
  --network compose_default \
  -v ~/forgejo-lab/runner-config:/data \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -w /data \
  code.forgejo.org/forgejo/runner:6 \
  forgejo-runner daemon
```

> [!CAUTION]
> Mounting `/var/run/docker.sock` gives jobs running on that runner root-equivalent access to the host Docker daemon. In production, isolate untrusted builds inside rootless Podman, a dedicated DinD container, or ephemeral VMs.

## Pushing Code and Triggering a Workflow

Clone the repository over HTTP using your token (or configure an SSH key via `/api/v1/user/keys`), add a workflow file, and push:

```bash
cd ~/forgejo-lab
git clone "http://labadmin:${TOKEN}@localhost:3000/platform/service-demo.git"
cd service-demo

mkdir -p .forgejo/workflows
cat <<'EOF' > .forgejo/workflows/ci.yml
name: CI
on: [push, pull_request]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - name: Check environment
        run: |
          uname -a
          node --version
EOF

git add .forgejo/workflows/ci.yml
git commit -m "ci: add initial verification workflow"
git push origin main
```

> [!TIP]
> Forgejo checks `.forgejo/workflows/` first and falls back to `.github/workflows/` for compatibility. Gitea checks `.gitea/workflows/` first and also falls back to `.github/workflows/`.

Verify the workflow run status via the API:

```bash
curl -fsS -H "Authorization: token ${TOKEN}" \
  "http://localhost:3000/api/v1/repos/platform/service-demo/actions/tasks" \
  | jq '.workflow_runs[0] | {id, status, conclusion, head_sha}'
```

## Running Diagnostics and Cleaning Up

Before snapshots or upgrades, run the built-in health diagnostics (`doctor`) to verify database schema consistency, repository hooks, and authorized keys:

```bash
docker compose -f ~/forgejo-lab/compose/docker-compose.yml exec -u 1000 forgejo \
  forgejo doctor check --all
```

When finished with the lab, stop and remove all containers and volumes:

```bash
docker rm -f forgejo-lab-runner
docker compose -f ~/forgejo-lab/compose/docker-compose.yml down -v
```

See [Deployment and Scaling](04-deployment-and-scaling.md) for production sizing and externalized Redis/S3 configuration, and [When Gitea or Forgejo Fits](06-when-gitea-or-forgejo-fits.md) for platform selection criteria.
