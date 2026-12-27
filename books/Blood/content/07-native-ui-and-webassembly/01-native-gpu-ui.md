# Native GPU UI with `pkg/ui`

Blood ships a first-party GPU-accelerated native UI library (`pkg/ui`, backed by `pkg/gpu`, `pkg/motion`, and `pkg/color`) that renders windows, layout, text shaping, controls, and animation from **a single codebase running on macOS, Linux, and the browser** (`pkg/ui.web`).

![One Codebase: Native GPU UI & WebAssembly](../../images/diagram-native-ui-wasm.svg)

## Architecture: Model-View-Update

`pkg/ui` follows a clean Model-View-Update (MVU) loop that pairs naturally with Blood's value semantics and call-site `mut`/`move` ownership:

- **State (`State`):** Plain struct holding your UI state.
- **Messages (`enum Msg`):** Events emitted by controls (button clicks, switch toggles, timers, animation frames).
- **View:** Declarative container and widget builders (`v.col(...)`, `ui.kit.switch(...)`, `ui.kit.button(...)`, `ui.kit.divider_h(...)`).
- **Update (`on`):** Pure state transition function receiving `mut s: State`, `move msg: Msg`, and `ui.Cmds<Msg>` for scheduling timers or async commands (`cmds.after(...)`).

## Example 1: Release Checklist App (64 Lines Total)

Adapted directly from the official Blood README, this snippet builds a native GPU window with four toggle switches, horizontal dividers, and a Publish button:

```blood
v.col("card", ui.Box { style: card }) { mut v =>
    for i in 0..4u64 {
        if i > 0 {
            ui.kit.divider_h(mut v, "d${i}", .Dark)
        }
        ui.kit.switch(mut v, ITEMS[i], ITEMS[i], s.done[i], .Toggle(i), .Dark)
    }
}
ui.kit.button(mut v, "publish", label, btn, .Dark, .Publish)

fn on(mut s: State, move msg: Msg, move cmds: ui.Cmds<Msg>) -> ui.Cmds<Msg> {
    match msg {
        .Toggle(i) => {
            s.done[i] = !s.done[i]
            s.published = false
        }
        .Publish => s.published = true
    }
    move cmds
}
```

Run the full checklist application directly from a clone of `anomalyco/blood`:

```bash
git clone https://github.com/anomalyco/blood && cd blood
blood run ui.checklist.main
```

## Example 2: Scheduled Commands & Animation (Drum Machine)

For real-time apps—such as the interactive drum machine on [blood-lang.org](https://blood-lang.org/)—`ui.Cmds<Msg>` schedules timer ticks (`cmds.after(beat_of(s.bpm), .Tick(s.gen))`) and animation frames (`.Frame`) while guarding against stale timer generations (`g == s.gen`):

```blood
pub fn on(mut s: State, move msg: Msg, mut cmds: ui.Cmds<Msg>) {
    match msg {
        .Toggle(i) => {
            let bit = 1u8 << (i % 8u64).to_u8()
            s.rows[s.beat][i / 8u64] ^= bit
            s.tapped = i
            s.tap = 0u64
            stir(mut s, mut cmds)
        }
        .Load(i) => s.beat = i
        .Tempo(bpm) => s.bpm = std.num.clamp<u64>(bpm, 60u64, 180u64)
        .Play => {
            s.playing = !s.playing
            s.gen += 1u64
            if s.playing && !s.dancing {
                cmds.after(beat_of(s.bpm), .Tick(s.gen))
            }
        }
        .Tick(g) => if s.playing && g == s.gen {
            let next = (s.step + 1u64) % 8u64
            strike(mut s, next, mut cmds)
            cmds.after(beat_of(s.bpm), .Tick(g))
        }
        .Frame => {
            if s.age < REST { s.age += 1u64 }
            if s.tap < REST { s.tap += 1u64 }
            s.moving = s.age < REST || s.tap < REST
            if s.moving { cmds.after(FRAME, .Frame) }
        }
        .Host(h) => follow(mut s, h, mut cmds)
    }
}
```

## Platform Prerequisites for `pkg/ui`

- **macOS (Apple Silicon):** Xcode Command Line Tools `16.3` or newer. Note that `ui.app` requires `allow_ffi: true` on its `Dep` line in `package.blood`.
- **Linux:** Clang `19` or newer, a Vulkan driver, `wgpu-native v29` in `/usr/local`, and development packages for Wayland, XCB, `xkbcommon`, FreeType, HarfBuzz, and Fontconfig.
- **Browser:** Uses the separate `ui.web` package targeting WebAssembly.

## Next Steps

Wrap up the book with [WebAssembly, Benchmarks & Security Boundaries](02-webassembly-and-benchmarks.md).
