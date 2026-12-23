---
name: blood-ui-gpu-apps
description: Use when building native desktop, iOS, Android, or Web GPU apps with pkg/ui or pkg/gpu, wiring ui.app.run / ui.run / ui.Window.run_app / multi-window ui.app.Runner + Shell, configuring WindowKind/ClosePolicy/QuitPolicy, styling/frost/glass/canvas/TRI_SHARP_*, handling v.on_input/v.on_click/shortcuts, or running headless FakeShell zero-alloc and audit_frame_panes tests.
---

# Blood Native GPU UI Apps (`pkg/ui` & `pkg/gpu`)

Playbook for building cross-platform retained GPU UIs with `pkg/ui` and `pkg/gpu` in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Manifest `Dep` Entries

```blood
deps: [
    Dep { name: "ui", source: .Blood, allow_ffi: true, allow_callbacks: ["blood_ui_live_relayout_cb"] },
    Dep { name: "ui.app", source: .Blood, allow_ffi: true },
]
```

Omitting `"blood_ui_live_relayout_cb"` breaks live synchronous resize callbacks. `pkg/ui` itself keeps `caps: []`. Using `.Dark` skips `ui.tokens`.

## Entry-Point Signature Matrix

| Entry | `draw` | `on` / `update` | Notes |
|---|---|---|---|
| `ui.app.run(title, w, h, move state, draw, on) -> u8` | `(S, mut ui.View<Msg>) -> ()` | `(mut S, move Msg, mut ui.Cmds<Msg>) -> ()` | `0` clean, `2` open failed; `from {}`, use inline closure if calling `needs` fn |
| `ui.run(title, w, h, move state, draw, on) -> u8` | `\|S, mut ui.View<Msg>\| -> ()` | `\|mut S, move Msg, move ui.Cmds<Msg>\| -> ui.Cmds<Msg>` | `@inline`; takes `move cmds` and returns it (`16 ms` wait, cap `64`) |
| `ui.Window.run_app(mut sh, mut w, mut app, wait_ms)` | `ui.App.draw(app, mut v)` | `ui.App.on(mut app, msg, mut cmds)` | Manual `ui.Window` + `ui.Scene` for custom theme/mode/capacity |
| `Runner.next(mut state, shell, draw, update) -> bool` | `\|WinId, S, mut ui.View<Msg>\| -> ()` | `\|mut S, move Msg, mut ui.Cmds<Msg>\| -> ()` | `update` takes **no** `WinId`; `shell` is `\|S, mut ui.app.Shell<WinId, Msg>\| -> ()` |

For iOS/Web/manual loops, use `ui.App<Msg>` + `ui.dispatch(mut w, mut app, msg)`; outside `on`, call `w.invalidate()`.

## Multi-Window `ui.app.Runner` & `ui.app.Shell`

```blood
@derive(Copy, Eq) enum WinId { Main, Inspector }
@derive(Copy, Eq) enum Msg { CloseMain, Quit, Tick }
@derive(Copy) struct AppState { show_inspector: bool = true }

fn shell(s: AppState, mut sh: ui.app.Shell<WinId, Msg>) {
    sh.window_with(WinId.Main, "App", ui.app.WindowSpec {
        kind: .Standard { initial_size: ui.app.Size.new(960.0, 640.0), close: .Ask },
    })
    sh.on_close(Msg.CloseMain)
    if s.show_inspector {
        sh.window_with(WinId.Inspector, "Inspector", ui.app.WindowSpec {
            kind: .FloatingPanel { size: ui.app.Size.new(280.0, 420.0) },
        })
    }
    sh.every("pulse", std.time.seconds(1), Msg.Tick)
    sh.on_quit(Msg.Quit)
}
```

- **Attachment trap:** `sh.on_close` and `sh.on_change` attach to the window declared **immediately above** (`last_win`). Calling `on_quit`, `every`, `at`, `fd`, or `frame` clears `last_win`, so an `on_close` placed after them is silently ignored.
- **Removed legacy helpers:** use `Shell` (`window`, `window_with`, `on_close`, `on_change`, `on_quit`, `every`, `at`, `fd`, `frame`) — not the removed `Windows`/`Wakes`/`WakeId`/`Runner.new_wake`/`woke`/`close_requested` APIs.
- **Open-time vs reactive `WindowKind` fields:** switching variants or changing `tabbed`, `focus`, `ignores_mouse`, or `Toolbar.None` vs `Unified` applies only on open. `visible`, `min`, `toolbar.sidebar_w`, `close`, `level`, and `FloatingPanel`/`OverlayHud` `size`/`origin` diff every turn.
- **`Theme` equality:** `ui.tokens.Theme` does not derive `Eq`; compare via `ui.app.theme_eq(a, b)`.
- **macOS `EV_QUIT` caveat:** AppKit emits the same `EV_QUIT` for both `windowWillClose:` (already ordered out) and `applicationShouldTerminate:` / `Cmd+Q` (still on screen). Under `ClosePolicy.Ask`, `Runner` marks non-headless macOS visibility uncertain until the next `shell` pass emits explicit `visible: false` or `visible: true`.

