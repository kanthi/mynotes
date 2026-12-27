# The Developer & AI Coding-Agent Inner Loop

Because Anomaly also builds **OpenCode**, Blood is one of the first systems languages engineered specifically around both human ergonomics and the autonomous coding-agent inner loop. The repository even ships an official agent skill directly at `skills/blood/SKILL.md` (and bundles `share/skill/` with `SKILL.md`, `std.sig`, and `pkg.sig` inside compiler release archives).

![The Blood Developer & AI-Agent Inner Loop](../../images/diagram-agent-loop.svg)

## Stage 1: Zero-Guesswork Offline Introspection

Instead of guessing standard library signatures from outdated docs or training weights, query the version-matched compiler store directly:

```bash
blood guide ownership                    # ownership & view rules
blood guide effects                      # needs / fails / provide rules
blood guide concurrency                  # scope / race / Tasks.Deterministic
blood guide traps                        # Clone Ladder & common pitfalls
blood map --sig 'std.text.*'             # exact signatures matching a glob
blood show --docs std.time.parse_rfc3339 # full docs for one symbol
```

## Stage 2: Import-Free Edits & Selective `blood test`

Because Blood has no file-level `import` headers, adding or refactoring a function never causes cascading import edits at the top of a file. During active development, run **`blood test`** first rather than `blood check`:

- `blood test` typechecks **only** the selected tests and the functions in their reach graph.
- Tests whose inputs cannot have changed are skipped automatically.
- Failing property tests shrink to minimal repros and print deterministic `--replay bt1_...` and `--trace <TOKEN>` commands.

## Stage 3: Machine-Readable Finish Gates (`--json`)

Once tests pass, run the full workspace verification gate with structured JSON output (no ANSI regex scraping required):

```bash
blood --json check
blood lint --json
blood build --release
```

- `blood --json check` emits deterministically sorted `{ ok, diagnostics }` with stable error codes (`use_after_move`, `live_view`, `view_escapes`, `region_escape_return`, `linear_not_consumed`, `missing_provider`, `service_wiring`, `sealed_field_read`, `invalid_inout_argument`).
- `blood lint --json` (v0.0.24+) emits `schema_version: 1` with structured `findings` (and exits `2` on unknown keys in `blood-lint.json`).

## Opt-In Local Command Telemetry (`BLOOD_CALLS`)

Blood never phones home. If you are benchmarking your own engineering or coding-agent harness, you can opt into strictly local JSONL logging by setting `BLOOD_CALLS=1`, which records command arguments, timings, and test outcomes to `~/.blood/calls.jsonl` (`%LOCALAPPDATA%\blood\calls.jsonl` on Windows).

## Next Steps

Put everything you have learned together in [Part 9: Hands-On Projects & Practice Exercises](../09-projects-and-exercises/01-project-log-scanner-cli.md).
