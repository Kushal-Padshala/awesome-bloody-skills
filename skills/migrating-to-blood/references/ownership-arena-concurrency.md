# Ownership, Arena, Structured Concurrency, and Effects Reference

Deep rules for `anomalyco/blood` (`v0.0.19`) when migrating complex Rust, Go, or TypeScript modules.

## 1. Zero-RC Ownership Model

- **24-byte buffers on 64-bit**: `buf<T>` is `{ ptr, len, cap }` (`Vec<T>`, `Box<T>` wrap one allocation). `str` is 24 bytes with up to 23 bytes inline (SSO, zero heap allocation).
- **No hidden RC or CoW**: only `Shared<T>`, `Channel<T>`/`Sink<T>`, and `std.sys.Waker` use atomic refcounts.
- **Parameter modes**:
  - `x: T`: read borrow (writing is `cannot_mutate_immutable_borrow`; moving out is `moved_read_param`).
  - `mut x: T`: exclusive borrow; repeat `mut` at call site (dot receiver `mut` is automatic). Can be temporarily emptied inside the body if refilled before every exit (`mut_place_empty`).
  - `move x: T`: takes ownership; repeat `move` at call site. After move, local is `use_after_move` until reassigned.
- **Views and origins**:
  - A view (`let w = v[0]`, `view str`, `[T]`) borrows without keeping the lender alive. Its loan ends at its last use.
  - A live view locks only its place, not sibling fields (`live_view`).
  - A view cannot outlive its lender's block (`view_escapes`).
  - A returned view stays tied to its source; use `-> view str from { a, b }` when bodiless `trait`/`service` ops have multiple lenders.
  - `let tail: view str = s[a..b]` stays zero-alloc; dropping `: view str` may allocate an owned `str` via `str_slice_v2`.
- **Structural traits (never derive `Clone` or write manual `impl`s)**:
  - `@derive(Copy)`: bitwise copy (all fields must be `Copy`; fails `invalid_copy` on `str`/`Vec`/`buf`).
  - `linear struct` / `linear enum`: must be consumed exactly once (`linear_not_consumed`, `linear_copy`). Sealed to its home package, exact stored namespace, and realm — expose `pub` constructors and consuming functions.
  - Plain `<T>` on `fn`, `impl`, and `trait` requires `Discard`. Use `<T: ?Discard>` to accept linear values (e.g., `Vec.new_linear<T>()`, `push_linear`/`pop_linear`, `Vec.drain_with`).
  - `struct`/`enum` headers carry **no** implicit `Discard` (so `Option<std.os.Fd>` already works; `?Discard` is rejected on data headers).
- **Clone-elimination ladder**:
  1. Borrow: `view`, `get_view`, `get_view_str`, `view_of()`, `keys_view()`, `values_view()`, `items_view()`.
  2. Move into a single-caller sink: `Vec.append_move`, `Bytes.from_vec(move v)`, `Bytes.into_str(move b)`, `Map.into_entries()`.
  3. Swap/take: `std.mem.take`, `std.mem.replace`, `std.mem.swap`, `Vec.take`, `Vec.replace`.
  4. Scope-guard push + `truncate(saved)` instead of cloning a scope `Vec`.
  5. Only then `.to_owned()` (on views) / `.to_vec()` (on slices) / `.clone()` (on owners).
  - Never call `.clone()` on `b.to_str()?` (already owns). Never pass `.clone()` to `contains`/`remove`/`shift_remove` (already borrow).

## 2. `std.mem.Arena`

- Syntax: `provide { std.mem.Arena } { ... }` (or `provide { Arena } { ... }`, since `Arena` is `@prelude`). **Never `region { ... }`**.
- Allocation: `let xs: [T] = std.slice.new(n, init)` or `std.ffi.CStr.from_str(...)`.
- Functions returning fresh arena-backed `[T]` declare `needs { std.mem.Arena }`.
- Escape rules: arena slices cannot be returned (`region_escape_return`), assigned to an outer local (`region_escape_assign`), or carried out of a loop via `break`/`continue` (`region_escape_loop_control`).
- Cost: Arena allocations do NOT count against `@budget(max_heap_allocs: ...)`. Freed all at once on every block exit.

## 3. Structured Concurrency (`std.tasks`)