## Styling, Frost, Canvas & Text Traps

- **`ui.StyleId` is frame-scoped:** never cache a 4-byte `StyleId` in state structs across rebuilds. Reuse `ui.Style` values (`@derive(Eq, Hash, Copy)`) and hoist `v.style(...)` calls out of loops (`Style.with_*` returns whole-`Style` copies and is not `@inline`).
- **`Insets.zero()` vs `Insets.unset()`:** `Insets.specified` defaults `true`. Use `Insets.zero()` to clear default padding and `Insets.unset()` to inherit `Style.pad` or control defaults. Set `Box.pad` overrides `Style.pad`.
- **`QUAD_FROST` (macOS):** applies **only** to `Style.overlay: true` quads, caps at `MAX_FROSTED` (`8`) per frame, blurs base once between base and overlay passes, and skips `kind == 1`, opaque `kind == 0` (`fill[3] >= 0.996`), frost alpha `<= 0.004`, and sub-1 pt extents. `Style.overlay: true` defaults `blocks_input: true`.
- **Canvas caps & edge flags:** `ui.canvas.Ctx` caps strokes at `CTX_STROKES` (`256`, increments `Ctx.dropped`/`Rec.dropped`) and triangles at `CTX_TRIS` (`128`, drops extras **silently**). Use `View.tris` for larger meshes. `ui.engine.TRI_SHARP_AB`/`BC`/`CA` work on Metal and D3D12, but **Linux `wgpu` ignores them** and does not antialias exposed triangle edges.
- **`v.on_input(send)`:** bind closure param as `move e` (`InputEvent` owns `str` in `Text`/`Composing`), omit `needs` on callback type, and end `match e.kind` with `_ => .Pass`. First handler wins if called twice; ignored on empty scopes and `Scroll`. Key precedence: `on_key` > `on_input` > `key` > built-in keys (`Hotkey` bypasses `on_input`).
- **Text overflow & measurement:** `lint_layout_frame` passes empty `run_advances` and skips `AuditKind.TextOverflow`. Call `ui.audit_frame_panes` with one advance in points per `fb.runs` entry (`check_all_text_runs: true` for left-aligned single-line runs). `v.measure_text`/`measure_bytes` cache up to 4096 bytes and may trigger up to 3 resolve-and-redraw retries (4 passes total) — do not gate stateful-control existence on an uncached measurement.

## Headless Testing & Offscreen Readback

- Stage headless first with `ui.FakeShell {}`, `ui.Window.headless(.Dark)`, and `ui.OutlineText {}` (replay `ui.Tape`).
- Zero-alloc warm-frame order: **warm twice + `invalidate()` before asserting `std.perf.heap_allocs() == before`**.
- Never write `Window.core.fb` or `sh.a11y_*`.
- On Linux windowed surfaces, `sh.pixel_size()` stays empty until offscreen texture lands; guard `sh.read_pixels(mut dst)` (BGRA8) with `target_os != 0u8 || !px.is_empty()` (`std.os.target_os()`: `0` Linux, `1` macOS, `2` Windows).
- Smoke-test native GPU builds with `blood test pkg/ui/mac_smoke_tests.blood` (macOS Metal), `blood test pkg/ui/win_shell_tests.blood` (Windows D3D12), and `blood build ui.smoke.main -o ui-smoke`.

Full platform matrix, `HostCap` registry, input/VList/memo/TextField rules, and `pkg/gpu` primitives: [ui-and-gpu-playbook.md](references/ui-and-gpu-playbook.md).

## Offline Auditor

From this skill's directory, run [`python3 scripts/audit_ui.py <dir-or-files>`](scripts/audit_ui.py). This is a heuristic scan of manifests and Blood source, not a compiler or a native UI test.
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`ui_missing_live_relayout_cb`, `ui_forbidden_fb_write`).
- Exit `2`: missing input, a directory with no `.blood` files, or an unreadable or non-UTF-8 file.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `Dep { name: "ui", allow_ffi: true }` without `allow_callbacks: ["blood_ui_live_relayout_cb"]` | Missing callback allowlist breaks synchronous live relayout |
| `sh.on_close(...)` after `sh.every(...)` or `sh.on_quit(...)` | Clears `last_win`; close handler is silently dropped |
| Caching `ui.StyleId` in state structs across rebuilds | `StyleId` is frame-scoped; reuse `ui.Style` instead |
| `frost: 1.0` without `overlay: true` | `QUAD_FROST` runs only on overlay quads (max 8/frame) |
| Drawing >128 triangles via `ui.canvas.Ctx` | Drops extras silently; use `View.tris` |
| Relying on `lint_layout_frame` to catch `TextOverflow` | Passes empty `run_advances`; call `ui.audit_frame_panes` |
| Checking `heap_allocs()` after 1 frame without `invalidate()` | Warm twice + `invalidate()` first |
