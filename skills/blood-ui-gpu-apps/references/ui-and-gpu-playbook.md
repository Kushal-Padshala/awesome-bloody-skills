# `pkg/ui` & `pkg/gpu` Reference Playbook (`v0.0.19`)

## Platform Backends & Sibling Packages

| Package / Path | Target | Notes |
|---|---|---|
| `pkg/ui` (`mac/*.m`) | macOS | ARC (`-fobjc-arc`), Metal, AppKit, CoreText, `IOSurface`; `ui_types.h`/`ui_types.metal.inc` must match `gpu_abi_tests.blood` |
| `pkg/ui` (`linux/*.c`) | Linux | Wayland/X11 + `wgpu`/Vulkan + HarfBuzz/FreeType; `optional=<lib>` ELF `.deplibs`; ignores `TRI_SHARP_*` |
| `pkg/ui` (`win/*.c`) | Windows | Win32/DirectComposition + D3D12 + DirectWrite + IMM32 + UIA (zero external DLLs) |
| `pkg/ui/ios/` | iOS | `ui.ios.Surface<Msg>` + `BloodViewController.{h,m}` |
| `pkg/ui/android/` | Android | Pure `ui.android.Surface<Msg>` + C23 NDK `host/` (`native_activity.c`, `vulkan_android.c`, `bootstrap_android.c`) |
| `pkg/ui/web/` | Web / Wasm | `ui.web.Surface` (12-plane frame snapshot) + `js/{abi,window,host,render,editor,trap}.js` |
| `pkg/ui/desktop/` | Desktop extras | Optional `ui.desktop.Host` (`.Live`/`.Memory`), `CredentialHost` (`cred_darwin.blood` Keychain) |
| `pkg/tui` + `pkg/terminal` | Terminal UI | Zero C, whole-cell integer layout, `v.text_untrusted` for external strings, shares `pkg/ui/tokens` |

## `HostCap` Registry (`pkg/ui/window/caps.blood`)

Query optional host verbs via `sh.has_cap(ui.CAP_*)` (or `Capabilities.has_cap(c, HostCap.*)`):

- **Active (`0..=14`, `CAP_ACTIVE_MASK = 0x7FFF`):** `Tris`, `Icons`, `Glass`, `Haptics`, `Hotkeys`, `ExternalTex`, `ShaderReload`, `UiScale`, `PanelOrigin`, `LayerOverlay`, `ScreenSharePriv`, `DockIcon`, `HideToApp`, `A11y`, `Ime`.
- **Reserved (`15..=17`, `CAP_RESERVED_MASK = 0x38000`):** `ExternalPump` (15), `ReduceMotion` (16), `FileDrop` (17). Hosts must not advertise reserved bits until wired in `ui_host_abi.h`.
- Check return values against `has_cap`: e.g., `sh.haptic(...) == sh.has_cap(ui.CAP_HAPTICS)`.
- External textures: `ui.ImageId.external(slot)` + `sh.upload_external(slot, frame.view_of(), w, h, ui.PixelOrder.Bgra8)` gated on `CAP_EXTERNAL_TEX`.

## Multi-Window `Runner` & `Shell` Lifecycle

- `Runner.open<WinId, Msg>()` (native) or `Runner.open_headless<WinId, Msg>(scale)` (tests).
- `Runner.set_quit_policy`:
  - `.LastWindowClosed`: exits when live count hits `0` (or fires `Shell.on_quit` when attached).
  - `.Explicit`: keeps running until `cmds.quit()` or `runner.request_quit()` (never fires `on_quit` on close).
  - `.Ask`: fires `Shell.on_quit` on sole-window `ClosePolicy.Ask` `EV_QUIT` or empty shell.
- `ClosePolicy`: `.Close` (removes & suppresses reopen until omitted from one `shell` turn), `.Hide` (keeps hidden until `visible: false` or omitted), `.Ask` (delivers `Shell.on_close`).
- `Shell.fd(fd, msg)` wakes on read readiness; if the host lacks `watch_fd`, `Runner` degrades to `DEGRADED_FD_WAIT_MS = 4 ms` polling (`ACTIVE_WAIT_MS = 16 ms`, `DEFAULT_IDLE_WAIT_MS = 60_000 ms`; Linux/Windows/headless macOS cap waits at `2,000 ms`).

