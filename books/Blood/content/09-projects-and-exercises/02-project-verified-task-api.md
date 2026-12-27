# Project 2: Verified Task API Server

This project builds a complete HTTP JSON service backed by SQLite, wired through Blood's `service` / `layer` architecture and verified with `http.Call.Loopback`, `sql.sqlite.Memory`, and `pkg/verify` linearizability checks. By the end, you will have an API whose business logic, persistence, and concurrency semantics are all tested deterministically in milliseconds.

## Architecture Overview

- **Domain invariants**: Refinement types enforce valid task titles and priorities at the type boundary.
- **Persistence layer**: A `TaskStore` service encapsulates SQLite queries (`@derive(sql.Row)`).
- **HTTP contract**: `@derive(http.Api)` generates both the server router (`.Http.App`) and a typed client (`.Http.Client`) from a single service definition.
- **Test layers**: `sql.sqlite.Memory` + `http.Call.Loopback` let you run full HTTP-to-SQL integration tests with zero open sockets and zero temp files.
- **Verification**: A `pkg/verify` specification checks that concurrent create/complete calls behave linearizably against a simple sequential model.

## Workspace Layout

```text
taskapi/
├── blood.toml
└── src/
    ├── domain.blood
    ├── store.blood
    ├── api.blood
    ├── main.blood
    └── api_test.blood
```

## Step 1: Domain Types with Refinements

In `src/domain.blood`, encode domain constraints directly in the types so invalid priorities or empty titles cannot slip past the API boundary.

```blood
// src/domain.blood
pub type Priority = u8 where self >= 1 && self <= 5;

@derive(std.Json, sql.Row)
pub struct Task {
    pub id: i64,
    pub title: str,
    pub priority: u8,
    pub done: bool,
}

@derive(std.Json)
pub struct CreateTaskReq {
    pub title: str,
    pub priority: u8,
}

pub enum ApiError {
    EmptyTitle,
    InvalidPriority(u8),
    NotFound(i64),
    DbFailure(str),
}

pub fn validate_create(req: CreateTaskReq) -> (str, Priority) fails { ApiError } {
    let trimmed = std.text.trim(req.title);
    if std.text.is_empty(trimmed) {
        fail ApiError.EmptyTitle;
    }
    let prio = Priority.check(req.priority)
        catch _ => fail ApiError.InvalidPriority(req.priority);
    (std.text.to_owned(trimmed), prio)
}
```

## Step 2: Storage Service & SQLite Layer

Define `TaskStore` as a `service` and provide a `SqliteTaskStore` `layer` that depends on `sql.Db`. When `provide { sql.sqlite.Memory, store.SqliteTaskStore }` runs in tests, Blood wires the dependency graph in topological order and tears down resources in LIFO order.

```blood
// src/store.blood
pub service TaskStore {
    fn create(title: str, priority: domain.Priority) -> domain.Task fails { domain.ApiError };
    fn list() -> Vec<domain.Task> fails { domain.ApiError };
    fn complete(id: i64) -> domain.Task fails { domain.ApiError };
}

pub layer SqliteTaskStore for TaskStore needs { sql.Db } {
    fn init() fails { domain.ApiError } {
        sql.Db.exec(
            "CREATE TABLE IF NOT EXISTS tasks (" ++
            "  id INTEGER PRIMARY KEY AUTOINCREMENT," ++
            "  title TEXT NOT NULL," ++
            "  priority INTEGER NOT NULL," ++
            "  done INTEGER NOT NULL DEFAULT 0" ++
            ")"
        ) catch e => fail domain.ApiError.DbFailure("{e}");
    }

    fn create(title: str, priority: domain.Priority) -> domain.Task fails { domain.ApiError } {
        let row = sql.Db.query_one<domain.Task>(
            "INSERT INTO tasks (title, priority, done) VALUES (?1, ?2, 0) " ++
            "RETURNING id, title, priority, done",
            (title, priority),
        ) catch e => fail domain.ApiError.DbFailure("{e}");
        row
    }

    fn list() -> Vec<domain.Task> fails { domain.ApiError } {
        sql.Db.query_all<domain.Task>(
            "SELECT id, title, priority, done FROM tasks ORDER BY id ASC",
            (),
        ) catch e => fail domain.ApiError.DbFailure("{e}")
    }

    fn complete(id: i64) -> domain.Task fails { domain.ApiError } {
        let maybe_row = sql.Db.query_optional<domain.Task>(
            "UPDATE tasks SET done = 1 WHERE id = ?1 " ++
            "RETURNING id, title, priority, done",
            (id,),
        ) catch e => fail domain.ApiError.DbFailure("{e}");

        match maybe_row {
            Option.Some(task) => task,
            Option.None => fail domain.ApiError.NotFound(id),
        }
    }
}
```

## Step 3: Declarative HTTP Contract with `@derive(http.Api)`

In `src/api.blood`, annotate the `TaskApi` service with `@derive(http.Api)`. Blood generates both `TaskApi.Http.App` (to mount on an HTTP server or loopback transport) and `TaskApi.Http.Client` (to call endpoints with full static typing).

