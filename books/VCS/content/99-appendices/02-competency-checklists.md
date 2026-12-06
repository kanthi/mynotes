---
title: Git Competency Checklists
---

# Git Competency Checklists

Use these checklists to benchmark individual or team proficiency across five operational tiers. Each item pairs a concrete capability with a verifiable command or observable artifact.

## Tier 1: Foundations and Object Model

- [ ] **Inspect raw Git objects:** Use `git cat-file -t <sha>` and `git cat-file -p <sha>` to distinguish a `blob`, `tree`, `commit`, and annotated `tag`.
- [ ] **Navigate the three-tree architecture:** Explain and demonstrate how `HEAD`, the staging index (`.git/index`), and the working tree differ using `git diff` (working vs index) and `git diff --staged` (index vs `HEAD`).
- [ ] **Handle detached `HEAD` safely:** Recognize a detached `HEAD` state in `git status` and create a branch (`git switch -c <name>`) to preserve commits made there.
- [ ] **Configure identity and line endings:** Verify `user.name`, `user.email`, and `core.autocrlf` across `--system`, `--global`, and `--local` scopes with `git config --list --show-origin`.
- [ ] **Enforce ignore boundaries:** Separate shared project ignores (`.gitignore`), personal ignores (`.git/info/exclude`), and global ignores (`core.excludesFile`), and verify why an ignore rule took effect with `git check-ignore -v <path>`.

## Tier 2: Everyday Workflows and Conflict Resolution

- [ ] **Use modern porcelain commands:** Use `git switch` for branch operations and `git restore` (`--staged` and working tree) instead of overloaded `git checkout`.
- [ ] **Craft atomic commits:** Stage partial hunks with `git add -p` so unrelated changes never land in the same commit.
- [ ] **Resolve 3-way conflicts with full context:** Enable `git config --global merge.conflictStyle zdiff3` to inspect the common ancestor (`|||||||`) alongside both branch tips during conflict resolution.
- [ ] **Use range syntax accurately:** Distinguish `git log main..feature` (commits in `feature` not in `main`) from `git log main...feature` (symmetric difference) and `git diff main...feature` (changes since the merge base).
- [ ] **Clean up local branches safely:** Delete merged branches with `git branch -d` and prune stale remote-tracking refs with `git fetch --prune`.

## Tier 3: History Surgery, Archaeology, and Recovery

- [ ] **Rewrite local history cleanly:** Use `git rebase -i` with `fixup`, `squash`, `reword`, and `--autosquash` (`git commit --fixup <sha>`) before opening a pull request.
- [ ] **Recover lost commits:** Restore a branch or commit after a bad `git reset --hard` or deleted branch using `git reflog` and `git switch -c recover <sha>`.
- [ ] **Automate regression hunting:** Isolate the exact commit that broke a build or test using `git bisect start`, `git bisect good`, `git bisect bad`, and `git bisect run <script>`.
- [ ] **Trace code archaeology accurately:** Use `git log -S <string>` (pickaxe), `git log -G <regex>`, `git log -L <func>:<file>`, and `git blame -w -C -C -C` to trace logic across renames and whitespace changes.
- [ ] **Ignore bulk formatting commits:** Configure `blame.ignoreRevsFile = .git-blame-ignore-revs` so `git blame` skips automated formatter commits.
- [ ] **Run parallel checkouts:** Use `git worktree add` to review a PR or run a long test suite in a separate directory without stashing or switching branches in the primary workspace.

## Tier 4: Monorepo Scale and Supply-Chain Security

- [ ] **Sign commits and tags cryptographically:** Configure SSH commit signing (`gpg.format = ssh`, `user.signingkey`, `commit.gpgsign = true`) and verify signatures locally with `allowedSignersFile`.
- [ ] **Scale large repositories:** Configure `core.fsmonitor = true`, `core.untrackedCache = true`, and `git sparse-checkout set --cone <dirs>` to keep `git status` sub-second in monorepos.
- [ ] **Clone large histories efficiently:** Use `git clone --filter=blob:none` (treeless/blobless partial clone) in CI and ephemeral environments to avoid downloading historical binary blobs.
- [ ] **Lock down CI/CD pipelines:** Pin all GitHub Actions by full 40-character commit SHA, declare minimal `permissions:` blocks per job, and authenticate to cloud providers via OIDC instead of static secrets.
- [ ] **Prevent secret leaks:** Enforce pre-commit scanning (such as `gitleaks`) and platform push protection; know how to rotate leaked credentials before running `git filter-repo`.

## Tier 5: GitOps and Progressive Delivery

- [ ] **Validate declarative state:** Keep Argo CD `Application` manifests declarative with `automated.prune` and `automated.selfHeal`, and configure `ignoreDifferences` for controller-mutated fields.
- [ ] **Diagnose sync vs health states:** Distinguish `Synced`/`OutOfSync` (Git vs live spec) from `Healthy`/`Progressing`/`Degraded` (runtime readiness) using `argocd app get` and `argocd app diff`.
- [ ] **Operate Canary and Blue-Green Rollouts:** Inspect `Rollout`, `ReplicaSet`, and `HTTPRoute`/`VirtualService` weights with `kubectl argo rollouts get rollout <name> --watch`, and execute `promote`, `abort`, and `undo` safely.
- [ ] **Write resilient `AnalysisTemplate`s:** Author Prometheus queries guarded against division-by-zero (`clamp_min`) and missing vectors (`or vector(0)`), with calibrated `interval`, `failureLimit`, and `inconclusiveLimit`.
- [ ] **Coordinate multi-cluster releases:** Structure `ApplicationSet` `RollingSync` steps to gate regional production clusters behind canary cluster health.
