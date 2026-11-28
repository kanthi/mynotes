---
title: Internals and currency
---

# Internals and currency

This part of the **standalone NixOS book** is organized by **topic** (normal book chapters), not by a calendar. Read linearly when building depth; skip and search when you already operate a flake host and need a reference answer.

**Prerequisites.** You should already rebuild a flake-defined NixOS host, write or heavily consume modules, pin inputs with `flake.lock`, and have at least one real service path (SSH, proxy, or data) under declarative control. Internals *last* is deliberate: evaluator and daemon vocabulary is most useful after you have scars from rebuilds, not before.

**What this part is for.** After host, layout, secrets, packaging, and fleet chapters, the remaining skill is **currency under change**: explain why eval hangs, why a type error appears only on merge, who may write the store, how releases and upgrades actually work, and how to keep an architecture honest. Capstone proof (wipe/rebuild, rollback, tests) depends on this literacy even when Capstone code lives in the next part.

---

## Learning outcomes

When you leave this part you should be able to:

1. Force evaluation intentionally, diagnose infinite recursion, and use `trace` / `tryEval` / `seq` / `deepSeq` without cargo-culting them.
2. Choose module types, merge with `mkIf` / `mkMerge` / priorities, and fail bad configs at **eval** time with assertions.
3. Explain multi-user trust, GC roots, sandbox isolation, and substituter signature policy on a live machine.
4. Measure rebuild time (eval vs substitute vs build), tune `max-jobs` / `cores` / builders, and reject “sandbox off for speed.”
5. Describe input-addressed vs content-addressed derivations and keep production hosts on default store semantics until criteria say otherwise.
6. Harden `nixosTest` / flake `checks` so waits are unit/port based, not blind `sleep`.
7. Sample the adjacent ecosystem **once**, with a keep/drop decision that protects Capstone main.
8. Steelman Guix, image-based OS families, and Ansible against *your* workloads.
9. Read official release notes into an IMPACT checklist; plan a staged upgrade with rollback gates.
10. Inject and recover lab failures into a durable playbook; freeze architecture and gaps before Capstone thrash.

---

## Chapter map

| Chapter | Theme | You can leave when… |
|---------|--------|---------------------|
| [The evaluator](01-evaluator.md) | Thunks, WHNF, cycles, trace toolkit | You can reproduce and fix three recursion shapes and force one real flake leaf safely |
| [One language, several evaluators](01b-nix-implementations-conformance.md) | CppNix, Lix, Determinate Nix, Snix, shared tests | You can name the evaluator you pin, and what a conformance `.exp` does and does not lock |
| [Module system in depth](02-module-system-deep.md) | Types, merge, priorities, assertions | One production module is typed; bad configs fail at eval |
| [Store and daemon](03-store-daemon.md) | Multi-user trust, roots, sandbox, signatures | You map live roots and annotate a sandbox build log |
| [What evaluation sends to the daemon](03b-eval-daemon-traffic.md) | Eval-time store writes, `--read-only`, eval store | You measured cold vs read-only traffic for one real attribute |
| [How Nix computes a store path](03d-store-path-computation.md) | Fingerprints, NAR hashing, ATerm, `hashDerivationModulo` | Your Python reimplementation matches `nix eval` / `nix store add` paths and `.drv` bytes |
| [Nix performance](04-nix-performance.md) | Jobs/cores, eval cost, cache, builders | Before/after timings exist with justified settings |
| [CA derivations (awareness)](05-ca-derivations.md) | IA vs CA, experimental flags | Status memo or lab experiment; Capstone stays default store |
| [nixosTest mastery](06-nixos-test-mastery.md) | Driver API, flakes, multi-node, CI | Suite inventory; sleep-only waits removed from critical path |
| [Ecosystem map](07-ecosystem-map.md) | devenv / Snowfall / nix-darwin (pick one) | `COMPARE.md` keep/drop without rewriting Capstone main |
| [Comparative landscape](08-comparative-landscape.md) | NixOS vs Guix vs images vs Ansible | Honest scorecard + essay with “when *not* NixOS” |
| [Reading release notes](09-release-notes.md) | 26.05 method, IMPACT tags, stateVersion | Annotated checklist against *your* flake |
| [Upgrade planning](10-upgrade-planning.md) | 26.05→next runbook, gates, rollback | Dry-run upgrade document with abort criteria |
| [Troubleshooting drills](11-troubleshooting.md) | Inject/recover on disposable VM | ≥2 playbook entries with diagnose/fix/prevent |
| [Architecture review](12-architecture-review.md) | Map repo → Capstone A gaps | `ARCHITECTURE.md` + prioritized `GAPS.md` |
| [Metadata normalization](13-metadata-normalization.md) | Reproducible derivation metadata | Strip host-dependent noise from derivations |
| [Alternative Nix implementations](14-alternative-evaluators-lix-tvix-snix.md) | Lix, Tvix/Snix, Determinate Nix | Architecture, daemon/store protocols, and NixOS 26.05 migration |

---

## How this part connects

