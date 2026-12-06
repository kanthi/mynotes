---
title: 'Hands-On: GitLab'
---

# Hands-On: GitLab

This lab deploys a self-contained GitLab Community Edition instance and a Docker-based GitLab Runner using Docker Compose, registers the runner using the modern authentication-token workflow (`glrt-`), executes a DAG-based `.gitlab-ci.yml` pipeline, and drives a Merge Request from the terminal with `glab`.

## Local Lab Setup with Docker Compose

Allocate at least **8 GiB of RAM** to Docker before starting GitLab. The `GITLAB_OMNIBUS_CONFIG` block below disables bundled Prometheus/Alertmanager exporters to keep memory usage reasonable on a workstation while preserving Git, Rails, Workhorse, Gitaly, and the Container Registry.

Create a working directory and write `compose.yaml`:

```yaml
services:
  gitlab:
    image: gitlab/gitlab-ce:17.11.0-ce.0
    container_name: gitlab-lab
    hostname: gitlab.local
    restart: unless-stopped
    ports:
      - "8080:80"
      - "2222:22"
    environment:
      GITLAB_OMNIBUS_CONFIG: |
        external_url 'http://gitlab.local:8080'
        gitlab_rails['gitlab_shell_ssh_port'] = 2222
        puma['worker_processes'] = 2
        sidekiq['concurrency'] = 10
        prometheus_monitoring['enable'] = false
    volumes:
      - gitlab_config:/etc/gitlab
      - gitlab_logs:/var/log/gitlab
      - gitlab_data:/var/opt/gitlab
    shm_size: "256m"
    networks:
      - gitlab_net

  runner:
    image: gitlab/gitlab-runner:v17.11.0
    container_name: gitlab-runner-lab
    restart: unless-stopped
    depends_on:
      - gitlab
    volumes:
      - runner_config:/etc/gitlab-runner
      - /var/run/docker.sock:/var/run/docker.sock
    networks:
      - gitlab_net

volumes:
  gitlab_config:
  gitlab_logs:
  gitlab_data:
  runner_config:

networks:
  gitlab_net:
    name: gitlab_net
```

Start the stack and wait for Omnibus initialization (2–4 minutes on first boot):

```bash
docker compose up -d
docker compose logs -f gitlab
```

Once `gitlab-ctl status` reports all services `run`, retrieve the auto-generated `root` password:

```bash
docker exec gitlab-lab grep 'Password:' /etc/gitlab/initial_root_password
```

Add `127.0.0.1 gitlab.local` to `/etc/hosts` so both your browser and the `runner` container resolve `gitlab.local` consistently (inside `gitlab_net`, add a network alias or use `--add-host` if needed; Docker Compose resolves service names, so `http://gitlab:8080` or `external_url` alignment matters—see Troubleshooting below).

## Bootstrapping and Registering a Runner

1. Open `http://gitlab.local:8080`, sign in as `root`, and create a new blank project named `demo-service` under your user or a new group.
2. In the project sidebar, navigate to **Settings -> CI/CD -> Runners -> New project runner**.
3. Add a tag (for example `docker-lab`) or check **Run untagged jobs**, then click **Create runner**.
4. GitLab displays a **runner authentication token** prefixed with `glrt-`.

> [!NOTE]
> Legacy `--registration-token` workflows are deprecated and removed in GitLab 18.0+. Always create runners in the UI or via the `/api/v4/user/runners` API to obtain a `glrt-` authentication token.

Register the runner non-interactively against the internal Docker network URL and set `network_mode = "gitlab_net"` so ephemeral job containers can reach `gitlab.local`:

```bash
export RUNNER_TOKEN="glrt-REPLACE_WITH_YOUR_TOKEN"

docker exec gitlab-runner-lab gitlab-runner register \
  --non-interactive \
  --url "http://gitlab.local:8080" \
  --token "${RUNNER_TOKEN}" \
  --executor "docker" \
  --docker-image "alpine:3.21" \
  --docker-network-mode "gitlab_net" \
  --description "local-docker-runner"
```

