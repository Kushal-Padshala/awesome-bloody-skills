# Cancellation, Channel & Concurrency Reference (`v0.0.19`)

Source: `anomalyco/blood` `v0.0.19` `docs/guide/concurrency.md`, `skills/blood/references/traps.md`, and `pkg/verify/README.md`.

## Providers & Engines

| Provider | Execution Model | Engine Notes |
|---|---|---|
| `std.tasks.PoolTasks` | OS thread pool (`BLOOD_THREADS` sets width; query `std.tasks.Tasks.width()`) | Native & VM |
| `std.tasks.Tasks.Deterministic` | Deterministic fibers | Requires `blood test --engine vm` |
| `std.tasks.SimClock` | Virtual clock paired with `Tasks.Deterministic` | Requires `blood test --engine vm` |

## Scoped Concurrency Primitives

- `scope { ... }` / `scope(max_concurrency = N) { ... }`: bounds live children and joins all on exit. A `fork` waiting for a slot may execute a queued child inline.
- `fork { expr }`: returns linear `Task<T, E>`. Consume with `Task.join(move t) -> Result<T, E>`, `Task.join_ok(move t) -> T` (infallible), or `Task.cancel(move t)` (scope still joins).
- `scope_token() -> CancelToken`: `is_cancelled()`, `cancel()`.
- `CancelSource`: `new()`, `token()`, `share()`, `cancel()`, `close()`.
- `with_timeout(std.time.seconds(1)) { ... }`: cancels and joins, then fails `std.tasks.Timeout`; `d <= 0` fails immediately. Requires concurrent `Tasks` to cancel blocked work.

## `std.sync` Primitives

| Primitive | Linearity & Ownership | Key Trap |
|---|---|---|
| `Atomic<T>` | Inline `Portable + Shareable` int/bool; `Shared.new_atomic<u64>(0)` escapes | Borrow across scoped `fork`; use `Ordering.{Relaxed,Acquire,Release,AcqRel,SeqCst}` |
| `Mutex<T>` | Inline linear zero-heap lock | Re-entry/poison trap; failure unlocks; `m.with { mut v => ... }` |
| `Shared<T>` | Linear atomic-RC | Call `x.share()` inside `fork`; extract `with`/`with_mutex` into a named `fn` |
| `Channel<T>` | Linear MPMC FIFO (`cap == 0` is unbounded) | `close(ch)` keeps handle; consume with `release`, `close_drain`, or `into_vec` |
| `Sink<T>` | Linear producer handle (`ch.sink()`, `Sink.share(s)`) | Last `Sink.release(move s)` closes channel and wakes waiters |
| `WaitFlag` | No fd needed (`new`, `notify_all`, `wait_timeout`, `wait_cancel`, `close`) | Always `WaitFlag.close(move f)` |

## Channel Non-Blocking vs Blocking Returns

- `ch.try_send(move item)`: `.Ok(())`, `.Err(.Full { item })`, `.Err(.Closed { item })`.
- `ch.try_recv()`: `.Ok(item)`, `.Err(.Empty)`, `.Err(.Closed)`.
- `ch.send(move item)`: blocks (NOT woken by `CancelToken.cancel()`).
- `ch.recv() -> T fails { ChannelClosed }`: blocks until item or closed-empty (NOT woken by `CancelToken.cancel()`).

## `par_*` Helpers

- `par_map(items, f) -> Vec<U>`: preserves order.
- `par_for(items, f)`: visits all items even if cancelled.
- `par_map_dynamic(items, chunk_len, f)`: work-stealing dynamic chunks.
- `par_for_chunks_mut(items, chunk_len, f)`: `(chunk_index, disjoint mut slice)`; `chunk_len == 0` traps; ignores cancellation.

## `PoolTasks` Blocking Behavior

- Lends slot while waiting: `std.sync.Channel`, locks, most `std.sys` I/O.
- Pins slot (starves workers): most `std.os` calls, `Bytes.read_from_fd`, C `extern service` calls.
- Non-blocking socket writes: `std.sys.Net.send` may partially write and fail `WouldBlock` without reporting count; use `std.sys.Net.send_from`.
