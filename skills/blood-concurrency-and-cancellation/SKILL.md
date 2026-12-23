---
name: blood-concurrency-and-cancellation
description: Use when writing or debugging Blood structured concurrency (`std.tasks`, `scope`, `fork`, `all`, `race`, `race_ok`, `with_timeout`, `CancelToken`), channels and sync primitives (`Channel`, `Sink`, `Semaphore`, `Latch`, `WaitFlag`, `Mutex`, `Shared`), parallel loops (`par_map`, `par_for_chunks_mut`), `PoolTasks` slot starvation, `unsupported:closure` in `fork`, `worker_violation`, or deterministic fiber tests (`Tasks.Deterministic`, `SimClock`, `--engine vm`).
---

# Blood Concurrency and Cancellation

Playbook for deadlock-free, cancellation-safe structured concurrency in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Combinator Selection

| Combinator | On First Success | On First Typed Failure | Sibling Cancellation |
|---|---|---|---|
| `all { a?, b? }` | Waits for all | Cancels & joins siblings, then raises | On failure only |
| `race { a?, b? }` | Returns winner | Returns typed failure | Immediately on first value OR error |
| `race_ok { a?, b? }` | Returns first success | Ignores until all fail, then returns first error | On success only (failures do NOT cancel siblings) |
| `with_timeout(d) { ... }` | Returns body value | Fails `std.tasks.Timeout` (`d <= 0` immediately) | Cancels & joins; needs concurrent `Tasks` to unblock |

Use `race_ok` (never `race`) for redundant replica calls where a fast error from replica A must not abort replica B.

## Cancellation Wakeup Matrix (Critical Trap)

`CancelToken.cancel()` does **NOT** wake every blocking primitive:

| Primitive Call | Woken by `CancelToken.cancel()`? | Safe Replacement When Cancellable |
|---|---|---|
| `sleep` | YES | Safe as-is |
| `CancelToken.wait` | YES | Safe as-is |
| `WaitFlag.wait_cancel` | YES | Safe as-is |
| `wait_any` | YES (native); **NO on VM fibers** | Use timeouts or `WaitFlag.wait_cancel` if running `--engine vm` |
| `Channel.recv` | **NO** | Use `recv_timeout` or close the channel |
| `Semaphore.acquire` | **NO** | Use `acquire_timeout` |
| `Latch.wait` | **NO** | Use `wait_timeout` |
| `Channel.send` | **NO** | Use `try_send` (check `.Err(.Full { item })` / `.Err(.Closed { item })`) or close the channel |

## `fork`, `Shared<T>`, and Closure Traps

- **`unsupported:closure` inside `fork { ... }`:** inline closure calls such as `Shared.with_mutex(metrics) { mut m => m.count += 1 }` directly inside `fork { ... }` fail with `unsupported:closure` (closures are second-class). Extract the call into a named `fn`.
- **Linear `Shared<T>` sharing:** call `metrics.share()` inside `fork { ... }` (and release with `Shared.release_mutex` / `Shared.release` / `Shared.release_atomic`).
- **Shareable boundary:** workers reach only `shareable` services and state (`Mutex`, `Atomic`, `Shared`); non-shareable state fails `worker_violation`.

```blood
fn bump_metric(m: std.sync.Shared<u64>) {
    std.sync.Shared.with_mutex(m) { mut count =>
        count += 1
    }
}

fn spawn_bump(metrics: std.sync.Shared<u64>) -> () needs { std.tasks.Tasks } {
    std.tasks.scope {
        let t = std.tasks.fork { bump_metric(metrics.share()) }
        std.tasks.Task.join_ok(move t)
    }
}
```

## Parallel Loops & `PoolTasks` Slot Lending

- **`par_for_chunks_mut(items, chunk_len, f)`:**
  - `chunk_len == 0` **traps**.
  - Cancellation skips **no** chunk (`par_for` also visits all items even if cancelled).
  - For cancellable parallel work, check `token.is_cancelled()` explicitly or use `scope(max_concurrency = N)` with `fork`.
- **Slot lending vs pool starvation inside `PoolTasks`:**
  - **Lends slot while waiting:** `std.sync.Channel`, locks, and most `std.sys` I/O.
  - **Does NOT lend slot (starves pool):** most `std.os` calls, `Bytes.read_from_fd`, and C `extern service` calls.
- **`std.sys.Net.send` on non-blocking sockets:** can send partial bytes and fail `WouldBlock` without reporting progress; use `send_from` instead.

## Bounded Channel Pipeline Deadlock Rule

1. Close **input** channels (or drop/release all `Sink` handles with `Sink.release(move s)`) **before** joining consumers.
2. Close **output** channels (or drain concurrently) **before** joining blocked senders on bounded outputs.
3. Remember `Channel.close(ch)` wakes waiters but **keeps** the linear handle; consume it with `Channel.release(move ch)`, `close_drain(move ch) { move item => ... }`, or `into_vec(move ch)`.

## Deterministic Fiber Testing

- Provide `std.tasks.Tasks.Deterministic` + `std.tasks.SimClock` for virtual-time fiber tests.
- Run with `blood test --engine vm` (tape and fiber tests require the VM engine).
- For stateless concurrency schedule exploration, use `pkg/verify` (`conc.blood`: `ConcVerdict`, `ConcFailure`, `shrink_choices` over `Vec<u16>` schedule choices).

Full reference matrix: [cancellation-and-channel-patterns.md](references/cancellation-and-channel-patterns.md).

## Offline Auditor

Run `python3 scripts/audit_concurrency.py <dir-or-files>` (zero deps; ignores comments and string literals):
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`par_for_chunks_zero`, `closure_in_fork`).
- Exit `2`: missing, empty, or unreadable target path.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `race` for redundant replicas | A fast failure cancels the healthy sibling; use `race_ok` |
| `ch.recv()` / `sem.acquire()` / `latch.wait()` in a cancellable loop | Never wakes on `CancelToken.cancel()`; use `_timeout` or close |
| `Shared.with_mutex(...) { ... }` inline inside `fork { ... }` | Hits `unsupported:closure`; wrap in a named `fn` |
| Calling `std.os.*`, `Bytes.read_from_fd`, or C calls across `PoolTasks` | Holds the worker slot and starves other tasks |
| Expecting `par_for` / `par_for_chunks_mut` to honor cancellation | Both run every item/chunk even when cancelled |
| Leaving `Channel` open while joining a blocked consumer/sender | Guaranteed deadlock on bounded queues |