- Effect: `needs { std.tasks.Tasks }`.
- Layers:
  - Production native: `provide { std.tasks.PoolTasks }` (OS thread pool; single-threaded inline fallback with `width() == 1` on `wasm32`).
  - Deterministic VM tests: `provide { std.tasks.Tasks.Deterministic }` (add `std.tasks.SimClock` for virtual time; runs inline natively).
- Combinators:
  - `scope { ... }` / `scope(max_concurrency = N) { ... }`: bounds forked tasks and joins all on exit.
  - `fork { expr }` -> linear `Task<T, E>`: consume with `Task.join(move t) -> Result<T, E>`, `Task.join_ok(move t) -> T` (for `NoError`), or `Task.cancel(move t)`.
  - `let (a, b) = all { e1?, e2? }`: runs concurrently, returns tuple; first failure cancels & joins siblings, then raises.
  - `race { e1, e2 }`: returns first value OR typed failure; cancels & joins siblings.
  - `race_ok { e1, e2 }`: returns first success; failures do not cancel siblings; if all fail, raises first error in source order.
  - `race_n_ok<T, E>(n, max_concurrency) { i => ... }` / `all_n` / `for_n_bounded` / `for_n_unordered`: dynamic-count fan-out.
  - `with_timeout(duration) { ... }`: requests cancellation and joins, then fails `std.tasks.Timeout` (`d <= 0` fails immediately). A deadline needs a concurrent `Tasks` layer and cancellation-aware work; inline fallback or non-interruptible I/O can delay return.
  - `scope_token() -> CancelToken` (`is_cancelled`, `cancel`, `wait`, `wait_timeout`); `CancelSource` (`new`, `share`, `token`, `cancel`, `close`).
- CPU data parallelism:
  - `par_map(items, f)` (order-preserving), `par_for(items, f)` (visits all even if cancelled), `par_map_dynamic(items, chunk_len, f)` (work-stealing), `par_for_chunks_mut(mut items, chunk_len, { idx, mut chunk => ... })` (`chunk_len == 0` traps).
- Thread safety inside `fork` / workers:
  - Captures must be `Shareable` views or plain-bits snapshots; moving non-`Copy`/`linear` outer locals into `fork` is `worker_violation`.
  - Outcomes must be `Portable`.
  - Call `x.share()` on `Shared<T>` inside `fork { ... }`.
  - Move closure calls (like `Shared.with_mutex`) inside `fork { ... }` into a named `fn` (`unsupported:closure`).
  - Foreign calls in workers require `shareable extern service`; Blood services used in `par_map`/`par_for` require `shareable service` (or `std.tasks.Tasks`).
- Cancellation wakes `sleep`, `CancelToken.wait`, `WaitFlag.wait_cancel`, and native `wait_any`. Do not assume it wakes blocked channel operations, `Semaphore.acquire`, or `Latch.wait`; design a close, timed wait, or non-blocking path and test exit ordering.

## 4. `service`, `layer`, `bundle`, and `provide`

- Syntax:
  ```blood
  pub service Greeter default Greeter.Plain {
      fn greet(name: str) -> str
  }

  pub layer Greeter.Plain: Greeter {
      fn greet(name: str) -> str { "hi $name" }
  }

  pub bundle Quiet = { std.sys.Clock.Fixed, Greeter.Plain }
  ```
- Naming: `Service.Impl` (e.g., `std.sys.Net.Live`, `std.sys.Dns.Memory`, `std.sys.Clock.Fixed`).
- Single-service `provide` is bare: `provide { std.sys.Clock.Fixed } { ... }` (use `S = L` only to disambiguate).
- Ordering: inside one `provide { ... }`, distinct services are topologically sorted and stateful layers drop LIFO. Same-service wrapping layers (`layer S.Wrap: S needs { S } { ... .. }`) chain left-to-right above the base (`provide { S.Live, S.Auth, S.Log }` puts `S.Log` closest to the body).
- Forwarding: trailing `..` delegates omitted non-`priv` ops to the outer `S` (single non-foreign Blood service in `needs` only).
- Stateful layers: take `view` or `move` params (`mut` is `layer_captures_borrow`), may declare `fails { ... }`, bind typed `let` steps, and use direct non-generic `defer`/`errdefer` calls (`errdefer` cannot fail). Layer ops may narrow/omit the service op's `fails`, never widen.
- Root authority: only `main`, `test`, or needs-free local-FFI `@export`/`@c_fn` roots can wire host layers; helpers must declare matching `needs { ... }` (`service_wiring`).
- `provide { std.sys.Host }` is lazy and covers `Fs`, `Clock`, `Process`, `Net`, `Unix`, `Dns`, `Poll`, `Signals`, `Env`, `Stdio`, `Tty`, `Random`, and `TlsRoots` — NOT `std.os.Libc` or `std.tasks.*`. Prefer narrow `std.sys.*` services.
- Built-in test layers (fresh state per `provide`): `std.sys.MemFs`, `std.sys.Clock.{Test, Fixed}`, `std.sys.Env.Test`, `std.sys.Stdio.{Capture, Null, BrokenPipe, Full}`, `std.sys.Random.Fixed`, `std.sys.Fs.Empty`, `std.sys.Process.Test`, `std.tasks.Tasks.Deterministic`, `std.tasks.SimClock`.

