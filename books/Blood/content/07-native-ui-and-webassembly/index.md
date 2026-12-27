---
title: Intro
---

# Intro

Part 7 covers Blood's cross-platform rendering story: building native GPU desktop applications with `pkg/ui`, targeting WebAssembly (`wasm32`) for the browser, and evaluating Blood's official benchmark methodology and pre-alpha security boundaries.

## Chapters in This Part

| Chapter | Focus |
| :--- | :--- |
| [Native GPU UI with `pkg/ui`](01-native-gpu-ui.md) | Model-View-Update architecture (`on`, `ui.Cmds<Msg>`), release checklist & drum-machine examples, macOS/Linux/Web setup |
| [WebAssembly, Benchmarks & Security Boundaries](02-webassembly-and-benchmarks.md) | `wasm32` + `wasm-ld` builds, 25%–27% smaller WASM analysis, honest v0.0.17 benchmark audit (wins & losses), and pre-alpha production limits |