```text
Language / modules (earlier parts)
        │
        ▼
  Evaluator + types     ← debug eval failures at the source
        │
        ▼
  Store / daemon / perf ← trust, isolation, time budget
        │
        ▼
  CA literacy + tests   ← experimental awareness; proof harness
        │
        ▼
  Ecosystem + compare    ← adopt tools and OS choices deliberately
        │
        ▼
  Release + upgrade     ← currency under nixpkgs cadence
        │
        ▼
  Troubleshoot + arch   ← playbooks + freeze before Capstone
        │
        ▼
  Capstone part         ← implement, prove, recover
```

| Earlier part | What you reuse here |
|--------------|---------------------|
| Concepts | Store paths, derivations, modern CLI |
| NixOS host | Rebuild modes, custom modules as consumer |
| Home & layout | Flake layout, locks, checks |
| Services & security | Secrets, firewall, proxy consumers |
| Packaging | FODs, caches, remote builders vocabulary |
| Ops & fleet | nixosTest intro, CI, GC, backups, deploy tools |

---

## Suggested study modes

| Mode | Approach |
|------|----------|
| **Linear depth** | Chapters in table order; one lab workspace per chapter under `~/lab/nixos/internals/<topic>/` |
| **Reference** | Jump via symptoms: infinite recursion → evaluator; silent option loss → module priorities; GC surprise → store/daemon |
| **Pre-Capstone sprint** | Architecture review first if your repo is chaotic; then evaluator + modules + tests; upgrade notes last if pin is already stable |
| **Ops only** | Store/daemon, performance, troubleshooting, release notes, upgrade planning |

> [!TIP]
> Prefer disposable VMs and `nixos-rebuild build` / `nix build …toplevel` over thrashing a daily driver. Console access before firewall experiments is non-negotiable.


---

## Lab workspace convention

Use topic paths (not calendar folders):

```bash
mkdir -p ~/lab/nixos/internals/{evaluator,modules,store-daemon,perf,ca,tests,ecosystem,compare,release-notes,upgrade,troubleshoot,architecture}
```

Artifacts worth keeping in git (your flake or a notes repo):

| Artifact | From |
|----------|------|
| `NOTES.md` / personal gotchas | Every chapter |
| `TYPES.md`, `PRIORITIES.md` | Modules |
| `ROOTS.md`, `TRUST.md` | Store/daemon |
| `PERF.md`, `BUILDERS.md` | Performance |
| `CA-MEMO.md` or experiment logs | CA awareness |
| `SUITE.md` | nixosTest mastery |
| `COMPARE.md` | Ecosystem |
| `SCORECARD.md`, `ESSAY.md` | Comparative landscape |
| `IMPACT.md` | Release notes |
| `UPGRADE-*.md` | Upgrade planning |
| `playbook/PL-*.md` | Troubleshooting |
| `ARCHITECTURE.md`, `GAPS.md`, `CAPSTONE-A.md` | Architecture review |

---

## Acceptance bar for the part

You do **not** need every optional experiment green. You **do** need:

- [ ] One real infinite-recursion fix documented
- [ ] One module redesigned with real types + ≥2 assertions
- [ ] Live GC-root classification and sandbox left **on**
- [ ] Before/after rebuild timing with justified `max-jobs`/`cores`
- [ ] Explicit decision: Capstone on default (input-addressed) store
- [ ] At least one flake check/`nixosTest` without blind `sleep` as the only wait
- [ ] Keep/drop decision for one ecosystem trial **without** rewriting Capstone main
- [ ] Comparative essay that includes when you would *not* choose NixOS
- [ ] `IMPACT.md` for 26.05 (or your pin) with ACTION/VERIFY items
- [ ] Upgrade runbook skeleton with rollback commands
- [ ] ≥2 playbook entries from real inject/recover drills
- [ ] Architecture + gap list ready to drive Capstone

---

## Baseline and policy

| Item | Book default |
|------|----------------|
| Nix | **2.35.x** class (2.35.3 at time of writing) — verify with `nix --version` |
| nixpkgs / NixOS | **26.05** pin in Capstone and lab hosts |
| Store semantics | Input-addressed default; CA is literacy only |
| Secrets | Paths only in modules; sops-nix primary |
| Experimental features | Enable only with revert plan on disposable builders |

> [!IMPORTANT]
> **No day-calendar framing** in this book part. Chapter order is pedagogical, not a schedule. Study pacing is yours.


---

## Common traps in this part

| Trap | Better move |
|------|-------------|
| Enabling CA on the only builder “for speed” | Memo + criteria; keep Capstone default |
| `deepSeq` everywhere to “fix” laziness | Redesign option dependencies |
| `mkForce` on every host option | Fix module defaults and boundaries |
| Tool tourism (devenv + Snowfall + darwin in one weekend) | Try **one**; score; decide |
| Upgrade Friday night with six input bumps | Branch, nixpkgs first, gates, lab first |
| Architecture doc never opened again | Link from `CAPSTONE-A.md`; gaps with acceptance tests |

---

## Next

→ **[The evaluator](01-evaluator.md)** — thunks, force, and recursion diagnostics.

When architecture and gaps are frozen, continue to **[Capstone and recovery](../09-capstone/00-index.md)**.