## 5. Error Handling and Cleanup

- Signature order: `fn f(x: T) -> U needs { S } fails { E } requires cond ensures { r => cond }`.
- `fails { E }`: every error type must satisfy `Discard` (`invalid_error_type`).
- `fail .NotFound`, `fail .Bad(42)`, `fail .Bad { code: 42 }` infer error type from unique `fails` variant.
- `try f()` or `try { ... }` with no `catch` yields `Result<T, E>` (for a single error type).
- `catch` must cover every failure or end with `_ => ?` / `_ => v`. Avoid `SilentCatch` / `EmptyCatchSwallow` warnings. `catch`/`match` guards must be pure and read-only (`invalid_pattern_guard`).
- `defer` runs LIFO on normal exit, `return`, `?`, `fail`, `break`, `continue` (traps skip). `errdefer` runs on failure only and cannot fail. Jumping out of a `defer` (including `?`) is `jump_out_of_defer`.
- Note: `for x in vec` inside `defer { ... }` can trigger `aliased_loop_source` if the enclosing scope mutates `vec` — use an index loop or `while (try vec.pop()).ok() is .Some(x)`.

## 6. Common Migration Diagnostics

| Diagnostic | Meaning / Fix |
|---|---|
| `old_syntax` | `let mut`, `as` cast, or retired form — switch to plain `let`, `.to_u64()`. |
| `moved_read_param` | Read param moved/returned — add `move` or `.clone()`. |
| `live_view` | Write/move conflicts with live view — narrow loan, clone, or split fields. |
| `region_escape_return` | Arena slice escaped `provide { std.mem.Arena }` — return owned value or scan inside block. |
| `second_class_closure` / `unsupported:closure` | Closure stored in local/field or inline inside `fork` — pass directly or wrap in named `fn`. |
| `service_wiring` / `missing_provider` | Missing `needs` on helper or missing layer in `provide`. |
| `layer_captures_borrow` | Layer param used `mut` — use `view` or `move`. |
| `worker_violation` | Non-`Shareable` / moved non-`Copy` capture or non-`Portable` return in `fork`. |
| `linear_not_consumed` | `Fd`, `Shared`, `Channel`, `Sink`, `Task`, or `Mutex` not consumed on every path. |
| `move_from_index` | `move v[i]` — use `Vec.replace`/`Vec.take` or `.clone()`. |
| `untyped_literal` | Add slot type or single literal suffix (`0u64`). |
| `syntax_error` (`region`, `recur`, `/*`) | Use `provide { std.mem.Arena }`, `continue(...)`, `//` comments (`r#region` if identifier). |

## 7. Measure and Tune Hot Paths

- Baseline the source and the Blood port with the same inputs, output checks, machine, and release settings. Compare equivalent arithmetic and error behavior. Interleave multiple runs to reduce noise.
- Use `blood profile ENTRY --alloc` for allocation hotspots and `blood profile ENTRY --heap-live` for retained memory. Use `blood bench -k NAME` for a repeatable kernel benchmark. See the [pinned profiling guide](https://github.com/anomalyco/blood/blob/v0.0.19/docs/guide/perf.md) for flags and interpretation.
- Tune the measured bottleneck: borrow instead of cloning, reserve known capacity, reuse scratch buffers with `.clear()`, and scope arenas to a batch rather than a whole stream so temporary memory is released on each batch exit.
- Measure serial code before adding workers, and use a positive concurrency cap tied to downstream capacity. Measure throughput and tail latency on representative data; lowering the cap can change the winner or whether all work starts, so do not change it silently.
- Re-run parity tests and the same benchmark after each change. Report time and allocations with the workload and compiler version, or state that performance was not measured.
