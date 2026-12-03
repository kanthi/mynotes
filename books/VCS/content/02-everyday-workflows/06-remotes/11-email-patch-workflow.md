---
title: 'The Email Patch Workflow: format-patch, send-email, am, and Versioned Series'
---
# The Email Patch Workflow: `format-patch`, `send-email`, `am`, and Versioned Series

While web forges dominate commercial software, major infrastructure projects—including the Linux kernel, Git itself, PostgreSQL, QEMU, and U-Boot—conduct code review over mailing lists using plain-text email patches. Email-based review decouples collaboration from any single hosting vendor, preserves full review threads in permanent public archives (such as `lore.kernel.org`), and lets maintainers apply cryptographically signed commit series offline.

![Email patch workflow showing git format-patch generating mbox patches, git send-email transmitting to a mailing list for review, iterating to v2 with git range-diff, and maintainers applying with git am --signoff](../../../images/diagram-vcs-email-patch-workflow.svg)

## Generating a patch series with `git format-patch`

`git format-patch` serializes each commit in a range into an RFC 2822 email message (mbox format) containing the author, date, commit message, `diffstat`, and unified diff.

Suppose you have three commits on `feat/nvme-timeout` branched from `origin/main`:

```bash
git format-patch \
  --output-directory patches/v1 \
  --cover-letter \
  --signoff \
  --base=auto \
  origin/main..HEAD
```

Key flags:
- `--output-directory` (`-o`): Writes `0000-cover-letter.patch`, `0001-...patch`, etc., into a clean folder instead of the repository root.
- `--cover-letter`: Generates `0000-cover-letter.patch` with a `*** SUBJECT HERE ***` and `*** BLURB HERE ***` template summarizing the series and its `diffstat`.
- `--signoff` (`-s`): Appends `Signed-off-by: Your Name <you@example.com>`, asserting the Developer Certificate of Origin (DCO).
- `--base=auto`: Records `base-commit: <oid>` in the cover letter or first patch so automated CI bots (like `patchwork` or kernel test robots) know the exact parent commit.

Always edit `0000-cover-letter.patch` before sending: replace the placeholder subject and explain *why* the series exists and how it was tested.

## Sending patches with `git send-email`

Never paste patches into a webmail client or desktop GUI mailer—word-wrapping, HTML formatting, and tab-to-space conversion corrupt unified diffs so they fail to apply. Use `git send-email`, which preserves exact whitespace and sets `In-Reply-To` / `References` headers to thread the series cleanly under the cover letter.

Configure your SMTP settings in `~/.gitconfig` (or use `msmtp` as `sendemail.smtpServer`):

```ini
[sendemail]
	smtpServer = smtp.fastmail.com
	smtpServerPort = 465
	smtpEncryption = ssl
	smtpUser = you@example.com
	confirm = auto
```

Dry-run first to inspect recipients, headers, and threading without sending anything:

```bash
git send-email \
  --dry-run \
  --to=subsystem-list@example.org \
  --cc=maintainer@example.org \
  patches/v1/*.patch
```

Once verified, drop `--dry-run` to transmit the series:

```bash
git send-email \
  --to=subsystem-list@example.org \
  --cc=maintainer@example.org \
  patches/v1/*.patch
```

> [!TIP]
> In modern 2025–2026 kernel and Git workflows, contributors increasingly pair `git` with `b4` (`b4 prep`, `b4 send`). `b4` manages series tracking branches, automatically resolves `MAINTAINERS` addresses, signs patches via `patatt` (DKIM/Ed25519), and can submit via web relay endpoints when corporate firewalls block SMTP.

## Iterating a versioned series (`v2`, `v3`) and `git range-diff`

After reviewers reply with feedback on `v1`, tag or keep your `v1` branch (`git branch v1-submitted`), amend or rebase your commits on the working branch, and generate `v2` with `--reroll-count` (`-v2`) and `--range-diff`:

```bash
git format-patch \
  -o patches/v2 \
  -v2 \
  --cover-letter \
  --signoff \
  --base=auto \
  --range-diff=v1-submitted \
  origin/main..HEAD
```

- `-v2` prefixes every subject with `[PATCH v2 0/3]`, `[PATCH v2 1/3]`, and so on.
- `--range-diff=v1-submitted` embeds a `git range-diff` directly in the cover letter, showing reviewers exactly what changed between `v1` and `v2` (modified hunks, reordered commits, or rewritten commit messages).

You can also inspect the interdiff locally at any time before generating patches:

```bash
git range-diff origin/main..v1-submitted origin/main..HEAD
```

In the `v2` cover letter, briefly summarize changes since `v1` (for example, `Changes in v2: - Switched mutex to atomic counter per review; - Added unit test for timeout wraparound`) and incorporate any `Reviewed-by:` or `Acked-by:` trailers received on unchanged patches.

## Applying patches as a maintainer with `git am`

Maintainers download an mbox thread (for example, via `b4 mbox <msgid>` or directly from `lore.kernel.org`) and apply it with `git am` (apply mailbox):

```bash
git am --signoff --3way v2-series.mbox
```

- `--signoff`: Appends the maintainer's `Signed-off-by:` trailer below the author's.
- `--3way` (`-3`): If a patch does not apply cleanly against `HEAD` because the target branch moved, Git uses the blob hashes recorded in the `index <old>..<new>` line of the patch to attempt a three-way merge instead of immediately aborting.

If `git am` stops on a conflict:

```bash
# 1. Inspect and resolve conflicted files
git status
# ... edit conflicted files ...
git add path/to/resolved.c

# 2. Continue applying the remaining patches in the series
git am --continue

# Or abort the entire series and restore the branch
git am --abort
```

> [!NOTE]
> `git am` preserves the original author, author date, and commit message, while `git apply` only modifies the working tree without creating commits. Use `git am` for commit series.

## Common failure modes

| Failure | Cause | Fix |
| :--- | :--- | :--- |
| `error: patch failed` / `corrupt patch at line N` | Patch was copied through an HTML email client or chat tool that wrapped lines or stripped trailing spaces. | Always send with `git send-email` or `b4 send`, and download raw mbox files rather than copying text from a browser. |
| Patches appear as separate unthreaded emails | Each patch was sent in a separate `git send-email` invocation without `--in-reply-to`. | Pass the entire directory (`patches/v1/*.patch`) in a single `git send-email` call with `--thread` (default). |
| `git am` stalls with `Dirty index: cannot apply patches` | Working tree or staging area has uncommitted changes. | Commit or stash local changes before running `git am`. |
| Missing `Reviewed-by` trailers in `v2` | Rebased `v2` without copying trailers reviewers sent on `v1`. | Use `b4 trailers -u` or manually add received `Reviewed-by:` lines to the commit messages before `format-patch -v2`. |

## Related chapters

- [Fetch, Pull, and Push](01-fetch-pull-push.md)
- [git bundle: sneakernet a repository over a file](08-git-bundle.md)
- [Forks vs Clones](10-forks-vs-clones.md)
