---
title: The Directed Acyclic Graph
---

# The Directed Acyclic Graph

Every commit in Git is a node in a **Directed Acyclic Graph (DAG)**. Edges point backward from child commits to their parent commits, encoding the causal lineage of a repository.

![Git commit DAG showing immutable parent pointers and movable branch refs](../../../images/diagram-vcs-commit-dag.svg)

## Graph Anatomy: Nodes and Parent Edges

A commit node contains a pointer to a root `tree` snapshot and **zero or more `parent` pointers**:

- **Root commit (0 parents):** The initial commit of a repository (or an orphan branch created with `git switch --orphan`).
- **Linear commit (1 parent):** Standard development progress. Each commit extends the chain by one node.
- **Merge commit (2+ parents):** Joins two or more divergent lines of history. The first parent (`^1`) is the branch you were on when merging; the second parent (`^2`) is the merged branch. Octopus merges record three or more parents.

Because a commit's cryptographic hash is computed over its `tree`, `author`, `committer`, message, and **exact list of parent hashes**, a commit cannot reference itself or any descendant. Cycles are mathematically impossible under collision-resistant hashing—guaranteeing the graph remains acyclic.

## Reachability and Graph Traversal

Branch names and tags are entry points into the DAG. A commit is **reachable** if you can walk parent pointers from at least one reference (or reflog entry) to reach it.

```bash
# Initialize a repo with linear and merged history
mkdir -p /tmp/dag-demo && cd /tmp/dag-demo
git init -b main
echo "v1" > app.txt && git add app.txt && git commit -m "root"
echo "v2" >> app.txt && git commit -am "main-1"

git switch -c feat
echo "feat" > feat.txt && git add feat.txt && git commit -m "feat-1"

git switch main
echo "v3" >> app.txt && git commit -am "main-2"
git merge --no-ff feat -m "merge feat"

# Print ASCII DAG with parent hashes
git log --graph --oneline --parents --all
```

```text
*   9f3a1c2 e18b4d0 4a7c210 (HEAD -> main) merge feat
|\
| * 4a7c210 e18b4d0 (feat) feat-1
* | 7b2d901 e18b4d0 main-2
|/
* e18b4d0 root
```

Notice how `git rev-list` traverses the DAG:

- `git log --topo-order` groups commits on the same branch together, ensuring parents never appear before children.
- `git log --first-parent main` follows only parent #1 at merge commits, giving a clean summary of PRs/merges landed on `main` without individual feature-branch commits.

## Scaling Graph Queries with `commit-graph`

In repositories with hundreds of thousands of commits, parsing individual commit objects from packfiles to compute merge bases or `git log --graph` becomes CPU-bound. Modern Git maintains a serialized binary index at `.git/objects/info/commit-graph` containing pre-parsed parent edges, timestamps, **topological generation numbers**, and changed-path Bloom filters:

```bash
git commit-graph write --reachable --changed-paths
git commit-graph verify
```

Generation numbers allow Git to prove in $O(1)$ that commit $A$ cannot be an ancestor of commit $B$ whenever $\text{gen}(A) \ge \text{gen}(B)$, pruning vast sections of the graph during `git merge-base` or `git log <path>`.

## Failure Modes in the Commit DAG

> [!WARNING]
> **Failure mode — Clock skew corrupting `--date-order`:** `git log` defaults to reverse chronological ordering (`committerdate`). If a developer's machine clock or CI container clock is wrong, commits appear out of causal order. Always use `--topo-order` when debugging parent-child relationships.

> [!CAUTION]
> **Failure mode — Shallow clone grafts:** Cloning with `--depth 1` creates a `.git/shallow` file that strips parent pointers from the boundary commit. Operations that require walking history—such as `git merge-base`, `git describe`, or `git push` onto divergent remotes—can fail or compute wrong merge bases until unshallowed (`git fetch --unshallow`).

> [!NOTE]
> **Criss-cross merges:** When two branches merge from each other repeatedly without a single unique lowest common ancestor, multiple valid merge bases exist. Git's default `ort` merge strategy (default since Git 2.34, replacing `recursive`) synthesizes a virtual merge base recursively to resolve this cleanly.

Next, see how edits flow from disk into the DAG in [The Three-Tree Model](03-three-tree-model.md).
