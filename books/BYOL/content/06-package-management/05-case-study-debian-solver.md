---
title: 'Case Study: How Debian’s Solver Works'
---

# Case Study: How Debian’s Solver Works

Debian's APT ecosystem manages over 60,000 source packages across multiple architectures, `Multi-Arch` variants, soft dependencies (`Recommends`), `Pin-Priority` rules, and rolling testing transitions. For nearly three decades, APT relied on a greedy heuristic resolver (`pkgDepCache` and `pkgProblemResolver`). Starting with APT 2.9/3.0 (targeting Debian 13 Trixie and Ubuntu 25.04+), APT introduced **Solver3**, a native backtracking SAT-style solver that replaces greedy local scoring with global conflict-driven search.

## The Classic APT Solver (`pkgProblemResolver`)

Before Solver3, APT split dependency resolution into two stages:

1. **Candidate selection (`pkgPolicy`)**: Each package is assigned a single *candidate version* determined by `Pin-Priority` (default `500`, `990` for `APT::Default-Release`, `100` for installed packages, `1000+` for forced downgrades) and highest EVR version.
2. **Greedy marking and local repair (`pkgProblemResolver`)**: `MarkInstall` recursively marks dependencies of requested packages. Whenever a conflict (`Conflicts`, `Breaks`) or version mismatch occurs, `pkgProblemResolver` computes a heuristic *score* for every involved package and removes or holds back the lowest-scoring package.

### Heuristic Scoring in the Classic Solver

`pkgProblemResolver` assigns integer weights to packages based on:

- `Essential: yes` and `Protected: yes` flags (highest weight, practically unremovable).
- Whether the package is already installed vs newly proposed.
- Number of reverse dependencies (`rdepends`) pointing to the package.
- Priority (`required`, `important`, `standard`, `optional`).

Because `pkgProblemResolver` only looks one or two edges away and commits to a single candidate version per package upfront, it suffers from two well-known failure modes:

- **"Kept back" upgrades**: When upgrading package `A` requires installing `B` and `B` conflicts with an older `C`, local scoring may hold `A` back rather than realizing `C` also has an upgrade that resolves the conflict.
- **Catastrophic removals**: If a user asks to install a package whose dependency conflicts with a core library, the classic solver can calculate that removing `gnome-shell` or `systemd-sysv` satisfies the local score better than rejecting the request or picking an older version of a leaf dependency.

## APT Solver3 Architecture

Solver3 (`--solver 3.0` or `-o APT::Solver=3.0`) operates directly on APT's memory-mapped `pkgCache` without serializing the universe to an external process. Instead of picking one candidate version per package upfront, Solver3 treats every `(package, version)` pair as a literal in a DPLL/CDCL-inspired search tree.

### Clause Representation and Decision Levels

Solver3 translates APT metadata into three classes of constraints:

- **Hard clauses**: `Depends`, `Pre-Depends`, `Conflicts`, and `Breaks`. Violating any hard clause triggers immediate conflict analysis.
- **Soft / Optional clauses**: `Recommends` (enabled by default unless `APT::Install-Recommends=false`), `Phased-Updates` deferrals, and non-candidate versions. Solver3 attempts to satisfy `Recommends` at a lower decision priority, dropping them cleanly if they conflict with hard requirements.
- **Optimization order**: Solver3 uses a lexicographic decision heuristic:
  1. Preserve manually installed packages and `Essential: yes` packages.
  2. Maximize `Pin-Priority` and prefer candidate versions.
  3. Minimize removals of automatically installed packages.
  4. Avoid installing unnecessary optional packages.

When a branch leads to an unsatisfiable state (for example, `libfoo 2.0` requires `libbar >= 3.0`, which conflicts with an installed `app` pinned to `libbar < 3.0`), Solver3 records the conflict reason, backjumps to the decision level that introduced `libfoo 2.0`, and tries `libfoo 1.8` or rejects the request with a structured explanation.

> [!NOTE]
> `Breaks` vs `Conflicts` matters to both solvers and `dpkg`. `Conflicts` forbids two packages from even being unpacked at the same time; `Breaks` only forbids both from being *configured* simultaneously, allowing `dpkg` to upgrade or deconfigure the broken package in place without forcing an intermediate removal.

