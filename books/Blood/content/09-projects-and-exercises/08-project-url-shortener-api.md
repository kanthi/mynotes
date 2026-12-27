# Project 8: URL Shortener API

A classic full-stack benchmark project: accept a target link, validate a refinement-typed custom or generated short slug, persist the mapping in SQLite, track click counts, and test every endpoint through `http.Call.Loopback` + `sql.sqlite.Memory`.

## Step 1: Refinement-Typed Slugs & Domain Models

```blood
// src/model.blood
pub type SlugLen = u64 where self >= 3 && self <= 32;

@derive(std.Json, sql.Row)
pub struct ShortLink {
    pub slug: str,
    pub target: str,
    pub clicks: i64,
}

@derive(std.Json)
pub struct ShortenReq {
    pub slug: str,
    pub target: str,
}

pub enum ShortenerError {
    InvalidSlug(str),
    EmptyTarget,
    DuplicateSlug(str),
    NotFound(str),
    DbError(str),
}

pub fn validate_req(req: view ShortenReq) fails { ShortenerError } {
    let _ = SlugLen.check(req.slug.len())
        catch _ => fail ShortenerError.InvalidSlug(std.text.to_owned(req.slug));
    if std.text.is_empty(std.text.trim(req.target)) {
        fail ShortenerError.EmptyTarget;
    }
}
```

## Step 2: SQLite Store Layer

```blood
// src/store.blood
pub service LinkStore {
    fn save(slug: str, target: str) -> model.ShortLink fails { model.ShortenerError };
    fn resolve(slug: view str) -> model.ShortLink fails { model.ShortenerError };
}

pub layer SqliteLinkStore for LinkStore needs { sql.Db } {
    fn init() fails { model.ShortenerError } {
        sql.Db.exec(
            "CREATE TABLE IF NOT EXISTS links (" ++
            "  slug TEXT PRIMARY KEY," ++
            "  target TEXT NOT NULL," ++
            "  clicks INTEGER NOT NULL DEFAULT 0" ++
            ")"
        ) catch e => fail model.ShortenerError.DbError("{e}");
    }

    fn save(slug: str, target: str) -> model.ShortLink fails { model.ShortenerError } {
        let existing = sql.Db.query_optional<model.ShortLink>(
            "SELECT slug, target, clicks FROM links WHERE slug = ?1",
            (slug,),
        ) catch e => fail model.ShortenerError.DbError("{e}");

        if existing.is_some() {
            fail model.ShortenerError.DuplicateSlug(slug);
        }

        sql.Db.query_one<model.ShortLink>(
            "INSERT INTO links (slug, target, clicks) VALUES (?1, ?2, 0) " ++
            "RETURNING slug, target, clicks",
            (slug, target),
        ) catch e => fail model.ShortenerError.DbError("{e}")
    }

    fn resolve(slug: view str) -> model.ShortLink fails { model.ShortenerError } {
        let maybe = sql.Db.query_optional<model.ShortLink>(
            "UPDATE links SET clicks = clicks + 1 WHERE slug = ?1 " ++
            "RETURNING slug, target, clicks",
            (slug,),
        ) catch e => fail model.ShortenerError.DbError("{e}");

        match maybe {
            Option.Some(link) => link,
            Option.None => fail model.ShortenerError.NotFound(std.text.to_owned(slug)),
        }
    }
}
```

## Step 3: `@derive(http.Api)` Contract & Loopback Test

```blood
// src/api.blood
@derive(http.Api)
pub service ShortenerApi {
    @route(method: "POST", path: "/links")
    fn create(body: model.ShortenReq) -> model.ShortLink fails { model.ShortenerError };

    @route(method: "GET", path: "/r/{slug}")
    fn resolve(slug: str) -> model.ShortLink fails { model.ShortenerError };
}

pub layer ShortenerLive for ShortenerApi needs { store.LinkStore } {
    fn create(body: model.ShortenReq) -> model.ShortLink fails { model.ShortenerError } {
        model.validate_req(body)?;
        store.LinkStore.save(body.slug, body.target)
    }

    fn resolve(slug: str) -> model.ShortLink fails { model.ShortenerError } {
        store.LinkStore.resolve(slug)
    }
}

@test
fn shortener_creates_resolves_and_counts_clicks() {
    provide {
        sql.sqlite.Memory,
        store.SqliteLinkStore,
        ShortenerLive,
        http.Call.Loopback(ShortenerApi.Http.App),
    } {
        let created = ShortenerApi.Http.Client.create(model.ShortenReq {
            slug: "blood-docs",
            target: "blood-lang.org/docs",
        }) ?? panic("create failed");
        std.assert_eq(created.clicks, 0);

        let hit1 = ShortenerApi.Http.Client.resolve("blood-docs") ?? panic("resolve 1");
        let hit2 = ShortenerApi.Http.Client.resolve("blood-docs") ?? panic("resolve 2");
        std.assert_eq(hit1.clicks, 1);
        std.assert_eq(hit2.clicks, 2);
    }
}
```
