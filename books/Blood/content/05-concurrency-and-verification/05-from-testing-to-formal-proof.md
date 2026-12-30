# From Testing to Formal Proof (Blood & Lean 4)

Every verification technique answers a different question. Example tests check specific cases you remembered to write. Property tests probe thousands of generated inputs. Model checking explores every reachable state up to a bound. **Formal proof**—using a theorem prover such as **Lean 4**—establishes that a mathematical invariant holds for *all* valid sizes and *all* finite histories, with zero size bound.

## The Verification Ladder

| Level | Tool | What It Guarantees | Main Limitation |
| :--- | :--- | :--- | :--- |
| 1. Unit tests | `test "..." { assert ... }` | Known scenarios and regressions pass | Only checks cases you thought of |
| 2. Property tests | `std.Tape` + shrinking | Invariant holds across seeded random traces | Probabilistic; can miss narrow corner states |
| 3. Bounded model checking | `pkg/verify` (`explore`) | Every reachable state up to a bound satisfies invariants | State-space explosion on large capacities |
| 4. Formal inductive proof | Lean 4 (`theorem ...`) | Invariant holds for *every* capacity $C \in \mathbb{N}$ and *every* finite trace | Proves the abstract model, not the compiled binary |

## Step 1: Testing the Executable Rule in Blood

Consider a warehouse bay counter with capacity `cap` and current occupancy `used`. Two actions can occur: `Store` (adds 1 if `used < cap`) and `Remove` (subtracts 1, clamping at 0).

```blood
enum BayAction {
    Store,
    Remove,
}

fn step_bay(cap: u64, used: u64, action: BayAction) -> u64 {
    match action {
        .Store => if used < cap { used + 1 } else { used },
        .Remove => if used > 0 { used - 1 } else { 0 },
    }
}

test "bay occupancy never exceeds capacity" (seed: u64, mut random: std.Tape) {
    let cap = random.pick(50)
    let mut used: u64 = 0
    for _ in 0..random.pick(40) {
        used = step_bay(cap, used, random.draw<BayAction>())
        assert used <= cap
    }
}
```

`blood test` checks this invariant across seeded random sequences and shrinks any violation to a minimal counterexample. With `pkg/verify`, you can exhaustively prove all transitions for `cap = 4` or `cap = 10`.

## Step 2: Proving the Model for All Capacities in Lean 4

What if `cap` is `1_000_000` and the trace has `10_000` actions? Exhaustive BFS cannot enumerate every state, so we translate the transition rule into **Lean 4** and prove it once by structural induction:

```lean
-- Lean 4 (no external packages required)
inductive BayAction where
  | store
  | remove

def stepBay (cap used : Nat) (a : BayAction) : Nat :=
  match a with
  | .store  => if used < cap then used + 1 else used
  | .remove => used - 1   -- Nat subtraction saturates at 0

theorem stepBay_safe (cap used : Nat) (a : BayAction)
    (h : used ≤ cap) : stepBay cap used a ≤ cap := by
  cases a with
  | store =>
    simp [stepBay]
    split <;> omega
  | remove =>
    simp [stepBay]
    omega

def runBay (cap used : Nat) : List BayAction → Nat
  | [] => used
  | a :: rest => runBay cap (stepBay cap used a) rest

theorem runBay_safe (cap used : Nat) (actions : List BayAction)
    (h : used ≤ cap) : runBay cap used actions ≤ cap := by
  induction actions generalizing used with
  | nil => exact h
  | cons a rest ih => exact ih _ (stepBay_safe cap used a h)
```

Why this proof works for *any* capacity and *any* trace length:

1. **One-step lemma (`stepBay_safe`):** If `used ≤ cap` before a single action, `used ≤ cap` still holds afterward (`omega` discharges the linear arithmetic).
2. **Base case (`[]`):** With zero actions, the initial assumption `used ≤ cap` holds immediately.
3. **Inductive step (`a :: rest`):** Apply `stepBay_safe` to the first action, then apply the induction hypothesis to the remaining list from the new state. Because every prefix of a finite list is itself a finite list, the invariant holds at every intermediate step as well.

### Try Breaking the Proof

Change `if used < cap` to `if used ≤ cap` in `stepBay` and re-run Lean. The `omega` tactic immediately fails on the `store` branch because when `used = cap`, `cap + 1 ≤ cap` is unprovable.

## Respecting the Model-vs-Code Boundary

A formal proof is only as faithful as the bridge between the specification and the production program:

- **Editing Blood code does not automatically re-check a Lean file** (and vice versa). Keep the abstract state machine small and structurally identical to the Blood transition function.
- **Hidden assumptions matter.** The Lean theorem above assumes sequential execution and unbounded `Nat` arithmetic. In Blood, you must still guard against integer overflow (`u64` bounds) and concurrent interleavings (`Tasks.Deterministic` / serialized state ownership).
- **Combine layers.** Use Lean 4 to prove core protocol invariants, `where` refinements to enforce preconditions at Blood boundaries, and `std.Tape` / `pkg/verify` to catch implementation drift on every `blood test` run.
