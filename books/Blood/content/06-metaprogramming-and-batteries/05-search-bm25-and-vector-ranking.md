# Search, BM25, File Pickers & Vector Ranking

Search requirements vary dramatically between a command palette, a code file picker, a documentation site, and a semantic knowledge base. Rather than reaching for a heavy vector index on day one, Blood's ecosystem lets you layer exact, fuzzy, lexical, and approximate nearest-neighbor search in order of complexity—and verify ranking quality against an exact mathematical baseline.

## Choosing the Right Search Tier

| User Query Pattern | Recommended Package | Strength | Limitation |
| :--- | :--- | :--- | :--- |
| Short command palette or file picker (`"cfg"` -> `"config.blood"`) | `fuzzy` (official) | Subsequence scoring, prefix (`^`), negation (`!`), instant latency | Not designed for multi-paragraph documents |
| Fixed structural pattern (`^Open`, log codes) | `regex` (official) | Exact deterministic matching over text | Returns matches without relevance ranking |
| Keyword & phrase search (`"reset password"`) | `blood-bm25` | Term-frequency / inverse-document-frequency (BM25) ranking | Misses synonyms (`"locked out"` vs. `"password reset"`) |
| Semantic similarity across different phrasings | `HNSW` + `math` | Fast approximate nearest-neighbor (ANN) lookup on embeddings | Requires an embedding model and recall tuning |

## Deep Dive: Building a Fuzzy File Picker (`fuzzy`, `yaml`, `syntax`, `walk`)

A real developer file picker combines four pure/scoped Blood packages:

1. **Fuzzy vs. Exact query rules (`fuzzy`):**
   - In `.Fuzzy` mode, `"cfg"` matches `"config.blood"` because the letters `c`, `f`, `g` appear in order with gaps allowed.
   - In `.Exact` mode, the plain term must appear contiguously (`"fig"` matches in both modes; `"cfg"` returns no match in `.Exact` mode).
   - Extended query operators let users combine prefix anchors (`^app`), suffix anchors, case sensitivity, and negations (`blood !app` keeps `.blood` files that do *not* contain `app`).
2. **Rejecting duplicate YAML config keys (`yaml`):**
   - A default YAML parser may silently accept duplicate keys (such as two `limit:` entries in a picker config).
   - Call `yaml.parse_with` with `allow_duplicate_keys: false` so duplicate keys fail explicitly with `DuplicateKey`, then validate scalar types separately with `as_u64` (since `limit: many` is syntactically valid YAML).
3. **Syntax-highlighting the matched line (`syntax`):**
   - Use each fuzzy match's original candidate index to fetch the matching file's preview line and pass it to `syntax.lex_line`.
   - Each returned token span carries exact byte offsets and a token kind (such as keyword for `fn`) on that line.
4. **Globbing files safely (`walk.Glob`):**
   - A single star (`src/*.blood`) stays within one path segment and does **not** match `src/settings/config.blood`.
   - Use a double star (`src/**/*.blood`) to match zero or more nested directories (`src/app.blood` and `src/settings/config.blood`).
   - Keep filesystem traversal (`walk`, which needs `caps: [.Env, .Fs]` and `allow_ffi: true`) separated from the pure ranking/highlighting core (`caps: []`) so the core compiles straight to WebAssembly:

```bash
blood pkg lock
blood test
blood build hello.main --release --target wasm32-unknown-unknown --emit cdylib -o rank.wasm
```

## Full-Text Ranking with `blood-bm25`

BM25 rewards rare query terms and normalizes for document length. Always test tokenization edge cases—whitespace, punctuation, casing, and term order (`"reset password"` vs. `"password reset"`)—on a small golden corpus before tuning parameters (`k1`, `b`).

## Semantic Search: Benchmarking ANN Recall Against an Exact Baseline

Approximate nearest-neighbor indexes like **HNSW** trade a small amount of accuracy for sub-linear query speed. Before shipping an HNSW index, always measure **Recall@K** against an exact brute-force dot-product scan using `math`:

Suppose you have a unit-length query vector $q = (1.0, 0.0)$ and three unit-length document vectors:

- **Doc A:** $(1.0, 0.0) \implies q \cdot A = 1.0$
- **Doc B:** $(0.8, 0.6) \implies q \cdot B = 0.8$
- **Doc C:** $(0.0, 1.0) \implies q \cdot C = 0.0$

Exact top-2 search returns `[A, B]`. If an under-tuned HNSW index returns `[A, C]`, only 1 of the 2 true top neighbors was retrieved, giving **50% Recall@2**.

```blood
struct Vec2 {
    x: f64,
    y: f64,
}

fn dot(a: Vec2, b: Vec2) -> f64 {
    a.x * b.x + a.y * b.y
}

test "exact cosine dot-product baseline orders A before B before C" {
    let q = Vec2 { x: 1.0, y: 0.0 }
    let a = Vec2 { x: 1.0, y: 0.0 }
    let b = Vec2 { x: 0.8, y: 0.6 }
    let c = Vec2 { x: 0.0, y: 1.0 }

    assert dot(q, a) > dot(q, b)
    assert dot(q, b) > dot(q, c)
}
```

## Hybrid Ranking Workflow

For most real applications, a two-step progression works best:

1. **Start with `blood-bm25`** on a golden set of 20–50 queries with known expected top-3 documents.
2. **Add `HNSW` embeddings only where lexical queries fail** (synonyms, conceptual questions like `"locked out"` finding `"password reset"`), and compare Recall@K and latency against your BM25 and exact dot-product baselines before adopting the extra indexing pipeline.
