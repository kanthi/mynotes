---
title: 'Custom Merge Drivers: union, a Structural JSON Driver, and mergiraf'
---

# Custom Merge Drivers: union, a Structural JSON Driver, and mergiraf

Git's default three-way merge operates line by line. For append-only logs, structured JSON/YAML configs, or source files with commutative edits (two branches adding different imports or struct fields at the same line), line-based diff3 produces unnecessary conflicts—or worse, silently duplicates entries. Custom merge drivers let you replace the per-path merge algorithm while keeping Git's commit graph, index stages, and `rerere` intact.

## How Git Selects and Runs a Merge Driver

![How Git selects and runs a custom merge driver via gitattributes, git config, and exit status](../../../images/diagram-vcs-merge-drivers.svg)

Two files control merge driver dispatch:

1. **`.gitattributes`** (committed in the repository): binds a path pattern to a driver name via `merge=<driver>`.
2. **`.git/config` or `~/.gitconfig`** (local to each clone): defines `[merge "<driver>"]` with the command template `driver = ...`.

Git intentionally separates declaration (`.gitattributes`) from execution (`git config`) as a security boundary: cloning a repository cannot execute arbitrary shell commands embedded in `.gitattributes`.

### Driver Placeholder Arguments and Exit Codes

When a three-way merge hits a path assigned `merge=<name>`, Git writes three temporary files and invokes the configured `driver` command with positional placeholders:

| Placeholder | Meaning |
| --- | --- |
| `%O` | Path to the common ancestor (base, stage 1) temporary file |
| `%A` | Path to current/`ours` (stage 2) temporary file — **driver must write the merged output here** |
| `%B` | Path to incoming/`theirs` (stage 3) temporary file |
| `%L` | Conflict marker length (typically `7`, or `merge.conflictStyle` width) |
| `%P` | Original repository-relative path of the file being merged |

Git interprets the driver's exit status as follows:

- **`0`**: Merge succeeded cleanly. Git stages the contents of `%A`.
- **`1`–`127` (non-zero)**: Merge had conflicts. Git leaves `%A` (expected to contain conflict markers) in the working tree and marks the path unmerged.
- **`>= 128` or killed by signal**: Fatal driver error; Git aborts the merge operation.

## Built-In Drivers: `text`, `binary`, and `union`

Git ships three built-in drivers that require no `git config` definition—only a `.gitattributes` entry:

```text
# .gitattributes
CHANGELOG.md    merge=union
*.lock          binary
```

- **`text`** (default): Standard line-based three-way merge.
- **`binary`**: Never attempts a text merge; always raises a conflict and leaves `ours` in the working tree.
- **`union`**: Keeps lines from both `ours` and `theirs` on conflicting hunks without inserting conflict markers.

> [!CAUTION]
> `merge=union` is safe **only** for order-independent, append-only line lists (such as `CHANGELOG.md` entries or independent `CODEOWNERS` lines). Never apply `merge=union` to JSON, YAML, Go/Python/Rust source files, or lockfiles: concatenating both sides of a conflicting block produces invalid syntax or duplicate keys with exit status `0`, hiding the error from Git.

## Writing a Structural JSON Merge Driver

Line-based diff3 flags a conflict whenever two branches add different keys at the end of the same JSON object because the trailing comma on the preceding line changes on both sides. A structural driver parses `%O`, `%A`, and `%B` as JSON dictionaries, performs a key-level three-way merge, and exits `1` only when the *same* key changed differently on both branches.

Save an executable driver script (for example, at `~/.local/bin/git-merge-json`):

