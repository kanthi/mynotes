# Project 7: Mini Job Runner & Retry Scheduler

Background job processors power email delivery, billing webhooks, and indexing pipelines. In this project, you build an in-process job runner with bounded retries, exponential backoff, dead-letter capture, and `SingleFlight` deduplication—tested instantaneously using `std.sys.Clock.Fixed` and `std.tasks.Tasks.Deterministic`.

## Step 1: Job State & Dead-Letter Model

```blood
// src/jobs.blood
pub struct Job {
    pub id: str,
    pub payload: str,
    pub max_attempts: u32,
}

pub enum JobOutcome {
    Succeeded(u32),
    DeadLettered(u32, str),
}

pub service JobHandler {
    fn execute(job_id: view str, payload: view str) fails { str };
}
```

## Step 2: Retry Loop with Virtual Clock Backoff

```blood
// src/runner.blood
pub fn run_with_retries(job: view jobs.Job, base_delay_ms: u64) -> jobs.JobOutcome
    needs { jobs.JobHandler, std.sys.Clock }
{
    let attempt: u32 = 0;
    let last_err = "";

    while attempt < job.max_attempts {
        attempt += 1;
        match try jobs.JobHandler.execute(job.id, job.payload) {
            Result.Ok(_) => return jobs.JobOutcome.Succeeded(attempt),
            Result.Err(err) => {
                last_err = err;
                if attempt < job.max_attempts {
                    let wait = base_delay_ms << ((attempt - 1) as u64);
                    std.sys.Clock.sleep_ms(wait);
                }
            }
        }
    }

    jobs.JobOutcome.DeadLettered(attempt, last_err)
}

pub fn run_batch(batch: Vec<jobs.Job>) -> Vec<(str, jobs.JobOutcome)>
    needs { jobs.JobHandler, std.sys.Clock }
{
    let out = std.sync.Mutex.new(Vec.with_capacity(batch.len()));

    std.tasks.scope(|s| {
        for job in batch {
            s.fork(|| {
                let outcome = run_with_retries(job, 100);
                out.with(|mut v| v.push((job.id, outcome)));
            });
        }
    });

    out.into_inner()
}
```

## Step 3: Deterministic Retry & Dead-Letter Tests

```blood
@test
fn flaky_job_succeeds_on_retry_and_poison_job_dead_letters(seed: u64) {
    let attempts = std.sync.Mutex.new(Map.new<str, u32>());

    layer FlakyHandler for jobs.JobHandler {
        fn execute(job_id: view str, payload: view str) fails { str } {
            let n = attempts.with(|mut m| {
                let cur = m.get(job_id) ?? 0;
                let next = cur + 1;
                m.insert(std.text.to_owned(job_id), next);
                next
            });
            if job_id == "poison" {
                fail "permanent validation error";
            }
            if n < 2 {
                fail "transient timeout";
            }
        }
    }

    provide {
        std.tasks.Tasks.Deterministic(seed),
        std.sys.Clock.Fixed(0),
        FlakyHandler,
    } {
        let results = run_batch([
            jobs.Job { id: "flaky", payload: "ok", max_attempts: 3 },
            jobs.Job { id: "poison", payload: "bad", max_attempts: 2 },
        ]);

        std.assert_eq(results.len(), 2);
        for (id, outcome) in results {
            if id == "flaky" {
                match outcome {
                    jobs.JobOutcome.Succeeded(tries) => std.assert_eq(tries, 2),
                    _ => panic("flaky job should succeed on attempt 2"),
                }
            } else if id == "poison" {
                match outcome {
                    jobs.JobOutcome.DeadLettered(tries, _) => std.assert_eq(tries, 2),
                    _ => panic("poison job should dead-letter"),
                }
            }
        }
    }
}
```

## Extensions to Try

1. Wrap `JobHandler.execute` in `SingleFlight` keyed by `job.id` so duplicate enqueues collapse into one execution.
2. Persist dead-lettered jobs into SQLite via `@derive(sql.Row)` and add a replay CLI subcommand.
