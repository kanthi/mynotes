# Agent instructions

This repo is an Octavo library of books. Before you change anything under `books/` or any Octavo file, read and follow [`.claude/skills/octavo-books/SKILL.md`](.claude/skills/octavo-books/SKILL.md). It covers chapter numbering, links, images, callouts, page style, the files you must never edit, and how to verify a change with `octavo check`.

## Commit rules

- Every commit message must clearly describe the work done in that commit. Generic messages such as "update books", "octavo create", or "add chapters" are not acceptable.
- Use a subject line of the form `<Book>: <what changed>` (for example `NixOS: add deploy-rs rollback chapter to Part 9`).
- Add a body when useful. List the chapters or files added, changed, or removed, and say why.
- Make one commit per book. If a change touches several books, split it into separate commits, each containing only that book's files and described in its own message.
- Keep repo-level changes (`AGENTS.md`, `octavo-library.yml`, `.github`) in their own commit with a matching description.
- Run `octavo check` before committing book changes.

## Diagram standard

When adding or upgrading conceptual, architecture, packet-flow, timeline, or state-machine diagrams in any book:

- **Prefer animated light/dark SVG pairs** (`images/diagram-<topic>.svg` + `images/diagram-<topic>-dark.svg`) over ASCII art. Keep directory trees (`├──`/`└──`) and literal compiler/terminal output as fenced `text` blocks.
- **Reference only the light file** in Markdown (for example `![Alt text](../../images/diagram-<topic>.svg)`). Octavo automatically emits `.light-only` / `.dark-only` images driven by the site theme toggle.
- **Never rely on `@media (prefers-color-scheme: dark)` inside SVGs**, because the OS theme can disagree with the site's manual light/dark toggle.
- **Use the v4 Octavo-native transparent pastel generator** at [`.claude/skills/octavo-books/scripts/svg_builder.py`](.claude/skills/octavo-books/scripts/svg_builder.py) so every diagram shares Octavo's exact `book.css` fonts (`Atkinson Hyperlegible Next`, `JetBrains Mono`) and light/dark palettes, with a 100% transparent outer canvas, subtle card gradient sheen, readable typography (`20.5px` title, `14px` card titles, `11.4px` body, explicit `width`/`height` matching `viewBox`), semantic icons/shapes (`cylinder()`, `card()`, `timeline_bar()`), traveling `<animateMotion>` packet dots with soft halos, and `prefers-reduced-motion: reduce`.
- Always include `role="img"` and a descriptive `aria-label`, and validate XML before running `octavo check`.
- Use bespoke raster editorial illustrations (no embedded technical text) only for book covers / hero banners where appropriate.
