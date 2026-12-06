---
title: 'Compiler Frontend: Scan, Parse, Typecheck'
---

# Compiler Frontend: Scan, Parse, Typecheck

## Overview

`go build` is a pipeline. The **frontend** turns source text into a type-checked AST (and related forms) before IR/SSA. Understanding this half explains compile errors, `go/types`, and why some “optimizations” never see your source.

> Series map: [Internals for Interns — Compiler](https://internals-for-interns.com/series/understanding-the-go-compiler/) (scanner → type checker). Companion: [209 SSA/PGO](209-compiler-ssa-pgo.md).

## Diagram: frontend stages

```text
  .go source
     │
     v
  scanner → tokens → parser → AST
                              │
                              v
                         type checker
                              │
                              v
                         export / IR bridge
```

## Scanner (lexer)

- Characters → **tokens** (`package`, `IDENT`, `INT`, `+`, …)
- Tracks positions for error messages and stack traces later
- No meaning yet—`fmt` and `Println` are just idents and a dot

## Parser

- Tokens → **AST** (`*ast.File`, decls, stmts, exprs)
- Enforces grammar; produces structure without full type knowledge
- `go/parser` in the standard library mirrors the idea for tools

```go
fset := token.NewFileSet()
f, err := parser.ParseFile(fset, "main.go", src, 0)
```

## Type checker

- Resolves identifiers, assigns types, checks assignability
- Builds method sets, interfaces satisfaction, constant folding
- Emits the errors you actually fix day to day

```text
undeclared name / cannot use X as Y / missing method M
```

Tools (`gopls`, `go vet`, many linters) reuse **go/types** rather than reimplementing rules.

## Unified IR / export data (bridge)

After typecheck, the compiler serializes a compact representation for:

- Build cache reuse
- Export data for importers of the package
- Feeding the mid-end (IR) without re-parsing forever

## What the frontend will not do

| Expectation | Reality |
|-------------|---------|
| Cross-package inlining decisions | Later (IR/SSA) |
| Register allocation | Backend |
| Fix algorithm bugs | Never |

## Experiment

```bash
go install golang.org/x/tools/cmd/goimports@latest  # optional tools
# Dump AST for a file with the go/ast printer pattern, or:
go doc go/parser
go doc go/types
```

Write a 10-line program that uses `go/parser` + `ast.Inspect` to count `*ast.CallExpr` nodes in a file.

**Try next:** Feed the type checker a file with a deliberate interface mismatch; print `types.Config.Check` errors.

### Prototype a value-producing `if` in a compiler fork

Go still uses `if` as a statement: it selects which statements run but does not itself produce a value. A useful compiler-learning exercise is to prototype a value-producing form such as `if condition { yes } else { no }` in a private toolchain fork. The exercise is about tracing a language change through the compiler, not adding a production feature to Go.

The branch expressions need a well-defined common type, the condition must be boolean, and only the selected branch may execute. A straightforward lowering introduces a temporary, evaluates the condition once, and assigns the selected branch to the temporary. The surrounding compiler can then process the result like an ordinary expression. This preserves lazy branch evaluation, including when the unused branch would fail or have side effects.

Even a syntax form that reuses the existing `if`, `{`, and `else` tokens affects more than parsing. The parser and syntax tree must represent the new expression; type checking must reject mismatched branches; lowering must preserve control flow and evaluation order; and compiler tests must cover constants, nested expressions, side effects, and errors. The standard library's `go/parser` and `go/types`, formatters, editors, and other tooling may also need corresponding support. A fork that compiles one example is not a compatible Go implementation.

For normal code, keep the language's existing `if` statement or extract a named helper when it makes the intent clearer. Go 1.27.4 still has no conditional operator, so code that depends on this prototype requires a custom compiler and cannot be presented as portable Go.
