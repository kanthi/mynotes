# Git 2.98: Incremental Connectivity Checks and the Road to 3.0

Git 2.98.0, released on 21 December 2026, carries 707 non-merge commits from 161 contributors. Two things make it worth a chapter rather than a footnote. The first is practical: an opt-in connectivity check that makes pushes and fetches into large repositories dramatically cheaper, already running in production at GitHub. The second is a signal: the version number jumped straight from the 2.56 line to 2.98 on purpose, to tell everyone that Git 3.0 — with breaking default changes — is close.

## Why the connectivity check was expensive

Before a Git server accepts a push, it verifies that every commit, tree, and blob reachable from the new branch tips either already exists in the repository or arrived in the transfer. Moving a ref to history with missing objects would corrupt the repository, so the check is not optional. The problem was its cost shape: the traditional check read the full trees of the existing edge commits, so its price scaled with the size of the repository, not with the size of the push. A one-file change pushed into a monorepo with 200,000 files paid for a walk over directories it never touched.

That is the wrong shape for a validation step. The work needed to prove a push is complete should be proportional to what the push changes.

## The incremental mode

Git 2.98 adds an alternative algorithm, selected with the new `transfer.connectivityCheck` setting, which applies to both fetches and pushes. In `incremental` mode Git visits the incoming commits from oldest to newest, compares each commit's top-level tree with its parents' trees, and descends only into entries whose object IDs differ. Because Git is content-addressed, an unchanged subdirectory costs a single comparison no matter how large it is: if the tree ID matches the parent's, everything beneath it is already known to be present. In effect, the check becomes a Merkle-tree diff over the object graph instead of a full traversal.

Three values are available:

| Value | Behaviour |
|-------|-----------|
| `full` | The traditional check. Still the default; nothing changes unless you opt in |
| `incremental` | Always use the new algorithm |
| `auto` | Incremental for up to 1,000 incoming commits, full otherwise; tune the cutoff with `auto=<n>` |

```bash
# Opt in on a server or a client that fetches into large repositories
git config transfer.connectivityCheck auto
```

The `auto` mode exists because the incremental algorithm has a known bad case: it examines each incoming commit separately, so a push carrying a very large batch of commits can make it slower than the full walk. Choosing per operation, based on batch size, gets the win for the common small push without paying for it on the rare huge one.

GitHub deployed the patches in its own Git build, in `auto` mode, before the release, and reported the results in its 2.98 highlights post: connectivity-check CPU fell by 68–98% across eleven large monorepos, median server push-handling time dropped by 1.5 to 3.3 seconds on several of them, and the 95th-percentile check time across GitHub fell from 147 ms to 58 ms. Those are vendor-reported numbers from one very large fleet, not a promise for your hardware, but the direction is not in doubt. The project's own synthetic example makes the same point at small scale: pushing a one-file change into a bare repository of 200,000 files took 68–72 ms end to end with `full` and 19–20 ms with `incremental`.

If you run a self-hosted Git server, or your CI fetches into wide monorepos, `auto` is the setting to test first. It is opt-in today, so measure on your own workload before rolling it out — especially if your pushes routinely carry thousands of commits.

## Shared object storage gets cheaper too

Three further fixes in 2.98 trim wasted work for repositories that borrow objects from another repository through `objects/info/alternates` — the mechanism behind `git clone --reference`, shared CI clones, and how large hosts store forks:

- **Object reads.** A refactor in 2.53 checked packs and loose objects one directory at a time, adding a filesystem call to most lookups whose objects lived in an alternate. Restoring packs-first order made a `git cat-file --batch-check --unordered` benchmark 1.89 times as fast (179 ms down to 95 ms).
- **Shallow fetches.** Deepening a shallow fetch no longer walks the alternate's entire history. In one reported case with a 7-million-object alternate, a connectivity check that took 227 seconds now finishes immediately.
- **Push quarantine.** A receiving server treats its own object directory as an alternate for the push quarantine; the check no longer lists every ref twice, including refs hidden with `receive.hideRefs`.

These need no configuration. If your infrastructure leans on alternates — see [Large Repositories](01-large-repositories.md) for the surrounding scaling picture — upgrading is the whole action.

## The version jump is the message

Skipping from 2.56.1 to 2.98.0 is deliberate signalling. The plan, as described in the release coverage, is one more ordinary feature release (2.99.0), then a paired release: 3.0.0 with the new major-version defaults switched on, and 2.99.1 with the same bug fixes but the old defaults, so nobody is forced across the line by a security fix. The timing is not set in stone, but it is hardening.

The default changes named so far, described as a minimum rather than a complete list, are:

- **SHA-256 as the default object ID format** for newly created repositories, replacing SHA-1.
- **`reftable` as the default reference store** for new repositories, replacing loose ref files plus `packed-refs`. This book already covers the format in the internals part; the change is that it stops being an opt-in.
- **Rust required to build Git from source**, which matters to packagers and anyone building from a tarball in a minimal environment.

None of these rewrite existing repositories, but all three can break tooling that assumes the old defaults: scripts that parse ref files directly, systems that hard-code 40-character object IDs, build pipelines without a Rust toolchain. The time to audit for those assumptions is during the 2.98–2.99 window, while both defaults are still available to test against — create test repositories with the new formats, run your tooling against them, and fix what assumes SHA-1 lengths or loose refs. That is exactly what the version jump is asking you to do.

> [!TIP]
> Treat 2.98 as the starting gun for a Git 3.0 readiness pass: enable `transfer.connectivityCheck=auto` where pushes are large, and test your tooling against SHA-256 and `reftable` repositories while the old defaults still ship.

## Sources

- GitHub's highlights post for Git 2.98 (21 December 2026), summarising the release, the connectivity-check measurements, and the 3.0 plan.
- [Git 2.98: Faster Pushes, and Git 3.0 Looms](https://siliconpost.tech/articles/git-2-98-large-repo-push-speedup/) — secondary coverage with the published benchmark figures (22 December 2026).
