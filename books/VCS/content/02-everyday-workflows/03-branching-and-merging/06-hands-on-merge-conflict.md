---
title: 'Hands-On: A Real Merge Conflict'
---

# Hands-On: Simulate a Real Merge Conflict

Reading about three-way merges is no substitute for driving a real conflict from creation through inspection, resolution, and verification. This lab builds an isolated repository in `/tmp/conflict-lab`, triggers a genuine conflict between `main` and a feature branch, inspects all three index stages, resolves the conflict cleanly, and verifies the resulting two-parent commit.

## Step 1: Initialize the Repository and Base Commit

Create a fresh directory, enable `zdiff3` locally for this repo so the common ancestor is visible, and commit an initial configuration file:

```bash
rm -rf /tmp/conflict-lab
git init /tmp/conflict-lab && cd /tmp/conflict-lab
git config merge.conflictStyle zdiff3

cat <<'EOF' > service.yaml
service: payments-api
port: 8080
timeout_ms: 1000
max_connections: 100
log_level: info
EOF

git add service.yaml
git commit -m "base: initial service configuration"
```

## Step 2: Create Diverging Edits on Two Branches

Create `feat/hardening`, change `timeout_ms` to `2500` and `log_level` to `warn`, and commit:

```bash
git switch -c feat/hardening
sed -i 's/timeout_ms: 1000/timeout_ms: 2500/' service.yaml
sed -i 's/log_level: info/log_level: warn/' service.yaml
git commit -am "feat: tighten logging and raise timeout to 2500ms"
```

Switch back to `main`, change `timeout_ms` to `5000` (overlapping with `feat/hardening`) and `port` to `8443` (non-overlapping), and commit:

```bash
git switch main
sed -i 's/port: 8080/port: 8443/' service.yaml
sed -i 's/timeout_ms: 1000/timeout_ms: 5000/' service.yaml
git commit -am "ops: switch port to 8443 and set timeout to 5000ms"
```

## Step 3: Trigger and Inspect the Conflict

Merge `feat/hardening` into `main`:

```bash
git merge feat/hardening
```

Git outputs:

```text
Auto-merging service.yaml
CONFLICT (content): Merge conflict in service.yaml
Automatic merge failed; fix conflicts and then commit the result.
```

Inspect the repository state with `git status` and `git ls-files -u`:

```bash
git status -s
git ls-files -u
```

```text
UU service.yaml
100644 7a3c9e... 1	service.yaml
100644 2d91b0... 2	service.yaml
100644 e41c8a... 3	service.yaml
```

Notice `UU` ("unmerged, both modified") and the three index stages (`1` = base, `2` = ours/`main`, `3` = theirs/`feat/hardening`).

Now view `service.yaml`:

```bash
cat service.yaml
```

```yaml
service: payments-api
port: 8443
<<<<<<< HEAD
timeout_ms: 5000
max_connections: 100
log_level: info
||||||| merged common ancestors
timeout_ms: 1000
max_connections: 100
log_level: info
=======
timeout_ms: 2500
max_connections: 100
log_level: warn
>>>>>>> feat/hardening
```

Look closely at what happened:

- `port: 8443` from `main` merged cleanly above the conflict block.
- Because `timeout_ms` and `log_level` are separated by only one unchanged line (`max_connections: 100`), Git grouped the region into one conflict block.
- The `||||||| merged common ancestors` section proves that `main` changed `timeout_ms` from `1000` to `5000`, while `feat/hardening` changed `timeout_ms` to `2500` and `log_level` from `info` to `warn`.

## Step 4: Resolve, Stage, and Verify

Suppose the production decision is to keep `main`'s `timeout_ms: 5000` and adopt `feat/hardening`'s `log_level: warn`. Write the resolved file:

```bash
cat <<'EOF' > service.yaml
service: payments-api
port: 8443
timeout_ms: 5000
max_connections: 100
log_level: warn
EOF
```

Before staging, verify no conflict markers remain with `git diff --check` (which flags leftover `<<<<<<<`, `=======`, `>>>>>>>`, and whitespace issues):

```bash
git diff --check
```

Stage the resolved file and complete the merge commit:

```bash
git add service.yaml
git commit --no-edit
```

Verify that `main` now has a two-parent merge commit and inspect the graph:

```bash
git log --oneline --graph --decorate --all
git show --stat HEAD
```

```text
*   9c1d4f2 (HEAD -> main) Merge branch 'feat/hardening'
|\  
| * 4b82e10 (feat/hardening) feat: tighten logging and raise timeout to 2500ms
* | 1a7e3d9 ops: switch port to 8443 and set timeout to 5000ms
|/  
* 8f2a0c1 base: initial service configuration
```

## Cleanup

Remove the temporary lab directory when finished:

```bash
rm -rf /tmp/conflict-lab
```
