---
name: migrating-to-blood
description: Use when porting, translating, rewriting, or migrating Rust, Go, or TypeScript code into Blood (.blood), including ownership/lifetimes, async runtimes, goroutines/promises, traits/interfaces, DI, or arena allocation, or when fixing migration errors in .blood files.
license: MIT
metadata:
  target-language: blood
  blood-snapshot: v0.0.19
  upstream: https://github.com/anomalyco/blood
---

# Migrating Rust, Go, and TypeScript to Blood

Blood (`anomalyco/blood`, pre-alpha `v0.0.19`) is a systems language with **compile-time ownership checking**, **no garbage collector**, **no lifetime parameters**, **no hidden reference counts on buffers**, **structured concurrency (`std.tasks`)**, and **compile-time resolved `service`/`layer` effects (`needs`/`provide`)**.

> **Pre-alpha warning:** Blood has no backward compatibility before 1.0. Verify live stdlib signatures with `blood map --sig 'std.*'` and `blood show --docs <sym>` when a Blood toolchain is available. Crypto (`std.crypto`, `pkg/bls`, `pkg/jwt`, `pkg/secp256k1`) and TLS (`pkg/tls`) are unaudited — do not migrate production crypto/TLS onto them.

## Do Not Confuse Blood Syntax

Agents routinely hallucinate Rust syntax or an older algebraic-effects dialect. Never emit the right column:

| Write this (`anomalyco/blood` `v0.0.19`) | Never write this |
|---|---|
| `service S { fn op(...) }` / `layer S.Live: S` / `needs { S }` / `provide { S.Live } { ... }` | `effect S { op ... }` / `perform S.op()` / `handle` / `/ { S }` |
| `provide { std.mem.Arena } { let xs: [u64] = std.slice.new(n, 0) ... }` | `region { ... }` |
| Compile-time origin inference (`view T`, `mut`, `move`, `from { a, b }`) | `'a` lifetimes, generational references, `&T`, `&mut T`, `Rc`/`RefCell` |
| `let x: u64 = 0` (`let` is mutable by default; `x += 1`) | `let mut x = 0` |
| `f(mut x)`, `f(move x)` (repeat mode at call site; dot receiver `mut` automatic) | `f(&mut x)`, `f(&x)` |
| `u64` (Blood has no `usize`/`isize`) and `x.to_u64()` | `usize`, `isize`, `x as u64` |
| `str` (24B owned, <=23B inline SSO) and `view str` | `String`, `&str`, `string` |
| `fn f(x: T) -> U needs { S } fails { E }` | `needs`/`fails` before `-> U`, `async fn`, `Future<T>`, `Promise<T>` |
| `.Some(x)`, `.None`, `.Ok(x)`, `.Err(e)`, `fail .NotFound` | bare `Some(x)`/`None`/`Ok(x)`/`Err(e)` in expressions, `MyErr.NotFound` |
| `namespace a.b` + dot paths (`std.sys.Fs`, `Vec.with_capacity`) | `use`/`import`/`require`, `::` paths |
| `xs.filter { x => x.ok }`, `retry() { ... }`, `{ => ... }`, `A -> B` | `\|x\| x.ok`, `\|\| { ... }`, `\|A\| -> B`, `(x) =>` for untyped args |
| `//` and `///` comments, omit `;` | `/* ... */` block comments, trailing semicolons |
| `pub` exported items/fields, `priv` hidden helpers/fields | bare new local helpers |
| `@derive(Copy, Eq, Ord, Hash, Show, Default)` (`.clone()` is built in) | `@derive(Clone)`, `impl std.Clone`, `impl std.Copy`, `copy struct` |
| `std.tasks.Tasks` + `scope`/`fork`/`all`/`race`/`race_ok`/`with_timeout` | `tokio::select!`, `go func()`, `Promise.race()`, `AbortController` |

## Migration Workflow

1. **Capture the source contract** before writing Blood. Use existing tests or record representative inputs and expected outputs, error cases, and side effects. For concurrent code, pin down what wins (first completion or first success), which work is cancelled, and which cleanup must finish before return.
2. **Load only the relevant reference**:
   - Rust → [Rust to Blood](references/rust-to-blood.md)
   - Go → [Go to Blood](references/go-to-blood.md)
   - TypeScript → [TypeScript to Blood](references/ts-to-blood.md)
   - Ownership, arenas, effects, concurrency, or hot paths → [Ownership, arena, and concurrency](references/ownership-arena-concurrency.md)
