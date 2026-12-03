---
title: Theory
---

# Theory: History is a Query over the DAG

Git does not store a linear timeline of changes. A repository's history is a **Directed Acyclic Graph (DAG)** of immutable commit objects, where each commit points to zero or more parent commits via SHA-1 or SHA-256 object IDs. Every history inspection command—`git log`, `git rev-list`, `git shortlog`—executes a graph traversal and filtering query over this DAG.

## Three Axes of a History Query

Every `git log` invocation combines three orthogonal operations:

1. **Reachability (Graph Scope)**: Which commits are reachable from the starting reference(s) and not excluded by negation?
2. **Commit Predicates (Filtering)**: Which reachable commits match author, date, message, or diff-content criteria?
3. **Presentation & Ordering**: In what order are matching commits emitted, and which fields or diffs are rendered?

```text
  Starting Refs (e.g. HEAD, ^main)
         │
         ▼
  ┌─────────────────┐
  │  DAG Traversal  │  Walk parent pointers, apply exclusions & history simplification
  └────────┬────────┘
           │
           ▼
  ┌─────────────────┐
  │    Predicates   │  --author, --grep, --since, -S/-G, --no-merges
  └────────┬────────┘
           │
           ▼
  ┌─────────────────┐
  │    Formatter    │  --oneline, --format=..., --stat, --graph
  └─────────────────┘
```

## Reachability and Exclusion

When you run `git log` with no arguments, Git defaults to `git log HEAD`, traversing every ancestor reachable from `HEAD`. Prefixing any revision with `^` (or `--not`) excludes that commit and all of its ancestors from the traversal:

```bash
# Commits reachable from feature, excluding anything reachable from main
git log main..feature
# Equivalent explicit form:
git log feature ^main
```

This set-subtraction model is why Git can answer complex branch questions without scanning the entire repository: once a traversal hits an excluded commit, it stops walking that branch's ancestry. See [Two-dot and three-dot ranges](02-ranges-two-dot-three-dot.md) for range operators.

## History Simplification and Pathspecs

Passing a file or directory path (`git log -- path/to/file`) does **not** merely filter output after traversal. By default, Git enables **history simplification**:

- At a normal (single-parent) commit, Git includes the commit only if the specified path changed relative to its parent.
- At a **merge commit**, if the file's tree entry in the merge matches *any* parent (meaning the merge took one side's version unchanged, which Git calls `TREESAME`), Git follows **only** that parent and prunes the other parent(s) from the walk.

### Why History Simplification Hides Commits

Suppose `feature` modified `config.yaml`, and during a merge into `main`, someone resolved a conflict by keeping `main`'s version of `config.yaml` (`git checkout --ours config.yaml`). Because the merge result for `config.yaml` is `TREESAME` to `main`, default `git log -- config.yaml` walks only `main`'s parent and **hides** the discarded `feature` commits.

To defeat simplification and inspect every branch that touched the path:

```bash
git log --full-history -- config.yaml
```

Add `--simplify-merges` alongside `--full-history` to strip redundant merge commits that introduced no net change to the path while preserving all non-trivial side-branch commits.

## Traversal Ordering

Because a DAG has branches and merges rather than a single sequence, Git supports multiple linearization orders:

| Flag | Ordering Strategy | Best For |
| :--- | :--- | :--- |
| *(default)* | Reverse chronological by committer date | Quick inspection of recent activity |
| `--topo-order` | Children before parents; keeps branch lines contiguous | Reading `--graph` output cleanly |
| `--date-order` | Children before parents, preferring newer timestamps | Resolving out-of-order clock skew |
| `--author-date-order` | Children before parents, sorted by author timestamp | Rebased or cherry-picked histories |
| `--first-parent` | Follows only parent 1 at every merge commit | Auditing main-line PR/merge history |

> [!TIP]
> On repositories using a merge-based workflow (merge commits or `--no-ff` pull requests), `git log --first-parent --oneline main` shows one clean entry per merged pull request without interleaving individual feature-branch commits.

## Accelerating Queries with `commit-graph`

In repositories with hundreds of thousands of commits, walking raw zlib-compressed commit objects and computing tree diffs for `-- path` queries becomes I/O-bound. Modern Git (2.27+) stores precomputed topological generation numbers and **changed-path Bloom filters** in `.git/objects/info/commit-graph`.

Verify or generate the commit-graph cache locally:

```bash
git commit-graph write --reachable --changed-paths
```

With `--changed-paths` enabled, `git log -- <path>` skips reading tree objects for commits whose Bloom filter proves the path was not modified, turning multi-second history queries into sub-100ms operations. Most modern Git setups enable `fetch.writeCommitGraph` or `maintenance.auto` to keep this index updated automatically.
