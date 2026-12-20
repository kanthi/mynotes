---
title: Dependency Resolution Algorithms
---

# Dependency Resolution Algorithms

A package manager's resolver transforms a declarative user request—such as "install `nginx` and upgrade `openssl`"—into a concrete, conflict-free transaction over thousands of versioned packages. Formally, dependency resolution is a constrained optimization problem over a finite universe of package versions, and in the general case it is NP-complete. Production package managers solve it quickly in practice by combining domain-specific version comparison rules, SAT/CDCL clause learning, and multi-criteria tie-breaking.

## Formalizing the Package Universe

A repository snapshot defines a universe $U$ of package instances. Each instance $p \in U$ is uniquely identified by a tuple `(name, architecture, version)`. A system state is a subset $S \subseteq U$ of installed package instances.

Three primary constraint types govern valid states:

- **Dependencies (`Depends`, `Requires`, `Pre-Depends`)**: A package $p$ requires at least one package from a disjunctive clause $D = \{q_1, q_2, \dots, q_k\}$, where each $q_i$ satisfies a name (or virtual `Provides`) and an optional version predicate. In propositional logic, $p \implies (q_1 \lor q_2 \lor \dots \lor q_k)$.
- **Incompatibilities (`Conflicts`, `Breaks`)**: Two packages $p$ and $q$ cannot coexist in $S$. In propositional logic, $\neg p \lor \neg q$.
- **Virtual Packages (`Provides`)**: Multiple concrete packages (for example, `postfix` and `exim4`) can provide a virtual capability (`mail-transport-agent`). A dependency on the virtual name expands into a disjunction over all providers in $U$.

### Reduction from 3-SAT

Dependency resolution with `Depends` and `Conflicts` is NP-complete, proven by a direct polynomial-time reduction from 3-SAT:

1. For every Boolean variable $x_i$ in a 3-SAT formula, create two package versions $x_i^{\text{true}}$ and $x_i^{\text{false}}$ that conflict with each other ($\neg x_i^{\text{true}} \lor \neg x_i^{\text{false}}$), and a dummy package $v_i$ that depends on $(x_i^{\text{true}} \lor x_i^{\text{false}})$.
2. For every 3-literal clause $(l_a \lor l_b \lor l_c)$, create a clause package $c_j$ that depends on $(l_a \lor l_b \lor l_c)$.
3. Create a root meta-package $R$ that depends on every $v_i$ and every $c_j$.

A valid installation containing $R$ exists if and only if the 3-SAT formula is satisfiable. While real package graphs are sparse and structured, pathological combinations of virtual packages, version ranges, and multi-architecture constraints routinely trigger worst-case behavior in naive solvers.

## Version Comparison Algorithms

Before a solver can evaluate constraints like `libssl3 (>= 3.0.11-1~deb12u2)`, it must deterministically order version strings. Standard lexicographical sorting fails because `"1.10"` would sort before `"1.2"`, and pre-release tags like `"1.0~rc1"` must sort before `"1.0"`.

### EVR Structure and Debian Comparison

Most RPM and Debian-derived ecosystems decompose a version into `(epoch, upstream_version, release)`:

```text
  2 : 1.24.0~rc1 - 3ubuntu1
  ^       ^           ^
Epoch  Upstream    Release / Debian Revision
```

- **Epoch**: An unsigned integer (defaulting to `0`). A higher epoch overrides all upstream version comparisons, used to recover from upstream versioning scheme changes (such as switching from dates `20240101` to semantic versions `1.0.0`).
- **Upstream version**: Compared segment-by-segment.
- **Release**: Distribution packaging revision, compared with the same segment rules after the upstream version.

In Debian's `dpkg` algorithm (and similarly in RPM's `rpmvercmp` for `~` and `^`), each string is split into alternating runs of non-digits and digits. Non-digit runs are compared character by character with a special rule: `~` sorts before everything (including the end of a string), letters sort before non-letters, and other characters sort by ASCII value.

