# Capability, Layer & Diagnostic Reference (`v0.0.19`)

Source: `anomalyco/blood` `v0.0.19` `docs/guide/effects.md`, `docs/guide/packages.md`, `docs/guide/testing.md`, `skills/blood/references/traps.md`, and `skills/blood/references/errors.md`.

## Capability Set

| Variant | Grants |
|---|---|
| `.Fs` | Filesystem access (`std.sys.Fs`) |
| `.Net` | Network sockets and DNS (`std.sys.Net`) |
| `.Process` | Child process spawning |
| `.Env` | Process environment and argv (`std.sys.Env`) |
| `.Stdio` | Standard streams (`std.sys.Stdio`) |
| `.Tty` | Terminal control |
| `.Clock` | Wall/monotonic clock (`std.sys.Clock`) |
| `.Random` | Entropy source (`std.sys.Random`, `std.SecureMap.new()`) |
| `.Db` | Database capability |
| `.Scheduler` | Task scheduler (`std.tasks.PoolTasks`) |

`std.sys.Host` is roots-only and lazy, and **excludes** `std.os.Libc` and `std.sys.Caps` (`caps_snapshot()`).

## Manifest Precedence

- No `caps` field on a package: may use whatever its `needs` add up to.
- Explicit `caps: []`: allows none.
- Workspace member dependency: both your `caps` and its `Dep.caps` must cover what it declares and passes on.
- External dependency: gets nothing unless `Dep.caps` lists it.
- Transitive external dependency: needs `Grant { via: ["direct", "transitive"], caps: [...] }` in `workspace.blood` (when present) or root `package.blood`.
- FFI external dependency: `Dep { allow_ffi: true, allow_callbacks: [...] }` or root `Grant { via, allow_ffi: true }`.
- Unwired binary entries may list only `extern service`s in `needs`.

## Auto-Wiring Eligibility Matrix

| Candidate | Auto-Wires `default L`? | Reason |
|---|---|---|
| `pub fn main()` (non-generic, no params) | YES (if layer eligible) | Eligible root within manifest ceiling |
| `pub fn apps.main()` (lowercase last segment) | YES (if layer eligible) | Eligible namespace root |
| `priv fn main()` | NO | Private root excluded |
| `Type.main()` | NO | Associated function excluded |
| `fn run_cli()` | NO | Not a `main` capability root |
| `@export("main") pub fn main()` | NO | Needs-free local-FFI export rule applies |
| `test "..."` | NO | Tests must write explicit `provide { ... }` |
| `std.mem.Arena` | NO | Zero-op non-foreign service |
| `std.Unsafe` | NO | Never auto-wired |
| Layer with `defer` / `errdefer` / state / params / generics / `fails` | NO | Default layer must be pure, stateless, parameterless, infallible, no self type, no cleanups |

## `effects` & `provide` Diagnostic Codes

| Code | Cause | Fix |
|---|---|---|
| `service_wiring` | `provide` capability fn cannot hold, or missing provider | Add `needs { S }` on helper or `provide` at root |
| `missing_provider` | Layer needs unprovided service | Add to same `provide { ... }` or `needs` one level up |
| `ambiguous_provider` | Two providers supply same service | Keep one or disambiguate with `S = L` |
| `provider_cycle` | Cyclic layer dependencies | Break the dependency cycle |
| `layer_service_mismatch` | Layer provided for wrong service | Match layer's target service |
| `layer_captures_borrow` | Layer captures `mut` borrow | Pass `view` or `move` owned state |
| `effect_kind_mismatch` | Non-service inside `needs { ... }` | Name a `service` or `bundle`, never a layer/value/fn |
| `unhandled_failure` | Failure omitted from `catch` and `fails` | Catch or add to `fails` |
| `undeclared_failure` | `fail` type absent from `fails` | Add error type to `fails` |
| `unreachable_catch_arm` | Arm covers impossible failure | Delete arm or fix body |
| `invalid_pattern_guard` | Side effect / `mut` / `move` / `defer` / `fail` / `needs` in guard | Move effect into arm body |
| `invalid_error_type` | `fails` entry is not struct/enum satisfying `Discard` | Use a `Discard` struct or enum |
| `jump_out_of_defer` | `?` / `return` / `break` inside `defer` action | Let defer action fall through |
| `dbg_in_external` | `dbg(...)` in external dependency | Accept `needs { std.Log }` instead |

## `http` & `sql` Service Wiring Gotchas

- `http.Client` is `shareable`; provide `http.ClientFetch(cfg)` (fresh connection per request), `http.Client.Reactor(cfg)` (pooling/keep-alive/streaming), or `http.Client.Stub(cfg)` (offline). Defaults refuse cleartext `http://` (`allow_http: true`) and private IPs (`allow_private_ips: true`); dialer is IPv4-only.
- `http.Exchange` is non-`shareable`.
- `sql.sqlite.Open(path, options)` provides both `sql.Db` and `Sqlite`; `sql.sqlite.Memory` / `MemoryWith` need no `std.sys.Fs`. Inside `sql.tx` / `sql.tx_write`, forward helpers via `provide { sql.InTx(tx.id()) }`.
