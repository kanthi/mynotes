---
title: Feature Flags
---

# Feature Flags and Deployment

Trunk-Based Development requires merging incomplete work into `main` daily, yet users must never see half-built features. **Feature flags** (also called feature toggles) resolve this tension by decoupling **deployment** (shipping compiled code or containers to production servers) from **release** (enabling behavior for users). Instead of hiding unfinished code in a long-lived Git branch, you ship it behind a runtime conditional check and enable it when ready.

## Deployment vs. Release

```text
Traditional branching:   [Build on branch] ──(weeks)──▶ [Merge] ──▶ [Deploy = Release]

Feature-flagged trunk:   [Merge daily to main] ──▶ [Deploy dark to prod] ──▶ [Flip flag = Release]
                                                                                  │
                                                      (Instant rollback: flip off)┘
```

Decoupling these two events changes incident response: rolling back a bad feature takes milliseconds via a flag flip instead of waiting 15 minutes for a `git revert` and CI/CD redeploy.

## Four Categories of Feature Flags

Not all flags have the same lifecycle or risk profile. Treating them identically leads to stale configuration debt.

| Category | Typical Lifetime | Dynamic? | Example Use Case |
| --- | --- | --- | --- |
| **Release Toggle** | Days to weeks | Yes (or build-time) | Hide incomplete checkout UI merged to `main` |
| **Experiment / A-B Toggle** | Weeks | Yes (per-user hash) | Route 10% of traffic to new search ranking algorithm |
| **Ops / Kill Switch** | Permanent | Yes (instant) | Disable expensive PDF export or third-party webhook during load spikes |
| **Permission / Entitlement** | Permanent | Yes (per-tenant) | Enable SSO or audit logs for Enterprise tier customers |

## Implementing Deterministic Rollouts

A naive `random() < 0.10` rollout gives the same user inconsistent behavior on every page refresh. Production flag evaluation uses **consistent hashing** on a stable key (`user_id` or `tenant_id`) combined with the flag name so a user's bucket is deterministic and independent across different flags.

```python
#!/usr/bin/env python3
"""Minimal deterministic feature-flag evaluator (zero external dependencies)."""
import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class FlagRule:
    enabled: bool
    rollout_percent: int  # 0..100
    allowlist: frozenset[str] = frozenset()


def is_enabled(flag_name: str, user_id: str, rule: FlagRule) -> bool:
    if not rule.enabled:
        return False
    if user_id in rule.allowlist:
        return True
    if rule.rollout_percent <= 0:
        return False
    if rule.rollout_percent >= 100:
        return True

    # Hash flag_name + user_id so rollouts are sticky per user and uncorrelated across flags
    digest = hashlib.sha256(f"{flag_name}:{user_id}".encode()).digest()
    bucket = int.from_bytes(digest[:4], "big") % 100
    return bucket < rule.rollout_percent


if __name__ == "__main__":
    rule = FlagRule(enabled=True, rollout_percent=20, allowlist=frozenset({"beta-tester-1"}))
    for uid in ["beta-tester-1", "user-101", "user-102", "user-103", "user-104", "user-105"]:
        print(f"{uid:14s} -> {is_enabled('new_checkout_v2', uid, rule)}")
```

In 2025–2026 production stacks, teams standardize flag evaluation behind vendor-neutral SDKs such as **OpenFeature** so application code calls a uniform `client.get_boolean_value("new_checkout_v2", default=False, context=...)` whether backed by LaunchDarkly, Flagsmith, Unleash, or a Git-synced YAML/JSON file.

> [!TIP]
> Always supply a safe **fallback default** (usually `False` for new features) in code. If the external flag service is unreachable or times out at startup, the application must degrade gracefully rather than crash.

## Managing Flag Debt in Git

Every release toggle added to code introduces a branch in execution paths. Without active cleanup, flags accumulate into dead code and untestable combinations.

1. **Set an expiration owner and date at creation**: Include metadata (`owner`, `expires_at`, `ticket`) in your flag manifest or code comment.
2. **Keep flag checks at architectural boundaries**: Wrap a single entry point (router, factory, or service facade) rather than scattering `if is_enabled(...)` across 15 helper functions.
3. **Remove the flag in a dedicated follow-up PR**: Once a release toggle has been at 100% in production for a soak period (e.g., 7 days), open a cleanup PR that deletes the flag check and the legacy code path.
4. **Automate stale-flag detection in CI**: Fail or warn in CI when a flag exceeds its `expires_at` date or is no longer referenced in the flag registry.

## Failure Modes

- **Combinatorial test blindness**: If you test only with all flags `ON` or all flags `OFF`, interactions between two concurrent release toggles (`flag_a=True, flag_b=False`) can break production. Keep active release toggles few and short-lived.
- **Missing database backward compatibility**: Turning a flag off cannot undo a destructive schema migration (`DROP COLUMN`). Use expand-and-contract migrations: deploy schema additions first, ship flagged code that writes both/reads old, flip the flag, and drop old columns only after the flag is removed.
- **Unbounded blast radius on config push**: Pushing a flag config change to 100% of users is a production change even without a Git commit. Require peer review and audit logging on flag-control-plane changes, and roll out incrementally (1% -> 10% -> 50% -> 100%).

## Related Chapters

- [GitHub Flow and Trunk-Based Development](02-github-flow-and-trunk.md) explains why feature flags are essential for short-lived branches.
- [Theory: A Workflow is a Policy on Names, Not a Git Feature](00-theory.md) covers batch-size reduction and deployment frequency.
