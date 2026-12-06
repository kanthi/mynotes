---
title: 'Hands-On: Gerrit'
---

# Hands-On: Gerrit

Running a local Gerrit instance takes under two minutes with the official container image. In this lab, you will launch Gerrit 3.11 in development mode, configure SSH authentication, install the `commit-msg` hook, push a two-commit relation chain to `refs/for/main`, amend the bottom commit to produce Patch Set 2, and submit the stack via SSH.

## Prerequisites

- Docker or Podman installed and running.
- `git` (2.40+), `ssh`, `scp`, and `curl` available in your shell.
- Local ports `8080` (HTTP) and `29418` (SSH) free.

## Step 1: Launch Gerrit in Development Mode

Start a single-container Gerrit instance with `AUTH_TYPE=DEVELOPMENT_BECOME_ANY_ACCOUNT` so you can switch users and bootstrap an admin key immediately without an external LDAP or OIDC provider:

```bash
docker run -d \
  --name gerrit-lab \
  -p 8080:8080 \
  -p 29418:29418 \
  -e CANONICAL_WEB_URL=http://localhost:8080 \
  -e AUTH_TYPE=DEVELOPMENT_BECOME_ANY_ACCOUNT \
  gerritcodereview/gerrit:3.11.0-ubuntu22
```

Wait until Gerrit finishes initializing NoteDb and Lucene (typically 15–30 seconds):

```bash
until curl -s -o /dev/null -w "%{http_code}" http://localhost:8080/config/server/version | grep -q 200; do
  sleep 2
done
curl -s http://localhost:8080/config/server/version
echo ""
```

## Step 2: Bootstrap an Admin Account and SSH Key

Generate a dedicated Ed25519 keypair for the lab so your personal SSH keys stay untouched:

```bash
mkdir -p /tmp/gerrit-lab
ssh-keygen -t ed25519 -N "" -f /tmp/gerrit-lab/id_ed25519 -C "admin@example.com"
```

In development mode, Gerrit's `/login/%2F?account_id=1000000` endpoint logs you in as the default Administrator (`admin`) and issues a session cookie. Use `curl` with a cookie jar to upload the public SSH key:

```bash
curl -s -c /tmp/gerrit-lab/cookies.txt -L "http://localhost:8080/login/%2F?account_id=1000000" > /dev/null

# Extract the XSRF_TOKEN from the cookie jar
XSRF=$(awk '$6 == "XSRF_TOKEN" {print $7}' /tmp/gerrit-lab/cookies.txt)

# Upload the SSH public key for the admin account
curl -s -b /tmp/gerrit-lab/cookies.txt \
  -H "X-Gerrit-Auth: ${XSRF}" \
  -H "Content-Type: text/plain" \
  --data-binary @/tmp/gerrit-lab/id_ed25519.pub \
  http://localhost:8080/a/accounts/self/sshkeys
```

Verify SSH connectivity to Gerrit's internal SSH daemon:

```bash
ssh -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no -p 29418 admin@localhost gerrit version
```

Expected output:

```text
gerrit version 3.11.0
```

## Step 3: Create a Project and Clone It

Create a repository named `demo-service` with an initial empty commit on `main`:

```bash
ssh -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no -p 29418 admin@localhost \
  gerrit create-project demo-service --branch main --empty-commit
```

Clone the repository over SSH and configure the local `commit-msg` hook:

```bash
export GIT_SSH_COMMAND="ssh -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no"
git clone ssh://admin@localhost:29418/demo-service /tmp/gerrit-lab/demo-service
cd /tmp/gerrit-lab/demo-service

git config user.name "Administrator"
git config user.email "admin@example.com"

scp -O -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no -P 29418 \
  admin@localhost:hooks/commit-msg .git/hooks/commit-msg
chmod +x .git/hooks/commit-msg
```

> [!NOTE]
> OpenSSH 9.x defaults `scp` to the SFTP subsystem, which Gerrit's built-in SSHD does not implement. Passing `-O` forces legacy SCP protocol, or you can fetch the hook over HTTP from `http://localhost:8080/tools/hooks/commit-msg`.

## Step 4: Push a Two-Commit Relation Chain

Create two sequential commits so Gerrit links them as a dependent stack:

```bash
cat <<'EOF' > config.yaml
service: demo-service
timeout_ms: 500
EOF
git add config.yaml
git commit -m "config: add initial service defaults"

cat <<'EOF' > README.md
# Demo Service
Configured via config.yaml.
EOF
git add README.md
git commit -m "docs: document config.yaml"

git push origin HEAD:refs/for/main%topic=bootstrap
```

Gerrit prints two `http://localhost:8080/c/demo-service/+/<N>` URLs (for example, change `1` and change `2`). Inspect the generated `Change-Id` trailers:

```bash
git log -n 2 --format="%h %s%n%b"
```

## Step 5: Amend the First Commit and Rebase the Stack

Simulate reviewer feedback requesting `timeout_ms: 1000` in the first commit (`config.yaml`):

```bash
git rebase -i HEAD~2
```

If running non-interactively in a script, use `GIT_SEQUENCE_EDITOR` to mark the first commit for `edit`:

```bash
GIT_SEQUENCE_EDITOR="sed -i '1s/^pick/edit/'" git rebase -i HEAD~2
sed -i 's/timeout_ms: 500/timeout_ms: 1000/' config.yaml
git add config.yaml
git commit --amend --no-edit
git rebase --continue

git push origin HEAD:refs/for/main%topic=bootstrap
```

Both change `1` and change `2` now advance to **Patch Set 2**, while keeping their original change numbers and `Change-Id` values.

## Step 6: Approve and Submit via SSH

Query the current open changes in `demo-service` and submit the entire stack using the tip commit SHA:

```bash
TIP_SHA=$(git rev-parse HEAD)
BASE_SHA=$(git rev-parse HEAD~1)

# Vote Code-Review+2 and Verified+1 on both commits, then submit the tip
ssh -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no -p 29418 admin@localhost \
  gerrit review --code-review +2 --verified +1 "${BASE_SHA}"

ssh -i /tmp/gerrit-lab/id_ed25519 -o StrictHostKeyChecking=no -p 29418 admin@localhost \
  gerrit review --code-review +2 --verified +1 --submit "${TIP_SHA}"
```

Pull `origin/main` and inspect the landed history and NoteDb refs:

```bash
git fetch origin main
git log --oneline origin/main
git ls-remote origin 'refs/changes/*'
```

You will see both commits cleanly fast-forwarded onto `origin/main` and their NoteDb `meta` refs preserved on the remote.

## Cleanup

Stop and remove the lab container and temporary directory when finished:

```bash
docker rm -f gerrit-lab
rm -rf /tmp/gerrit-lab
```
