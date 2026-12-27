# Double-Entry Payment Ledger

A payment ledger cannot afford floating-point rounding errors, negative balances, half-applied transfers, or double-spent retries. Blood's **refinement types**, **linear transaction handles (`?Discard`)**, and **`pkg/verify` linearizability & conservation checks** make these financial invariants enforceable in code.

![Verified Double-Entry Payment Ledger](../../images/diagram-sysdesign-ledger.svg)

## Refinement Types & Linear Transaction Guard

Represent money in integer minor units (cents) with a refinement type guaranteeing strictly positive transfer amounts, and wrap ledger mutations in a `linear struct LedgerTx` that the compiler forces you to either `commit` or `rollback`:

```blood
pub type PositiveCents = i64 where self > 0;

pub enum LedgerError {
    InvalidAmount(i64),
    SameAccount,
    AccountNotFound(str),
    InsufficientFunds(str),
}

pub linear struct LedgerTx {
    pub tx_id: u64,
    pub active: bool,
}

pub fn begin_tx(tx_id: u64) -> LedgerTx {
    LedgerTx { tx_id, active: true }
}

pub fn commit_tx(move tx: LedgerTx) {
    // Consumes the linear handle on success.
}

pub fn rollback_tx(move tx: LedgerTx) {
    // Consumes the linear handle on error (via errdefer).
}
```

## Double-Entry Transfer Engine with Idempotency

Every transfer records a paired debit (`-amount`) and credit (`+amount`) atomically under a lock, keyed by `idempotency_key` so retried API calls never transfer funds twice:

```blood
pub struct JournalEntry {
    pub seq: u64,
    pub from_acct: str,
    pub to_acct: str,
    pub amount: i64,
}

pub struct Ledger {
    pub balances: Map<str, i64>,
    pub applied_keys: Map<str, u64>,
    pub journal: Vec<JournalEntry>,
    pub next_seq: u64,
}

pub fn transfer(
    mut l: Ledger,
    idempotency_key: view str,
    from_acct: view str,
    to_acct: view str,
    raw_amount: i64,
) -> u64 fails { LedgerError } {
    if let Option.Some(seq) = l.applied_keys.get(idempotency_key) {
        return seq;
    }

    let amount = PositiveCents.check(raw_amount)
        catch _ => fail LedgerError.InvalidAmount(raw_amount);
    if from_acct == to_acct {
        fail LedgerError.SameAccount;
    }

    let tx = begin_tx(l.next_seq);
    errdefer rollback_tx(move tx);

    let from_bal = l.balances.get(from_acct)
        ?? fail LedgerError.AccountNotFound(std.text.to_owned(from_acct));
    let to_bal = l.balances.get(to_acct)
        ?? fail LedgerError.AccountNotFound(std.text.to_owned(to_acct));

    if from_bal < amount {
        fail LedgerError.InsufficientFunds(std.text.to_owned(from_acct));
    }

    let seq = l.next_seq;
    l.next_seq += 1;
    l.balances.insert(std.text.to_owned(from_acct), from_bal - amount);
    l.balances.insert(std.text.to_owned(to_acct), to_bal + amount);
    l.applied_keys.insert(std.text.to_owned(idempotency_key), seq);
    l.journal.push(JournalEntry {
        seq,
        from_acct: std.text.to_owned(from_acct),
        to_acct: std.text.to_owned(to_acct),
        amount,
    });

    commit_tx(move tx);
    seq
}
```

## Proving Conservation of Money & No Negative Balances

No matter how many random transfers, retries, and overdraft attempts execute, total supply across all accounts must remain strictly constant and no account may ever drop below zero:

```blood
fn total_supply(l: view Ledger) -> i64 {
    let sum: i64 = 0;
    for (_, bal) in l.balances {
        std.assert(bal >= 0);
        sum += bal;
    }
    sum
}

@test
fn ledger_conserves_money_under_random_transfers(seed: u64, mut random: std.Tape) {
    let balances = Map.new<str, i64>();
    balances.insert("alice", 10_000);
    balances.insert("bob", 10_000);
    balances.insert("carol", 10_000);

    let ledger = Ledger {
        balances,
        applied_keys: Map.new<str, u64>(),
        journal: Vec.new<JournalEntry>(),
        next_seq: 1,
    };
    let initial = total_supply(ledger);
    let accts = ["alice", "bob", "carol"];

    let step: u64 = 0;
    while step < 250 {
        let src = accts.get(random.u64_range(0, 3));
        let dst = accts.get(random.u64_range(0, 3));
        let amt = random.u64_range(0, 5_000) as i64;
        let key = "tx-{random.u64_range(0, 120)}"; // intentionally repeats keys!

        let _ = try transfer(mut ledger, key, src, dst, amt);
        std.assert_eq(total_supply(ledger), initial);
        step += 1;
    }
}
```

For concurrent HTTP clients, wrap `Ledger` in `std.sync.Mutex.with` (or SQLite `BEGIN IMMEDIATE` transactions) and attach a `pkg/verify` `verify.linearizable` test under `std.tasks.Tasks.Deterministic`.
