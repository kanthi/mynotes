---
title: 'Hands-On: Build a Tiny Project'
---

# Hands-On: Build a Tiny Project

This lab walks through the complete repository lifecycle on a real mini-project: initializing a repo, ignoring local artifacts, staging selective changes, inspecting `MM` states, amending a commit, and reverting a bad change.

## Prerequisites

Verify Git is installed and your author identity is configured before starting:

```bash
git --version
git config user.name
git config user.email
```

If either `user.name` or `user.email` prints nothing, set them first:

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

## Step 1: Initialize the Repository

Create a temporary project directory and initialize it with `main` as the initial branch:

```bash
mkdir -p /tmp/vcs-tiny-project
cd /tmp/vcs-tiny-project
git init -b main
git status -sb
```

```text
## No commits yet on main
```

## Step 2: Add `.gitignore` and Make the Initial Commit

Create a `.gitignore` file first so local environment files and Python bytecode are never accidentally staged:

```bash
cat <<'EOF' > .gitignore
__pycache__/
*.pyc
.env
*.log
EOF

git add .gitignore
git commit -m "Add initial .gitignore for Python and local env files"
```

Verify the root commit and confirm `HEAD` now resolves to a real commit:

```bash
git log --oneline
```

```text
<hash> (HEAD -> main) Add initial .gitignore for Python and local env files
```

## Step 3: Build and Commit the First Script

Write a small URL health-check script and a README:

```bash
cat <<'EOF' > check_url.py
import sys
import urllib.request

def check(url: str) -> int:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
    print(f"{target} -> {check(target)}")
EOF

cat <<'EOF' > README.md
# URL Health Check

Run `python3 check_url.py https://example.com` to print the HTTP status code.
EOF
```

Inspect status, stage both files, review the staged diff, and commit:

```bash
git status -sb
git add check_url.py README.md
git diff --staged --stat
git commit -m "Add check_url.py script and README"
```

## Step 4: Practice Selective Staging and `MM` Recovery

Create an ignored `.env` file, edit `check_url.py`, stage it, and then add a temporary debug print *after* staging:

```bash
echo "API_TOKEN=local-dev-secret" > .env

cat <<'EOF' > check_url.py
import sys
import urllib.request

def check(url: str, timeout: int = 5) -> int:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
    print(f"{target} -> {check(target)}")
EOF

git add check_url.py

# Now simulate adding a temporary debug line after staging
sed -i 's/return resp.status/print("DEBUG:", resp.headers)\n        return resp.status/' check_url.py
git status -sb
```

```text
## main
MM check_url.py
```

Notice two things:
1. `.env` does not appear at all because `.gitignore` excludes it.
2. `check_url.py` shows `MM`: the clean `timeout` parameter is staged, while the `DEBUG` line is only in the Working Tree.

Compare both layers explicitly:

```bash
git diff --staged   # Shows only the clean timeout parameter
git diff            # Shows only the temporary DEBUG print
```

Discard the unstaged debug line without touching the staged change, then commit:

```bash
git restore check_url.py
git status -sb
git commit -m "Parameterize request timeout in check()"
```

## Step 5: Amend a Message and Revert a Bad Commit

First, practice fixing a typo in the most recent commit message (before pushing):

```bash
git commit --amend -m "Allow configurable timeout in check()"
```

Next, simulate committing a broken change and rolling it back safely with `git revert`:

```bash
echo "BROKEN_SYNTAX" >> check_url.py
git add check_url.py
git commit -m "Experimental broken edit"

git revert --no-edit HEAD
```

## Verification Checklist

Confirm the repository is clean, history is linear and readable, and `.env` was never tracked:

```bash
git status
git log --oneline --graph --stat
git ls-files
```

Expected `git ls-files` output:

```text
.gitignore
README.md
check_url.py
```

Clean up the temporary directory when finished:

```bash
cd ~
rm -rf /tmp/vcs-tiny-project
```
