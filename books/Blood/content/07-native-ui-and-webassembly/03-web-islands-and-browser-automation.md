# Native Interfaces, Headless UI Testing & Browser Automation

Blood targets three distinct user-interface surfaces—native desktop windows, terminal user interfaces (TUIs), and WebAssembly-powered web pages—while also supporting headless UI/TUI test runners and browser automation.

## Choosing Your Interface Surface

| Surface | Packages | Best Fit | Trade-Offs |
| :--- | :--- | :--- | :--- |
| **Native Desktop Window** | `ui`, `ui.app`, `ui.desktop`, `ui.tokens`, `ui.terminal`, `motion` | Rich local tools, GPU-rendered dashboards, embedded terminal panes | Requires native OS windowing/GPU runtime (`allow_ffi: true`) |
| **Terminal UI (TUI)** | `tui`, `terminal`, `ansi`, `pty`, `vt`, `Batatui` | SSH-friendly ops tools, system monitors, log viewers, coding harnesses | Cell-grid layout; no vector graphics unless using terminal image protocols |
| **Web & Static Islands** | `blood-web` (`pkg/web`, `pkg/web_build`), `http` | Public sites, docs, zero-install browser tools | Requires an HTTP server or edge adapter (e.g. Cloudflare Workers) for dynamic routes |

### Shared Design Tokens (`ui.tokens`)

Blood's official `ui.tokens` package measures labels, fits text to fixed widths (`ui.tokens.fit`), and shares color palettes across both native GPU windows (`ui`) and terminal apps (`tui`)—without requesting native callback access. For terminal emulators or interactive child processes inside an app, combine `pty` (pseudo-terminal spawning), `vt` (in-memory escape-sequence state machine), and `ui.terminal` (embedding a terminal pane inside a graphical window).

## Headless Testing: Desktop (`ui.app`) vs. Terminal (`tui`)

You can verify the exact same state machine—for example, a bookmark button toggling between `"Save project"` and `"Remove bookmark"`—on **both** desktop and terminal surfaces without opening a visible window:

### 1. Desktop Headless Runner (`Runner.open_headless`)

A desktop app defines a pure `draw` view function, an `on` message handler, and runs inside `provide { ui.WindowHost } { ui.app.run(...) }`. In tests, `Runner.open_headless` opens a headless test surface so you can dispatch messages directly through `on` and assert the rendered label after each transition (visual layout and pointer hit-testing still warrant a manual check on a real display).

> [!IMPORTANT]
> **`ui` + `ui.app` `service_wiring` Gotcha:** When your package depends directly on *both* `ui` and `ui.app`, **each** `Dep` entry in `package.blood` must declare `allow_ffi: true`. If you omit `allow_ffi: true` on `ui.app` alone, `blood pkg lock` succeeds, but `blood check` fails with `service_wiring` for `ui.WindowHost`!

### 2. In-Memory Terminal Grid (`tui` `TestApp`)

For TUI apps, `tui`'s `TestApp` paints into an in-memory cell grid (for example, 32 columns wide) and accepts synthetic key events from `terminal` (such as pressing Enter twice), letting you redraw and assert `app.contains("Remove bookmark")` and `app.contains("Save project")` inside `blood test`.

### 3. Testing CLI Parsers & Stdin Without Subprocesses

The same isolation principle applies to CLI tools:

- **Argument parsing (`cli.parse`):** Pass an explicit argument slice like `cli.parse<Greet>(["-n", "3", "Ada"])?` in a `test` block. Omit the executable name (`argv[0]`) from the slice or it will be parsed as a positional argument!
- **Captured stdout (`std.sys.Stdio.Capture`):** Provide `std.sys.Stdio.Capture` in a second test to assert the exact output lines produced by your command.
- **Word counting & pure transforms:** Separate raw `stdin` byte reading (`stdin_text`) from the pure counting function (`count_words(text)` using `insert_str_view` and `.lookup("red") == .Some(2)`), skipping empty slices when consecutive spaces appear.

## Static Sites & WebAssembly Islands (`blood-web`)

`blood-web` takes an islands-architecture approach to web delivery:

- **Zero-JS static HTML by default:** Pages that only render content ship as pure static HTML with no JavaScript or WebAssembly payload.
- **Lazy-hydrated Wasm islands:** Interactive components reuse the server-rendered HTML already on the page and load their Blood WebAssembly module only when the island scrolls into view.
- **Bring your own HTTP server:** `blood-web` focuses on site generation and island rendering; pair it with Blood's official `http` package or a Cloudflare Workers adapter to handle live HTTP requests.

## Headless Browser Automation & Structured Extraction

Blood's ecosystem includes dedicated browser-automation tools designed for both end-to-end testing and AI-agent scraping:

### Blood Browser (CDP, CLI & MCP)

**Blood Browser** runs a standalone engine that exposes a Chrome DevTools Protocol (CDP) endpoint, a CLI for structured extraction, and a local Model Context Protocol (MCP) server:

- **Playwright over CDP:** Start `blood-browser serve --cdp` and connect from Playwright (`connect_over_cdp` on `127.0.0.1:9222`) to drive clicks, form fills, and DOM assertions.
- **CLI extraction:**
  - `blood-browser screenshot --viewport 520x288 --html ... -o initial.png` renders headless PNG snapshots.
  - `blood-browser markdown --html ...` converts rendered HTML pages into clean Markdown while preserving tables and headings.
  - `blood-browser tables --format csv --html ...` extracts structured HTML tables directly into CSV without surrounding page chrome.
- **Agent integration (MCP):** Connect `blood-browser mcp --tools tabs,tree` over `stdio` to restrict an AI coding assistant to read-only tab and accessibility-tree inspection.

### `bloodwright`

For cross-browser test suites that need native Chromium, Firefox, and WebKit drivers with Playwright-compatible ergonomics, **bloodwright** provides a lightweight Blood-native automation layer.

> [!WARNING]
> Treat experimental browser engines and headless scrapers as **unaudited** software. Always test against local fixtures or pages you control inside an isolated environment before pointing them at untrusted external URLs.
