---
title: Intro
---

# Intro

Part 8 goes under the hood of Blood's self-hosting compiler and performance engineering workflow: how the definition-addressed store caches and invalidates queries, how to enforce zero-allocation hot paths with `@budget` and `blood profile`, and how to run Blood's fast developer and AI coding-agent inner loop.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Compiler Store Internals & Cache Architecture](01-store-internals-and-caching.md) | Self-hosting 3-stage bootstrap, signature vs body hashing, v0.0.23+ `~/.cache/blood` layout, `BLOOD_CACHE_MAX_GB`, `--slot`, and CI caching |
| [Profiling, `@budget` Gates & Hot-Path Optimization](02-profiling-budgets-and-optimization.md) | `@budget(max_heap_allocs: 0, max_buffer_copies: 0)`, `blood profile --save/--compare/--asm/--static`, and LLVM `-O3` / `--lto=thin` |
| [The Developer & AI Coding-Agent Inner Loop](03-ai-agent-inner-loop.md) | `skills/blood/SKILL.md`, offline `blood guide`/`map`/`show`, `blood --json check`, `blood lint --json`, and opt-in `BLOOD_CALLS` telemetry |