```python
#!/usr/bin/env python3
"""Three-way structural JSON merge driver for top-level keys."""
import json
import sys


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    if len(sys.argv) < 4:
        sys.stderr.write("usage: git-merge-json <base> <ours> <theirs>\n")
        return 128

    base_path, ours_path, theirs_path = sys.argv[1:4]
    try:
        base = load_json(base_path)
        ours = load_json(ours_path)
        theirs = load_json(theirs_path)
    except json.JSONDecodeError:
        return 1  # Fall back to conflict if any side is invalid JSON

    if not all(isinstance(d, dict) for d in (base, ours, theirs)):
        return 1

    merged = dict(ours)
    conflict = False

    all_keys = set(base) | set(ours) | set(theirs)
    for key in sorted(all_keys):
        in_b, in_o, in_t = key in base, key in ours, key in theirs
        v_b, v_o, v_t = base.get(key), ours.get(key), theirs.get(key)

        if in_o and in_t:
            if v_o == v_t:
                merged[key] = v_o
            elif in_b and v_o == v_b:
                merged[key] = v_t  # Only theirs changed it
            elif in_b and v_t == v_b:
                merged[key] = v_o  # Only ours changed it
            else:
                conflict = True    # Both changed the same key differently
        elif in_t and not in_o:
            if in_b and v_t == v_b:
                merged.pop(key, None)  # Ours deleted it, theirs left it unchanged
            elif not in_b:
                merged[key] = v_t      # Theirs added a new key
            else:
                conflict = True        # Ours deleted, theirs modified
        elif in_o and not in_t:
            if in_b and v_o != v_b:
                conflict = True        # Theirs deleted, ours modified

    with open(ours_path, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2)
        fh.write("\n")

    return 1 if conflict else 0


if __name__ == "__main__":
    sys.exit(main())
```

Register it in Git config and `.gitattributes`:

```bash
chmod +x ~/.local/bin/git-merge-json
git config --global merge.json-struct.name "Structural JSON merge driver"
git config --global merge.json-struct.driver "git-merge-json %O %A %B"
```

```text
# .gitattributes
*.json    merge=json-struct
```

When two branches add `"timeout": 30` and `"retries": 3` at the end of `config.json`, `git merge` completes cleanly with both keys present and valid trailing commas.

## Syntax-Aware Merging with `mergiraf`

For general programming languages (Go, Rust, Python, TypeScript, Java, Nix, YAML, JSON, and more), writing a custom parser per language is impractical. **Mergiraf** is a tree-sitter-based, syntax-aware three-way merge driver that parses `%O`, `%A`, and `%B` into Concrete Syntax Trees (CSTs).

Because Mergiraf understands language grammar:

- Adding two different `import` statements on adjacent lines merges cleanly without conflict.
- Adding two different fields to a struct, class, or YAML mapping merges cleanly regardless of trailing punctuation.
- Reordering independent methods or keys does not trigger spurious conflicts.
- When two branches edit the *same* expression incompatibly, Mergiraf falls back to standard conflict markers and exits `1`.

### Configuring `mergiraf`

Register Mergiraf globally in `~/.gitconfig` and map supported extensions in `.gitattributes` (or `~/.config/git/attributes` for personal use without modifying the repository):

```ini
# ~/.gitconfig
[merge "mergiraf"]
    name = mergiraf
    driver = mergiraf merge --git %O %A %B -s %A -x %X -y %Y -p %P -l %L
```

Generate the `.gitattributes` lines for all languages supported by your installed version of Mergiraf:

```bash
mergiraf languages --gitattributes >> .gitattributes
```

> [!TIP]
> If your team has not standardized on Mergiraf in the repository's `.gitattributes`, add those rules to `~/.config/git/attributes` (`git config --global core.attributesFile ~/.config/git/attributes`) so you get syntax-aware merges locally without imposing tool requirements on teammates.

## Failure Modes and Portability Traps

- **Missing driver on a teammate's machine**: If `.gitattributes` specifies `merge=json-struct` and a collaborator has not configured `[merge "json-struct"]` in their Git config, Git does not fail—it prints no error and silently falls back to the default `text` driver. Document required drivers in `CONTRIBUTING.md` or use `mergiraf` in personal `core.attributesFile`.
- **Forgetting `recursive` / `ort` rename behavior**: Custom merge drivers receive `%O`, `%A`, `%B` *after* `ort` rename detection matches the files, which works seamlessly for renamed files. However, drivers are never invoked for `modify/delete` or `binary` conflicts.
- **Non-deterministic formatting**: If a structural driver reformats the entire file (e.g., changing 2-space indent to 4-space indent or sorting keys alphabetically), every merge produces a massive unrelated diff. Preserve existing key order or match the repository's formatter.
