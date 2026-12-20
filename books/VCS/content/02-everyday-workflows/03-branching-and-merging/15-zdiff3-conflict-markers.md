# Reading `diff3` and `zdiff3` Conflict Markers

Git's default `merge` conflict style only shows **two** versions of a conflicting region: yours (`HEAD`) and theirs (the incoming branch). Without seeing what the lines looked like *before* either branch changed them, it is impossible to tell whether you added a line, they deleted it, or both sides edited the same line differently. Enabling `diff3` or `zdiff3` puts the **common merge base** right between them.

![Comparison of two-way merge, diff3, and zdiff3 conflict markers](../../../images/diagram-vcs-zdiff3-conflict-anatomy.svg)

## Enable `zdiff3` globally

```bash
git config --global merge.conflictStyle zdiff3
```

`zdiff3` (available since Git 2.35) works identically to `diff3` except it **moves identical prefix and suffix lines outside the conflict markers**, shrinking noisy hunks down to only the lines that actually differ.

## Worked comparison

Suppose the original file at the merge base had:

```python
def connect(host):
    retries = 3
    timeout = 10
    return dial(host, retries=retries, timeout=timeout)
```

Your branch changed `timeout` to `30`, while `feature` changed `timeout` to `60`.

### Default 2-way `merge` markers

```text
<<<<<<< HEAD
    retries = 3
    timeout = 30
    return dial(host, retries=retries, timeout=timeout)
||||||| (not shown in 2-way!)
=======
    retries = 3
    timeout = 60
    return dial(host, retries=retries, timeout=timeout)
>>>>>>> feature
```

### `zdiff3` markers

```text
    retries = 3
<<<<<<< HEAD
    timeout = 30
||||||| merged common ancestors
    timeout = 10
=======
    timeout = 60
>>>>>>> feature
    return dial(host, retries=retries, timeout=timeout)
```

With `zdiff3`:

- `retries = 3` and `return dial(...)` were identical across all three versions, so Git hoisted them cleanly outside the markers.
- The middle `|||||||` block immediately reveals the original value was `10`—both branches intentionally raised it (`30` vs. `60`).

> [!TIP]
> You can override the style for a single merge without touching global config:
> `git -c merge.conflictStyle=zdiff3 merge feature`

## Decoding all four deletion/edit cases

| `HEAD` (ours) | `base` (`\|\|\|\|\|\|\|`) | `feature` (theirs) | What actually happened |
| :--- | :--- | :--- | :--- |
| `val = A` | `val = A` | *(empty)* | They deleted `val = A` while you touched nearby lines |
| *(empty)* | `val = A` | `val = B` | You deleted it; they modified it |
| `val = B` | `val = A` | `val = C` | Both sides modified the same line differently |
| `val = B` | *(empty)* | `val = C` | Both sides independently inserted different lines at the same spot |

## Combining `zdiff3` with `rerere` and `git diff`

While resolving conflicts during a merge or rebase, two commands pair especially well with `zdiff3`:

```bash
# Inspect only files that still have unresolved conflict markers
git diff --check

# View conflicts with extra surrounding context from the index
git diff --cc
```

Once a conflict is resolved and committed, having `rerere.enabled = true` lets Git remember that exact resolution and replay it automatically if you re-run the rebase or merge later.

## Pitfalls

- **Never leave `|||||||` markers behind:** Some editors highlight `<<<<<<<` and `>>>>>>>` but forget `|||||||`. Always run `git diff --check` (or stage via `git add -p` / inspect in `git status`) before finishing.
- **Rebase flips `ours` and `theirs`:** During `git rebase main`, `HEAD` (`ours`) is the **target branch (`main`)**, while `theirs` is the commit from your feature branch being replayed! Reading the `|||||||` base block helps prevent accidentally discarding your own commit.

## Related chapters

- [Merge conflicts](04-merge-conflicts.md) — fundamentals of resolving conflicts
- [Reusing recorded resolutions (`rerere`)](11-rerere.md) — automating repeated conflict fixes
- [Recommended modern `~/.gitconfig` baseline](../../01-git-foundations/02-install-and-config/08-recommended-git-config.md) — enabling `zdiff3` alongside `histogram` diff
