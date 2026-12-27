# Notification Delivery Pipeline

Sending emails, SMS, and push alerts directly inside an HTTP request handler couples user-facing latency to flaky third-party providers. The production pattern is a **Transactional Outbox**: write the domain event and an outbox row inside the same SQLite transaction, then let background dispatchers fan out with **idempotency keys** and **dead-letter queues (DLQ)**.

## Architecture & Data Model

```blood
pub enum Channel {
    Email,
    Sms,
    Push,
}

@derive(sql.Row)
pub struct OutboxRow {
    pub id: i64,
    pub dedup_key: str,
    pub channel: str,
    pub recipient: str,
    pub body: str,
    pub attempts: i64,
    pub status: str, // "PENDING", "SENT", "DLQ"
}

pub service ProviderGateway {
    fn deliver(channel: view str, dedup_key: view str, recipient: view str, body: view str) fails { str };
}
```

## Outbox Enqueue & Worker Dispatch

```blood
pub service OutboxStore {
    fn enqueue(dedup_key: view str, channel: view str, recipient: view str, body: view str) fails { str };
    fn fetch_pending(limit: i64) -> Vec<OutboxRow> fails { str };
    fn mark_sent(id: i64) fails { str };
    fn mark_retry_or_dlq(id: i64, max_attempts: i64) fails { str };
}

pub layer SqliteOutbox for OutboxStore needs { sql.Db } {
    fn init() fails { str } {
        sql.Db.exec(
            "CREATE TABLE IF NOT EXISTS outbox (" ++
            "  id INTEGER PRIMARY KEY AUTOINCREMENT," ++
            "  dedup_key TEXT UNIQUE NOT NULL," ++
            "  channel TEXT NOT NULL," ++
            "  recipient TEXT NOT NULL," ++
            "  body TEXT NOT NULL," ++
            "  attempts INTEGER NOT NULL DEFAULT 0," ++
            "  status TEXT NOT NULL DEFAULT 'PENDING'" ++
            ")"
        ) catch e => fail "{e}";
    }

    fn enqueue(dedup_key: view str, channel: view str, recipient: view str, body: view str) fails { str } {
        sql.Db.exec(
            "INSERT OR IGNORE INTO outbox (dedup_key, channel, recipient, body) VALUES (?1, ?2, ?3, ?4)",
            (dedup_key, channel, recipient, body),
        ) catch e => fail "{e}";
    }

    fn fetch_pending(limit: i64) -> Vec<OutboxRow> fails { str } {
        sql.Db.query_all<OutboxRow>(
            "SELECT id, dedup_key, channel, recipient, body, attempts, status " ++
            "FROM outbox WHERE status = 'PENDING' ORDER BY id ASC LIMIT ?1",
            (limit,),
        ) catch e => fail "{e}"
    }

    fn mark_sent(id: i64) fails { str } {
        sql.Db.exec("UPDATE outbox SET status = 'SENT' WHERE id = ?1", (id,))
            catch e => fail "{e}";
    }

    fn mark_retry_or_dlq(id: i64, max_attempts: i64) fails { str } {
        sql.Db.exec(
            "UPDATE outbox SET attempts = attempts + 1, " ++
            "status = CASE WHEN attempts + 1 >= ?2 THEN 'DLQ' ELSE 'PENDING' END " ++
            "WHERE id = ?1",
            (id, max_attempts),
        ) catch e => fail "{e}";
    }
}

pub fn drain_once(max_attempts: i64) -> u64 needs { OutboxStore, ProviderGateway } fails { str } {
    let rows = OutboxStore.fetch_pending(50)?;
    let sent_count: u64 = 0;

    for row in rows {
        match try ProviderGateway.deliver(row.channel, row.dedup_key, row.recipient, row.body) {
            Result.Ok(_) => {
                OutboxStore.mark_sent(row.id)?;
                sent_count += 1;
            }
            Result.Err(_) => {
                OutboxStore.mark_retry_or_dlq(row.id, max_attempts)?;
            }
        }
    }
    sent_count
}
```

## End-to-End Outbox & Deduplication Test

```blood
@test
fn outbox_deduplicates_and_moves_permanent_failures_to_dlq() {
    let delivered = std.sync.Mutex.new(Vec.new<str>());

    layer FakeGateway for ProviderGateway {
        fn deliver(channel: view str, dedup_key: view str, recipient: view str, body: view str) fails { str } {
            if recipient == "bad@invalid" {
                fail "550 mailbox unavailable";
            }
            delivered.with(|mut v| v.push(std.text.to_owned(dedup_key)));
        }
    }

    provide {
        sql.sqlite.Memory,
        SqliteOutbox,
        FakeGateway,
    } {
        // Duplicate enqueue with same dedup_key is ignored
        OutboxStore.enqueue("order-1-email", "EMAIL", "alice@example", "Confirmed") ?? panic("enq 1");
        OutboxStore.enqueue("order-1-email", "EMAIL", "alice@example", "Confirmed") ?? panic("enq 2");
        OutboxStore.enqueue("order-2-email", "EMAIL", "bad@invalid", "Failed") ?? panic("enq 3");

        let s1 = drain_once(2) ?? panic("drain 1");
        let s2 = drain_once(2) ?? panic("drain 2");
        std.assert_eq(s1, 1);
        std.assert_eq(s2, 0);
        std.assert_eq(delivered.into_inner().len(), 1);
    }
}
```