## External Solvers via EDSP (`apt-cudf`)

For research, archive-wide QA (`britney2` testing migration and `dose3`), and pathological multi-repository pinning, APT supports the **External Dependency Solver Protocol (EDSP)**. When invoked with `--solver <name>`, APT dumps the entire `pkgCache` and user request as a stanza stream to `/usr/lib/apt/solvers/<name>`, which returns an `Install`/`Remove` diff.

```bash
# Install apt-cudf and an ASP-based solver (aspcud) on Debian/Ubuntu
sudo apt-get install apt-cudf aspcud

# Dry-run an upgrade using aspcud with CUDF optimization criteria
apt-get -s --solver aspcud \
  -o APT::Solver::aspcud::Preferences="-removed,-changed,-notuptodate,-new" \
  dist-upgrade
```

EDSP incurs a serialization cost (hundreds of milliseconds to several seconds on large caches), which is why Solver3 was written in C++ inside `libapt-pkg` rather than adopting an external CUDF solver as the default.

## Inspecting Solver Decisions in Production

When an `apt` transaction proposes unexpected removals or refuses an upgrade, inspect the policy table and trace the solver directly in simulation mode (`-s`).

### Checking Pinning and Candidate Selection

```bash
apt-cache policy openssl libssl3
```

```text
libssl3:
  Installed: 3.0.11-1~deb12u2
  Candidate: 3.0.14-1~deb12u1
  Version table:
     3.0.14-1~deb12u1 500
        500 https://deb.debian.org/debian bookworm-security/main amd64 Packages
 *** 3.0.11-1~deb12u2 100
        100 /var/lib/dpkg/status
```

If `Candidate` is lower than expected, check `/etc/apt/preferences.d/` or `Phased-Updates` (`Phased-Update-Percentage` in `apt-cache show <pkg>`).

### Tracing Classic Solver vs Solver3

Compare how the classic solver and Solver3 evaluate the same broken or complex upgrade:

```bash
# Trace classic pkgProblemResolver scoring and decisions
apt-get -s -o Debug::pkgProblemResolver=1 install <package>

# Trace Solver3 decision tree and conflict reasons
apt-get -s --solver 3.0 -o Debug::APT::Solver=3 install <package>
```

In classic solver output, look for `Investigating`, `Broken`, and `Try to Re-Instate` lines to identify which package's score forced a hold or removal:

```text
Investigating (0) libfoo2:amd64 < 1.2-1 -> 2.0-1 @ii umU Ib >
Broken libfoo2:amd64 Breaks on app-plugin:amd64 < 1.0-1 @ii mK > (< 1.5)
  Considering app-plugin:amd64 1 as a solution to libfoo2:amd64 4
  Added app-plugin:amd64 to the remove list
```

In Solver3 output, look for `Decision` and `Conflict` traces showing which clause forced a backtrack rather than silently dropping a package based on a heuristic score.

## Real-World Transition Failure Modes

- **64-bit `time_t` (`t64`) library transitions**: During Debian 13 / Ubuntu 24.04's `t64` transition, hundreds of shared library packages were renamed (`libssl3` to `libssl3t64`) with `Provides` and `Breaks` against pre-`t64` versions. Classic `pkgProblemResolver` frequently held back partial subsets or proposed removing third-party packages; Solver3's global search evaluates the renamed `Provides` + `Breaks` graph together.
- **`Multi-Arch: same` lockstep skew**: Packages marked `Multi-Arch: same` (such as `libc6:amd64` and `libc6:i386`) must stay at the exact same version. If one architecture's mirror lags behind another, `apt` cannot upgrade either architecture until both indices match.
- **Unconstrained `Recommends` chains**: Installing a CLI tool that `Recommends` a GUI helper can pull in dozens of X11/Wayland libraries. Setting `APT::Install-Recommends "false"` on minimal servers prevents bloat, while Solver3 handles `Recommends` as soft clauses that never block a valid `Depends`-only solution.

Related chapters: [Dependency Resolution Algorithms](03-dependency-resolution-algorithms.md) and [Troubleshooting: Repository and Package Manager Issues](06-troubleshooting-repository-package-managers.md).
