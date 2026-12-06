---
title: Cross-Platform CLI Notes
---

# Cross-Platform CLI Notes

## Build and test Go tools on FreeBSD

FreeBSD is a first-class Go target on supported architectures, but a portable command still needs platform-aware testing. Check the available Go package or toolchain for the target release, compile with the intended `GOOS` and `GOARCH`, and run tests on FreeBSD when the program depends on filesystem behavior, process control, sockets, or cgo. A successful cross-compile confirms compilation only; it does not exercise runtime assumptions or native dependencies.

Keep platform-specific code behind build constraints and small interfaces. For release artifacts, record the Go version, target tuple, and whether cgo was enabled, then test the binary on the actual FreeBSD release. The [FreeBSD Go build guide](https://www.siberoloji.com/how-to-compile-go-programs-on-freebsd/) is the source reference for installing the compiler and building a small program on the platform.

## Overview

Go builds everywhere; OS details still leak into CLIs. Isolate differences.

## Paths

```go
filepath.Join(a, b)     // not strings + "/"
filepath.Separator
os.UserConfigDir()      // not hardcode ~/.config
```

## Line endings

```go
// accept both when reading tools
// write "\n" unless you must speak CRLF to Windows tools
```

## Signals

Windows: `os.Interrupt` works for Ctrl-C; `SIGTERM` semantics differ. Use `signal.NotifyContext` with available signals; build-tag extra Unix signals.

## Shells

- Avoid `cmd /c` with user strings
- PowerShell quoting ≠ bash
- Document examples for both

## Color

```go
// enable only if TTY && NO_COLOR unset && TERM != dumb
```

Windows: optional virtual terminal processing for ANSI.

## Build tags

```go
//go:build windows
// flock_windows.go stub → error "unsupported"
```

## File locking

`flock` Unix-only; Windows has different APIs—feature-detect or document Unix-only commands.

## Rules

| Do | Don't |
|----|--------|
| `filepath` + `os` helpers | Assume `/tmp` exists as on Linux |
| CI matrix linux/mac/windows | Test only on your laptop OS |
| Clear “unix only” in help | Silent fail on Windows |

## Try next

1. `GOOS=windows go build` your CLI.
2. Replace hardcoded `/tmp` with `os.TempDir()`.
3. Stub flock commands on Windows with message.