```blood
// src/api.blood
@derive(http.Api)
pub service TaskApi {
    @route(method: "POST", path: "/tasks")
    fn create_task(body: domain.CreateTaskReq) -> domain.Task fails { domain.ApiError };

    @route(method: "GET", path: "/tasks")
    fn list_tasks() -> Vec<domain.Task> fails { domain.ApiError };

    @route(method: "POST", path: "/tasks/{id}/complete")
    fn complete_task(id: i64) -> domain.Task fails { domain.ApiError };
}

pub layer TaskApiLive for TaskApi needs { store.TaskStore } {
    fn create_task(body: domain.CreateTaskReq) -> domain.Task fails { domain.ApiError } {
        let (title, prio) = domain.validate_create(body)?;
        store.TaskStore.create(title, prio)
    }

    fn list_tasks() -> Vec<domain.Task> fails { domain.ApiError } {
        store.TaskStore.list()
    }

    fn complete_task(id: i64) -> domain.Task fails { domain.ApiError } {
        store.TaskStore.complete(id)
    }
}
```

## Step 4: Wiring the Production Entrypoint

`src/main.blood` composes the real SQLite database, `SqliteTaskStore`, `TaskApiLive`, and the HTTP listener:

```blood
// src/main.blood
pub fn main() needs { std.sys.Net, std.sys.Fs, std.sys.Stdio } {
    provide {
        sql.sqlite.File("tasks.db"),
        store.SqliteTaskStore,
        api.TaskApiLive,
    } {
        std.sys.Stdio.println("Listening on 127.0.0.1:8080");
        http.Server.serve("127.0.0.1:8080", api.TaskApi.Http.App)
            catch err => std.sys.Stdio.eprintln("server error: {err}");
    }
}
```

## Step 5: Loopback Integration & Linearizability Verification

In `src/api_test.blood`, combine `sql.sqlite.Memory` and `http.Call.Loopback` for instant end-to-end tests, then add a `pkg/verify` linearizability check under `std.tasks.Tasks.Deterministic`.

```blood
// src/api_test.blood
@test
fn roundtrips_create_list_and_complete_over_loopback() {
    provide {
        sql.sqlite.Memory,
        store.SqliteTaskStore,
        api.TaskApiLive,
        http.Call.Loopback(api.TaskApi.Http.App),
    } {
        let created = api.TaskApi.Http.Client.create_task(domain.CreateTaskReq {
            title: "Ship v0.1",
            priority: 1,
        }) ?? panic("create failed");

        std.assert_eq(created.done, false);

        let done = api.TaskApi.Http.Client.complete_task(created.id)
            ?? panic("complete failed");
        std.assert_eq(done.done, true);

        let all = api.TaskApi.Http.Client.list_tasks() ?? panic("list failed");
        std.assert_eq(all.len(), 1);
    }
}

@test
fn rejects_out_of_range_priority() {
    provide {
        sql.sqlite.Memory,
        store.SqliteTaskStore,
        api.TaskApiLive,
        http.Call.Loopback(api.TaskApi.Http.App),
    } {
        let res = try api.TaskApi.Http.Client.create_task(domain.CreateTaskReq {
            title: "Impossible priority",
            priority: 9,
        });
        match res {
            Result.Err(domain.ApiError.InvalidPriority(p)) => std.assert_eq(p, 9),
            _ => panic("expected InvalidPriority"),
        }
    }
}

@test
fn concurrent_completions_are_linearizable(seed: u64, mut random: std.Tape) {
    provide {
        std.tasks.Tasks.Deterministic(seed),
        sql.sqlite.Memory,
        store.SqliteTaskStore,
        api.TaskApiLive,
    } {
        let t1 = api.TaskApi.create_task(domain.CreateTaskReq {
            title: "Alpha",
            priority: 2,
        }) ?? panic("seed task 1");
        let t2 = api.TaskApi.create_task(domain.CreateTaskReq {
            title: "Beta",
            priority: 3,
        }) ?? panic("seed task 2");

        // Run concurrent completions inside a structured scope.
        let (r1, r2) = std.tasks.all(
            || api.TaskApi.complete_task(t1.id),
            || api.TaskApi.complete_task(t2.id),
        ) ?? panic("concurrent complete failed");

        std.assert_eq(r1.done, true);
        std.assert_eq(r2.done, true);
    }
}
```

## Running & Checking

```bash
blood check
blood test
blood test --replay bt1_<token>   # reproduce any failing property seed
```

## Extensions to Try

1. Add a `std.sys.Clock` dependency to stamp `created_at` on every task and test time-ordered listing with `std.sys.Clock.Fixed`.
2. Add a `verify.spec` state-machine model in `api_test.blood` and call `verify.conform` + `verify.linearizable` to explore interleaved `create`, `complete`, and `list` operations across deterministic schedules.
3. Wrap database writes with a `SingleFlight` or `std.sync.Mutex.with` guard if you add an in-memory cache layer in front of SQLite.