3. **Design boundaries first**: Keep pure transformations free of `needs`. Put injectable I/O, clock, randomness, HTTP, and repositories behind `service` + `layer`. Separate typed failures from traps, and plan ownership and cleanup for each linear value on success, error, and cancellation.
4. **Port one behavior at a time**: Preserve the contract before changing allocation or scheduling. Check version-sensitive APIs with the target toolchain; if unavailable, use the [upstream skill at the pinned version](https://github.com/anomalyco/blood/tree/v0.0.19/skills/blood). Call out any intentional changes, such as more aggressive cancellation or stricter overflow checks.
5. **Validate**:
   - Run the [offline checker](scripts/check_migration.py) on the changed files or a source directory. Resolve blocking findings (exit `1`), review slice advisories separately, and fix input errors (exit `2`):
     ```sh
     python3 "<skill-dir>/scripts/check_migration.py" path/to/file.blood
     ```
   - With the Blood CLI, record `blood --version` and run focused `blood test` cases from the target project. For races, use a deterministic layer and cover early failure, success, timeout, and loser cleanup as applicable. Finish with `blood check` and `blood lint` (plus `blood build` for binaries).
   - The offline checker is heuristic, not a parser or an ownership check. Report only checks that ran.
6. **Optimize against a baseline** if performance matters: compare equivalent workloads in release mode, profile a hotspot, and change one thing at a time. Re-run parity tests and report measured time or allocation changes, not assumed speedups.

## Master Mapping Matrix

| Concept | Rust | Go | TypeScript | Blood (`v0.0.19`) |
|---|---|---|---|---|
| Read borrow | `&T`, `&'a T` | value / read-only `*T` | read param | `x: T` (bare borrow) |
| Exclusive borrow | `&mut T` | `*T` (mutating method) | mutable object param | `mut x: T` (call: `f(mut x)`) |
| Ownership transfer | `T` (move) | convention / close | ownership convention | `move x: T` (call: `f(move x)`) |
| Borrowed text / slice | `&str`, `&[T]` | `string`, `[]T` | `string` / `Uint8Array` | `view str`, `[T]`, `mut [T]` |
| Owned text / vec | `String`, `Vec<T>` | `string`, `[]T` | `string`, `T[]` | `str`, `Vec<T>`, `std.bytes.Bytes` |
| Return borrow origin | `fn f<'a>(a: &'a T) -> &'a U` | N/A (GC) | N/A (GC) | `fn f(a: view T) -> view U` (`from { a, b }` if ambiguous) |
| Arena / scratch slice | `bumpalo` / scratch `Vec` | pool / slice | short-lived array | `provide { std.mem.Arena } { let xs: [T] = std.slice.new(n, init) ... }` |
| Heap single owner | `Box<T>` | `*T` | object | `Box<T>` (`Box.new(x)`, `.view()`, `.get()`, `.take()`) |
| Shared across tasks | `Arc<T>`, `Arc<Mutex<T>>` | pointer + `sync.Mutex` | shared closure / worker | `linear` `Shared<T>`, `Shared<Mutex<T>>`, `Atomic<T>` (`x.share()` in `fork`) |
| Channel | `mpsc` / `crossbeam` | `chan T` | async queue | `linear` `std.sync.Channel<T>` / `Sink<T>` |
| Structured fan-out | `tokio::join!` / `JoinSet` | `errgroup` / `WaitGroup` | `Promise.all` | `all { ... }`, `scope { fork { ... } }`, `all_n` |
| Race / first winner | `tokio::select!` | `select { case ... }` | `Promise.race` / `Promise.any` | `race` for first value or failure; `race_ok` / `race_n_ok` only for first success. Verify readiness and loser cancellation semantics. |
| Timeout / cancel | `tokio::time::timeout` + token | `context.WithTimeout` | `AbortController` + `setTimeout` | `with_timeout(d) { ... }`, `scope_token()`, `CancelSource` |
| CPU parallelism | `rayon::par_iter` | worker pool goroutines | worker threads | `par_map`, `par_for`, `par_for_chunks_mut`, `par_map_dynamic` |
| Effect / DI interface | `Arc<dyn Repo>` / generic `R: Repo` | `interface` injected in struct | DI `interface` in constructor | `service Repo` + `layer Repo.Live: Repo` + `needs { Repo }` + `provide` |
| Data polymorphism | `trait Eq`, `trait Foo` | small value `interface` | structural `interface` | `trait` + `impl` / `@derive(...)` (`==` -> `std.Eq`, `<` -> `std.Ord`) |
| Recoverable error | `Result<T, E>` + `?` | `(T, error)` | `throw` / `try..catch` | `-> T fails { E }`, `?`, `??`, `try { ... } catch { ... }` |
| Optional value | `Option<T>` | `(*T, bool)` / zero | `T \| undefined \| null` | `Option<T>` (`.Some(x)`, `.None`, `??`, `if x is .Some(v)`) |
| Cleanup on exit | `Drop` / scopeguard | `defer f.Close()` | `try { } finally { }` | `defer action` (LIFO; skips traps), `errdefer action` (failure only) |
| Test fakes | mockall / trait stub | fake interface struct | jest mock / DI stub | `provide { std.sys.MemFs, std.sys.Clock.Fixed, std.tasks.Tasks.Deterministic }` |

## Decision Rule: `service`/`layer` vs `trait`/`impl`

- **Use `service` + `layer`** when the abstraction performs I/O, reads clock/env/randomness, holds stateful resources, represents an application boundary/repository, or gets swapped in tests with `provide { ... }`.
- **Use `trait` + `impl`** when abstracting over pure data types (comparison, serialization, math/formatting, generic containers). Never put undeclared `needs` on a `trait` `impl`.

## High-Frequency Gotchas

- **Borrow string slices explicitly**: use `let tail: view str = s[a..b]` when the result need not own its storage; keep it owned when it must outlive `s`.
- **No `+` on `str`**: use `"$a$b"`, `"${expr}"`, or `s.push(t)`. `s.trim()` already returns an owned `str`.
- **Silent-clone defaults**: `Vec.get(i)`, `Map.get(k)`, `Vec.slice`, `Vec.filter`, `Map.keys` clone! Prefer `get_view`, `get_view_str`, `v[i]`, `v.view_of()[a..b]`, `v.retain { ... }`, `m.keys_view()`, `m.for_each`.
- **Unseeded maps**: `std.Map`, `std.Set`, and `std.OrderedMap` are NOT HashDoS-safe; use `std.SecureMap` for untrusted keys (needs `std.sys.Random`).
- **Second-class closures**: closures cannot be stored in locals or struct fields. Inside `fork { ... }`, move closure calls (like `Shared.with_mutex`) into a named `fn`. In `if`/`while`/`for` headers, parenthesize trailing-brace closures: `if (xs.any { x => x > 0 }) { ... }`.
- **Zero-arg closures**: write `retry() { refresh() }` or `schedule({ => refresh() })` — bare `retry { refresh() }` is rejected.
- **`move v[i]` is forbidden (`move_from_index`)**: use `std.Vec.replace(mut v, i, move x)`, `std.Vec.take(mut v, i)`, or `.clone()`.
- **`for x in mut xs` forbids aliasing `xs`**: do not mutate or pass `mut xs` inside the loop (`aliased_loop_source`). `Map` has no `for x in m`; use `m.for_each`.
- **`std.os.args()[0]` is the first user argument**, not the program name.
- **No guaranteed tail-call elimination**: replace unbounded recursion/state machines with `loop (state = init) { ... continue(next) }`.
- **Checked arithmetic in dev AND release**: `+ - *`, unary `-`, `/ 0`, and shifts `>= width` trap. Use `@overflow(wrap)` or `.wrapping_add` / `.checked_add` intentionally.
- **Explicit error handling in `main`**: `pub fn main() -> u8` returns exit status; wrap body in `try { ...; 0 } catch { e => { std.sys.Stdio.eprintln("$e"); 1 } }`.
- **Zero `unsafe` in `.blood`**: never emit `unsafe` blocks for normal porting; FFI goes through `extern service` and `package.blood` `ffi: Ffi { ... }`.
- **Never write `// hand:` comment stamps** on clones; use the clone-elimination ladder or leave code clean.

## Output Format for Migrations

When delivering a migrated file or snippet:
1. Lead with valid `.blood` code (`namespace`, `pub`/`priv`, idiomatic Blood).
2. List non-obvious semantic changes (e.g., `trait` → `service`, `Arc<Mutex<T>>` → `Shared<Mutex<T>>`, first completion → first success, checked overflow, `SecureMap`).
3. Include a `test "..." { provide { ... } { ... } }` block showing deterministic testing when effects or concurrency are involved.
4. Report the offline checker, compiler/test status, and any measured performance change. Mark checks and benchmarks that did not run.