## Input, Shortcuts & Events

- `v.on_click(move msg)`: attaches to the last declared node in `View.scope`, makes it pointer/keyboard-focusable, replaces prior message; no-op on empty scope, `Scroll`, or text-field `Button`.
- `v.on_input(send)`: `Down` returning `.Send`/`.Take` captures the pointer until matching `Up`/`Cancel`. Non-left presses skip built-in click/drag controls and walk to nearest `on_input` below (stopping at modal blockers). Right/middle button identity in native C/ObjC shells is still pending.
- `v.key(key, mods, msg)`: matches `mods` exactly; loses to `v.on_key` on focused node. Topmost admitted overlay beats base bindings; first admitted base binding in declaration order wins. Use `ui.engine.mac_mods` for host modifier bits (Linux/Windows map Ctrl→Cmd, Super/Win→Ctrl).
- `Window.post_event`: raw `i32` `a`/`b` carry `EV_MOVE`/`EV_DOWN`/`EV_UP` coords, `EV_RESIZE` sizes, and `EV_SCROLL` deltas in 1/16 pt. `HostEvent.input` negates `EV_SCROLL` deltas into `ui.Input.Wheel`; `Input.Wheel` omits modifiers (decode `HostEvent.mods` with `ui.engine.mac_mods`; native Linux sends `0`).

## Layout, Virtual Lists, Memoization & TextField

- `ui.VList.from`: `heights` and `scroll_to` use 1/64-pt list units (`ui.engine.units(pt)`); `view`/`over` are in points. Requires `heights.len() == heads.len()`, `cap < std.u64.MAX`, and `front <= cap && heights.len() <= cap - front`.
- Viewport reads: `v.width()`, `v.height()`, `v.list`, `v.open_list` mark the frame viewport-dependent (disabling synchronous live relayout). Use `v.vp()` to read without setting that flag.
- `v.paint_rect`: only on an open `row`/`col`/`stack` before its first child; adds no layout, hit target, or a11y node.
- `v.begin_memo(key, stamp)` / `v.end_memo(move g)`: `stamp` must cover all inputs and action payloads; only leaf regions of nested memos cache. Skipped when fields, `v.canvas`, drifting canvases, or ancestor-targeting extras appear (`v.editor_in` cancels enclosing memo even when absent).
- Single-line `TextField`: `set`, `paste`, and `commit` normalize via `ui.field_single_line` (tabs and line breaks become spaces; other C0/DEL/C1 dropped). Pre-edit values exceeding `ui.FIELD_HISTORY_BYTES` clear the entire undo stack.
- Two-layer draw bands: base and `overlay: true` each assign ascending 8-bit bands (`0..=ui.engine.MAX_DRAW_BAND`, `255`), preserving `quad -> tri -> image -> stroke -> icon -> glyph` per band.

## `pkg/ui` Motion & `pkg/gpu` Primitives

- Motion: retarget mid-flight springs from current `(x, v)` (`ui.motion`). Text on a spring stays at rest with `TextRun.shifted` so movement is sub-pixel smooth.
- `pkg/gpu` (pure Blood, `caps: []`, zero FFI, `@budget(max_heap_allocs: 0)` on hot paths):
  - `layout.blood`: `RowLayout` (`WEBGPU_ROW_ALIGN = 256`, `WEBGPU_COPY_ALIGN = 4`), `DeviceBox`; invalid alignments/overflows/NaN fail closed (`.None`/`false`).
  - `lease.blood`: `LeaseTracker` matches exact `(epoch, device_gen, serial)` `Fence` values; pass a fresh monotonic `epoch` per tracker incarnation.
  - `ring.blood`: `FrameRing` handles out-of-order completions and idle-only growth.
  - `cache.blood`: `LruIndex.insert` **never evicts implicitly** — check `peek`/`touch`, loop `next_evict`, reclaim via `LeaseTracker.reclaim`, `remove`, then `insert`.
  - `sim/sim.blood`: `provide { Gpu.Sim }` provides `Gpu` + `SimGpuTape` with automatic `SIM_ISSUER_TAG` issuer IDs (passing a moved handle across scopes traps instead of leaking). Does not rasterize render-pass attachment ops or scan index-buffer contents / `base_vertex`.