```python
import re


def _split_segments(s: str) -> list[str]:
    """Split a version component into alternating non-digit and digit runs."""
    return re.findall(r"\D+|\d+", s)


def _char_weight(ch: str) -> int:
    if ch == "~":
        return -1
    if ch.isalpha():
        return ord(ch)
    return ord(ch) + 256


def _cmp_non_digits(a: str, b: str) -> int:
    for i in range(max(len(a), len(b))):
        wa = _char_weight(a[i]) if i < len(a) else 0
        wb = _char_weight(b[i]) if i < len(b) else 0
        if wa != wb:
            return -1 if wa < wb else 1
    return 0


def cmp_debian_component(a: str, b: str) -> int:
    """Compare two Debian upstream or revision strings."""
    sa, sb = _split_segments(a), _split_segments(b)
    for i in range(max(len(sa), len(sb))):
        pa = sa[i] if i < len(sa) else ""
        pb = sb[i] if i < len(sb) else ""
        if pa.isdigit() or pb.isdigit():
            va = int(pa) if pa.isdigit() else 0
            vb = int(pb) if pb.isdigit() else 0
            if va != vb:
                return -1 if va < vb else 1
        else:
            res = _cmp_non_digits(pa, pb)
            if res != 0:
                return res
    return 0


if __name__ == "__main__":
    pairs = [
        ("1.0~rc1", "1.0"),
        ("1.0", "1.0+dfsg1"),
        ("1.2", "1.10"),
        ("2.0~beta2", "2.0~beta10"),
    ]
    for left, right in pairs:
        rel = { -1: "<", 0: "==", 1: ">" }[cmp_debian_component(left, right)]
        print(f"{left} {rel} {right}")
```

Running this script confirms that `1.0~rc1 < 1.0`, `1.0 < 1.0+dfsg1`, `1.2 < 1.10`, and `2.0~beta2 < 2.0~beta10`.

> [!WARNING]
> Epochs are permanent. Once an epoch is added to a package in a public repository, it can never be removed without breaking upgrades for every client that ever installed the epoched version.

## Solver Paradigms

Package managers have evolved through three distinct solver architectures as repositories grew past tens of thousands of packages.

| Paradigm | Representative Tools | Strength | Primary Weakness |
| :--- | :--- | :--- | :--- |
| Greedy / Heuristic DFS | Legacy `yum`, early `apt` | Fast on simple upgrades | Local decisions cause false conflicts or unwanted removals |
| CDCL SAT Solver | `libsolv` (`dnf`, `zypper`), APT `solver3` | Complete, finds solutions if any exist | Requires encoding optimization goals on top of SAT |
| PubGrub (Range CDCL) | `uv`, `pub`, `poetry` (modern) | Compact incompatibility proofs and clear diagnostics | Designed primarily for language ecosystems without system `Essential` state |

### Greedy and Backtracking DFS

Early resolvers picked the highest-scoring candidate for each dependency in depth-first order. Consider a diamond dependency:

![Diamond dependency conflict between incompatible libssl SONAMEs](../../images/diagram-byol-dependency-conflict.svg)

If `libbar 2.0` depends on `libssl 3.0`, while `libbar 1.5` works with `libssl 1.1`, a greedy solver that immediately locks `libbar 2.0` because it is the newest version will hit a dead end at `libssl`. Without conflict-driven backjumping, naive DFS either fails outright or thrashes across unrelated branches before discovering that `libbar 1.5` resolves the diamond.

### DPLL and CDCL SAT Solving

