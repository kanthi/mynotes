---
title: Intro
---

# Intro

Part 6 explores Blood's compile-time `@derive` metaprogramming system and its batteries-included first-party stack (`sql`/`bsqlite`, `http`, `cli`, `tui`, data formats, compression, and text packages).

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Compile-Time `@derive` Metaprogramming](01-compile-time-derive.md) | How `@derive` executes normal Blood functions at compile time: `std.Json`, `cli.Command`, `std.SoA`, `http.Api`, and `sql.Row` |
| [Tutorials: SQL (`bsqlite`), HTTP APIs & CLI Tools](02-sql-http-and-cli-tutorials.md) | Complete runnable tutorials for `bsqlite` + `sql.query_as`, `http.Api` loopback testing, and the full first-party package map |
| [CLI Tools, Terminal UIs & Data Formats](03-cli-tui-and-data-formats.md) | Building fast CLIs (`@derive(cli.Command)`), `pkg/tui` / `pkg/vt` / `pkg/fuzzy`, and native JSON, TOML, YAML, CSV, Arrow, and compression codecs |