Verify the runner is online:

```bash
docker exec gitlab-runner-lab gitlab-runner list
```

## Writing a DAG-Based .gitlab-ci.yml

Clone the `demo-service` repository locally and add a minimal Go or shell-tested project along with a production-style `.gitlab-ci.yml` using `workflow: rules:`, `needs:`, `cache:`, and `artifacts:`:

```bash
git clone http://gitlab.local:8080/root/demo-service.git
cd demo-service
git checkout -b feat/ci-pipeline
```

Create `.gitlab-ci.yml`:

```yaml
workflow:
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

stages:
  - lint
  - build
  - test

default:
  image: alpine:3.21
  interruptible: true

lint:shell:
  stage: lint
  script:
    - echo "Linting repository files..."
    - test -f README.md

build:artifact:
  stage: build
  needs: []
  script:
    - mkdir -p dist
    - printf 'build=%s\ncommit=%s\n' "$CI_PIPELINE_ID" "$CI_COMMIT_SHORT_SHA" > dist/manifest.txt
  artifacts:
    paths:
      - dist/manifest.txt
    expire_in: 1 day

test:verify:
  stage: test
  needs:
    - job: build:artifact
      artifacts: true
  script:
    - grep -q "$CI_COMMIT_SHORT_SHA" dist/manifest.txt
    - echo "Verified artifact manifest."
```

Notice `needs: []` on `build:artifact`: it starts immediately in parallel with `lint:shell` instead of waiting for the `lint` stage to finish, while `test:verify` downloads only `build:artifact`'s output.

Commit and push the branch:

```bash
git add .gitlab-ci.yml
git commit -m "ci: add DAG pipeline with artifact verification"
git push -u origin feat/ci-pipeline
```

## Automating Merge Requests with glab

Install the official GitLab CLI (`glab`), authenticate against your local instance, and manage the Merge Request without leaving the terminal:

```bash
# Authenticate glab to the local HTTP lab instance
glab auth login --hostname gitlab.local:8080 --stdin < <(echo "YOUR_PAT_TOKEN")

# Create a Merge Request from the current branch
GITLAB_HOST=http://gitlab.local:8080 glab mr create \
  --title "Add DAG CI pipeline" \
  --description "Adds lint, build, and artifact verification jobs." \
  --remove-source-branch \
  --yes

# Watch the running pipeline until completion
GITLAB_HOST=http://gitlab.local:8080 glab ci status --live

# Merge once the pipeline passes
GITLAB_HOST=http://gitlab.local:8080 glab mr merge --when-pipeline-succeeds
```

## Verification and Troubleshooting

Run Omnibus health checks inside the container whenever services behave unexpectedly:

```bash
# Verify all internal Omnibus processes (puma, sidekiq, gitaly, postgresql, redis, workhorse)
docker exec gitlab-lab gitlab-ctl status

# Run deep integration checks (DB schema, Git hooks, Gitaly connectivity, Sidekiq)
docker exec gitlab-lab gitlab-rake gitlab:check SANITIZE=true
```

### Common Lab Pitfalls

1. **Runner cannot resolve `gitlab.local`:** Ensure `gitlab.local` is added as a network alias on the `gitlab` service in `compose.yaml` (`networks: gitlab_net: aliases: [gitlab.local]`) and that `external_url` matches the port exposed inside the container (`8080` if you set `http://gitlab.local:8080` in `GITLAB_OMNIBUS_CONFIG`, or use `nginx['listen_port'] = 80` with `http://gitlab.local` and port-forward `8080:80`).
2. **Container exits with OOM (Exit 137):** Reduce `puma['worker_processes']` to `2` and `sidekiq['concurrency']` to `5`, or increase Docker Desktop / VM memory to at least 8 GiB.
3. **Duplicate pipelines on MR push:** Always include `workflow: rules:` so GitLab runs either a branch pipeline or a merge request pipeline—never both simultaneously on the same commit.
