---
title: 'Hands-On: Ignore and LFS'
---

# Hands-On: Ignore and LFS

This lab walks through configuring `.gitignore`, `.gitattributes`, `export-ignore`, and Git LFS in a self-contained local repository—including inspecting raw LFS pointers and recovering from an accidental non-LFS binary commit.

## Prerequisites

Verify that both `git` and `git-lfs` are installed:

```bash
git --version
git lfs version
```

## Step 1: Initialize a Local Repo with a Bare Remote

Create a workspace with a bare remote so you can test `git push`, `git lfs push`, and fresh clones locally without network access:

```bash
mkdir -p /tmp/vcs-lab-lfs && cd /tmp/vcs-lab-lfs
git init --bare remote.git
git clone remote.git work
cd work
git config user.name "Lab Engineer"
git config user.email "lab@example.com"
```

## Step 2: Configure `.gitignore` and `.gitattributes`

Create `.gitignore` for build outputs and local secrets, and `.gitattributes` for line endings and `export-ignore`:

```bash
cat <<'EOF' > .gitignore
build/
*.log
.env
.env.*
!.env.example
EOF

cat <<'EOF' > .gitattributes
* text=auto eol=lf
*.sh text eol=lf
*.bat text eol=crlf

.gitignore export-ignore
.gitattributes export-ignore
tests/ export-ignore
EOF
```

Create a sample layout, including an ignored file, a tracked script, and a test directory excluded from archives:

```bash
mkdir -p build tests scripts
echo "SECRET=123" > .env
echo "SECRET=changeme" > .env.example
echo "artifact" > build/app.bin
printf '#!/usr/bin/env bash\necho ok\n' > scripts/run.sh
echo "unit test" > tests/run_test.sh
```

Verify that Git ignores `.env` and `build/app.bin` while tracking `.env.example`:

```bash
git status --short --ignored
```

```text
?? .env.example
?? .gitattributes
?? .gitignore
?? scripts/
?? tests/
!! .env
!! build/
```

Commit the baseline configuration:

```bash
git add .gitignore .gitattributes .env.example scripts/ tests/
git commit -m "chore: add baseline ignore, attributes, and scripts"
```

## Step 3: Verify `git check-attr` and `git archive`

Check how Git resolves attributes on `scripts/run.sh` and `tests/run_test.sh`:

```bash
git check-attr --all -- scripts/run.sh tests/run_test.sh
```

Generate a release tarball and verify that `.gitignore`, `.gitattributes`, and `tests/` are omitted while `scripts/run.sh` and `.env.example` are included:

```bash
git archive --format=tar HEAD | tar -tf - | sort
```

```text
.env.example
scripts/
scripts/run.sh
```

## Step 4: Configure Git LFS and Inspect the Pointer

Enable LFS filters locally and track `*.bin` files:

```bash
git lfs install --local
git lfs track "*.bin"
```

Inspect `.gitattributes` to see the appended LFS rule:

```bash
tail -n 3 .gitattributes
```

```gitattributes
*.bin filter=lfs diff=lfs merge=lfs -text
```

Stage `.gitattributes` first, then generate a 2 MB binary file in `assets/weights.bin` and commit both:

```bash
mkdir -p assets
dd if=/dev/urandom of=assets/weights.bin bs=1M count=2 status=none
git add .gitattributes assets/weights.bin
git commit -m "feat: add binary weights tracked by Git LFS"
```

Verify that Git stores a ~130-byte pointer in the commit object rather than the 2 MB payload:

```bash
git show HEAD:assets/weights.bin
```

```text
version https://git-lfs.github.com/spec/v1
oid sha256:<64-hex-characters>
size 2097152
```

Confirm LFS tracks the file and check its local cache status:

```bash
git lfs ls-files --size
```

```text
<short-oid> * assets/weights.bin (2.1 MB)
```

Push to the bare remote and observe that Git LFS transfers the binary object alongside the Git push:

```bash
git push -u origin HEAD
```

## Step 5: Test Skipped-Smudge Clones

Simulate a CI job that clones without downloading LFS payloads:

```bash
cd /tmp/vcs-lab-lfs
GIT_LFS_SKIP_SMUDGE=1 git clone remote.git ci-check
cd ci-check
wc -c assets/weights.bin
```

Notice `assets/weights.bin` is only ~130 bytes (the pointer). Now pull the actual LFS object on demand:

```bash
git lfs pull
wc -c assets/weights.bin
```

`wc -c assets/weights.bin` now reports `2097152`.

## Step 6: Recover from an Un-tracked Binary Commit

In `/tmp/vcs-lab-lfs/work`, simulate committing a large `.dat` file *without* an LFS rule in `.gitattributes`:

```bash
cd /tmp/vcs-lab-lfs/work
dd if=/dev/urandom of=assets/dataset.dat bs=1M count=2 status=none
git add assets/dataset.dat
git commit -m "oops: commit dataset.dat directly to Git"
```

Confirm that `dataset.dat` is **not** in LFS:

```bash
git lfs ls-files
```

Notice `assets/dataset.dat` is missing from the output. Before pushing, rewrite the unpushed local commit into LFS using `git lfs migrate import`:

```bash
git lfs migrate import --include="*.dat" --include-ref=HEAD
```

Verify that `assets/dataset.dat` is now stored as an LFS pointer in `HEAD` and listed by `git lfs ls-files`:

```bash
git lfs ls-files --size
git show HEAD:assets/dataset.dat
```

Clean up the temporary lab directory when finished:

```bash
rm -rf /tmp/vcs-lab-lfs
```