Modern system package managers (`dnf5`/`libsolv`, `zypper`, and APT's `solver3`) translate the package graph into Conjunctive Normal Form (CNF) and run a Conflict-Driven Clause Learning (CDCL) solver:

1. **Boolean variables**: One variable $x_p$ per `(name, arch, version)` package instance.
2. **Unit propagation**: If a clause has only one unassigned literal left and all other literals are false, that literal must be true. Propagating forced choices shrinks the search space without branching.
3. **Conflict analysis and clause learning**: When propagation reaches a contradiction ($x_p \land \neg x_p$), the solver traces the implication graph back to the root decision that caused the conflict and records a *learned clause* forbidding that combination.
4. **Non-chronological backjumping**: Instead of stepping back one level at a time, the solver jumps directly to the highest decision level involved in the learned clause.

Below is a self-contained pure-Python DPLL solver demonstrating unit propagation and backtracking on a diamond conflict:

```python
def dpll(clauses: list[list[int]], assignment: dict[int, bool]) -> dict[int, bool] | None:
    """Solve a CNF formula using unit propagation and recursive branching."""
    assignment = dict(assignment)

    # Unit propagation loop
    changed = True
    while changed:
        changed = False
        for clause in clauses:
            unassigned = []
            satisfied = False
            for lit in clause:
                var = abs(lit)
                want = lit > 0
                if var in assignment:
                    if assignment[var] == want:
                        satisfied = True
                        break
                else:
                    unassigned.append(lit)
            if satisfied:
                continue
            if not unassigned:
                return None  # Conflict
            if len(unassigned) == 1:
                lit = unassigned[0]
                assignment[abs(lit)] = lit > 0
                changed = True

    # Find first unassigned variable
    for clause in clauses:
        for lit in clause:
            var = abs(lit)
            if var not in assignment:
                for guess in (True, False):
                    result = dpll(clauses, {**assignment, var: guess})
                    if result is not None:
                        return result
                return None

    return assignment


if __name__ == "__main__":
    # Variables: 1=app, 2=libbar_2.0, 3=libbar_1.5, 4=libssl_3.0, 5=libssl_1.1
    names = {1: "app", 2: "libbar-2.0", 3: "libbar-1.5", 4: "libssl-3.0", 5: "libssl-1.1"}
    cnf = [
        [1],          # Request: install app
        [-1, 2, 3],   # app -> libbar-2.0 OR libbar-1.5
        [-1, 5],      # app -> libssl-1.1 (via libfoo)
        [-2, 4],      # libbar-2.0 -> libssl-3.0
        [-3, 5],      # libbar-1.5 -> libssl-1.1
        [-4, -5],     # Conflicts: libssl-3.0 vs libssl-1.1
        [-2, -3],     # Single version of libbar installed
    ]
    sol = dpll(cnf, {})
    selected = [names[v] for v, val in sorted(sol.items()) if val]
    print("Selected packages:", selected)
```

Executing this outputs `Selected packages: ['app', 'libbar-1.5', 'libssl-1.1']`, automatically bypassing the incompatible `libbar-2.0` branch.

### Optimization Criteria Beyond Satisfiability

A SAT solver only answers whether *some* valid state exists. For an operating system, removing the desktop environment or downgrading `glibc` to satisfy a leaf package is unacceptable. Production resolvers layer optimization criteria on top of satisfiability, commonly expressed in CUDF (Common Upgradeability Description Format) as a lexicographic tuple:

- `-removed`: Minimize the number of previously installed packages removed.
- `-notuptodate`: Minimize packages left behind their newest available candidate version.
- `-changed`: Minimize total churn (installs, removals, upgrades).
- `-new`: Minimize newly installed packages (prevents pulling unnecessary alternatives).

`libsolv` encodes preferences by ordering decision heuristics (testing `true` on preferred candidates first) and adding soft/weighted rules, while external solvers like `aspcud` (Answer Set Programming) compute provably optimal solutions under CUDF criteria.

## Dependency Cycles and Ordering

SAT solvers determine *what* must be installed, but package managers must also determine *in what order* to unpack and configure packages. Mutual dependencies between core packages (for example, `libc6` and `libgcc-s1`, or `python3` and `python3-minimal`) create directed cycles in the dependency graph.

Package managers break cycles using two mechanisms:

1. **Two-phase unpack and configure**: All packages in a cycle are unpacked onto the filesystem first, then their post-installation scripts (`postinst` or `%post`) run in topological order of remaining acyclic edges.
2. **`Pre-Depends` vs `Depends`**: `Pre-Depends` forbids unpacking a package until the target dependency is completely unpacked *and* configured. Cycles containing `Pre-Depends` edges are illegal because they cannot be broken by two-phase installation.

## Production Failure Modes

- **Solver timeouts on unsolvable multi-arch graphs**: Mixing `amd64` and `i386` packages with mismatched repository snapshots creates thousands of version-lockstep conflicts (`Multi-Arch: same` requires exact version equality across architectures). Without clause learning or iteration limits, backtracking explodes.
- **Unpinned virtual `Provides` swaps**: When a dependency targets a virtual package like `awk` or `mail-transport-agent` without preferring an already-installed provider, solver tie-breaking can swap implementations across unrelated upgrades.
- **Silent `Recommends` escalation**: Treating soft dependencies (`Recommends`) as hard clauses during initial solving causes upgrades to fail when a recommended package is temporarily uninstallable; solvers must isolate soft dependencies as low-priority preferences that can be dropped cleanly.

Related chapters: [Packaging Formats Compared](01-packaging-formats-compared.md), [Repository Structure and Metadata](02-repository-structure-and-metadata.md), and [Case Study: How Debian’s Solver Works](05-case-study-debian-solver.md).
