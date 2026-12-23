---
name: blood-services-and-caps
description: Use when writing or debugging `workspace.blood` or `package.blood` capability manifests (`caps`, `Grant`, `allow_ffi`, `allow_callbacks`), `service`/`layer`/`bundle`/`provide` wiring, layer stacking or cleanup order, `main` auto-wiring, deterministic test layers, or `catch` guard errors (`service_wiring`, `missing_provider`, `ambiguous_provider`, `provider_cycle`, `layer_captures_borrow`, `invalid_pattern_guard`).
---

# Blood Services, Layers, and Capability Security

Playbook for capability sandboxing, `provide` layer composition, auto-wiring eligibility, and deterministic test seams in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Manifests & Least-Privilege Capabilities

External packages get **zero capabilities by default**. A direct `Dep` receives only what `Dep.caps` lists; transitive packages require `Grant` entries.

```blood
Workspace {
    members: ["app"]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
```

```blood
Package {
    name: "app"
    entry: "app.main"
    deps: [
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
        Dep { name: "bsqlite", source: .Blood, caps: [.Clock, .Fs, .Stdio] }
    ]
    test_caps: [.Clock, .Fs]
}
```

- **Where `grants` live:** in `workspace.blood` if a workspace exists; otherwise in the root `package.blood`. `grants` declared inside a fetched dependency's own manifest **do not apply**, and its `test_caps`/`test_deps` are not fetched.
- **`via` path:** an array starting at your direct dependency name (`["http", "tls.io"]`), never a bare string.
- **Exact capability variants:** `.Fs .Net .Process .Env .Stdio .Tty .Clock .Random .Db .Scheduler` (`caps: []` denies all).
- **FFI deps (e.g. `ui` / `ui.app`):** require `allow_ffi: true` on the direct `Dep` (or a root `Grant { via, allow_ffi: true }`); callbacks go in `allow_callbacks: ["blood_ui_live_relayout_cb"]`. With `allow_ffi: true` on a direct `Dep`, `main` or a test can `provide { ui.WindowHost }` without declaring its own `ffi` block.
- **Shortcut:** run `blood pkg add <name>` to print exact `Dep` and `Grant` lines ready to paste, then `blood pkg lock`.

## Layer Stacking, State & Cleanup

- **Order trap (wrapping layers `layer S.Wrap: S needs { S }`):**
  - **Parameterized calls** (`W(2), W(3)`) stack **left-to-right**.
  - **Bare layer names** stack in a fixed internal order that **ignores** your written order. Use parameterized constructors or nested `provide` blocks whenever wrapping order matters.
- **One `provide` block:** sorts non-wrapping dependencies automatically and drops stateful layers **LIFO**.
- **State capture:** layers accept `view` or `move` state only; capturing a `mut` borrow fails `layer_captures_borrow`.
- **Single-service vs disambiguation:** single-service layers are bare; write `S = L` to disambiguate. Group reusable layers with `bundle B = { A, C }`.
- **`defer` / `errdefer` inside a `layer`:**
  - Each must be **one direct, non-generic call** with **no nested call arguments**.
  - `errdefer` runs only on failure and **cannot fail**.
  - Op overrides may narrow or omit the service op's `fails` row.
- **SQL nested transactions:** inside `sql.tx` / `sql.tx_write`, wrap `needs { sql.Db }` helpers with `provide { sql.InTx(tx.id()) } { ... }` (savepoints), never a second `Db.begin`.

## `service S default L` Auto-Wiring Rules

Default-layer auto-wiring applies **only** when ALL conditions hold:
- Root is a **non-private**, **non-generic**, **parameterless** top-level `main` (or `<ns>.main` with an ASCII-lowercase final namespace segment) — never `Type.main`, never non-`main` helpers (e.g. `fn run_cli()`), never `@export`/`@c_fn`.
- Root package manifest permits the capability (without a manifest: all host caps except `Unsafe`).
- Service is **non-zero-op** (excludes zero-op non-foreign services like `std.mem.Arena`) and never `std.Unsafe`.
- Default layer is non-generic, stateless, parameterless, infallible, has no self type, and has no `defer`/`errdefer` cleanups.
- Tests (`test "..."`) **never** auto-wire host services; always write explicit `provide { ... }`.

## Deterministic Test Layers & Control Services

Fresh state is created per `provide` block:

| Layer (Provider) | Control Service | Use |
|---|---|---|
| `std.sys.MemFs` | `std.r#test.MemFs.new()` (owned) | In-memory filesystem |
| `std.sys.Clock.Test` | `Clock.TestControl` | Steerable fake wall clock |
| `std.sys.Env.Test` | `Env.TestControl` | Fake environment variables |
| `std.sys.Stdio.Capture` | `Stdio.CaptureControl` | Captured stdout/stderr |
| `std.sys.Clock.Fixed`, `Fs.Empty`, `Random.Fixed` | Stateless | Fixed/empty fakes |
| `std.sys.Stdio.{Null,BrokenPipe,Full}` | Stateless | Fault-injection stdio |
| `http.Client.Stub(cfg)` | `ClientStubConfig` | Offline HTTP client (zero host caps) |

```blood
test "clock and stdio" {
    provide { std.sys.Clock.Test, std.sys.Stdio.Capture } {
        std.sys.Stdio.write_out("ok")?
        assert std.sys.Clock.now() >= 0
    }
}
```

## `catch` Guards & Error Wiring

- **`catch` guards must be pure read-only:** no assignment, mutation, `move`, `defer`, `fail`, or `needs` calls (including logging) → `invalid_pattern_guard`. Move logging/effects into the arm body.
- **`SilentCatch` / `EmptyCatchSwallow`:** match enum error variants explicitly; avoid dropping catch-alls or `()`/`""` arms.
- **Diagnostic triage:** see [capability-and-layer-patterns.md](references/capability-and-layer-patterns.md).

## Offline Auditor

Run `python3 scripts/audit_caps.py <dir-or-files>` (zero deps; ignores comments and string literals):
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`string_grant_via`, `block_comment`, `empty_catch_swallow`, `catch_all_unit`).
- Exit `2`: missing, empty, or unreadable target path.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `Grant { via: "http", ... }` | `via` must be an array of path segments (`["http", "tls"]`) |
| Relying on `grants` inside a dependency's `package.blood` | Ignored; declare transitive grants in root `workspace.blood` or `package.blood` |
| Bare wrapping layers expecting left-to-right order | Bare names ignore written order; pass parameters or nest `provide` |
| Logging or mutating state inside a `catch ... if guard` | Fails `invalid_pattern_guard` |
| Expecting `std.mem.Arena`, `std.Unsafe`, or `run_cli()` to auto-wire | Only eligible non-`priv` `main` roots auto-wire eligible default layers |
