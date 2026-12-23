# Rust to Blood Migration Reference

Target: `anomalyco/blood` (`v0.0.19`).

## Ownership, Lifetimes, and Borrowing

Rust uses explicit lifetimes (`'a`) and `&` / `&mut` syntax. Blood enforces the same single-writer / many-readers and single-owner rules at **compile time** with **no lifetime parameters** and **no garbage collector** — the checker infers each returned view's origins and each `mut` parameter's modified fields.

| Rust | Blood | Rule / Trap |
|---|---|---|
| `fn f(x: &T)` | `fn f(x: T)` | Bare parameter is a read borrow. |
| `fn f(x: &mut T)` | `fn f(mut x: T)` | Repeat `mut` at call: `f(mut x)`. Dot receiver `mut` is automatic. |
| `fn f(x: T)` | `fn f(move x: T)` | Takes ownership; repeat `move` at call: `f(move x)`. |
| `fn pick<'a>(a: &'a str, b: &'a str) -> &'a str` | `fn pick(a: view str, b: view str) -> view str` | Origins inferred automatically. Add `from { a, b }` only when ambiguous (e.g., bodiless `trait`/`service` ops with multiple lenders). |
| `struct Arg<'a> { p: &'a Place }` | `struct Arg { p: view Place }` | Source stays locked while `Arg` is live (even across move/clone). |
| `let s: &str = &buf[a..b];` | `let s: view str = buf[a..b]` | Keep `: view str` so `byte_slice_with` stays zero-alloc. |
| `Vec<&str>` | `Vec<view str>` | `std.text.split_views` returns `Vec<view str>`. `Vec<str>` owns only. |
| `std::mem::replace(&mut x, v)` | `std.mem.replace(mut x, move v)` | Inside a `mut` param field you can also move out and refill before exit (`mut_place_empty` if left empty). |
| `std::mem::take(&mut x)` | `std.mem.take(mut x)` | Moves out and leaves `Default.default()`. |
| `std::mem::swap(&mut a, &mut b)` | `std.mem.swap(mut a, mut b)` | Disjoint places only. |
| `Box<T>` | `Box<T>` | `Box.new(x)`, `.view()`, `.get()` (`T: std.Clone`), `.set(x)`, `.take()`. |
| `Arc<T>` | `Shared<T>` | `linear` atomic-RC handle. Call `x.share()` inside `fork { ... }`; consume with `Shared.release(move x)`. |
| `Arc<Mutex<T>>` | `Shared<Mutex<T>>` | `Shared.new_mutex(v)`, `Shared.with_mutex(s, { mut v => ... })`, `Shared.try_with_mutex`. Release with `release_mutex` (or `release_mutex_with` for linear `T`). |
| `AtomicU64` + `Ordering` | `std.sync.Atomic<u64>` | Inline `Portable + Shareable`. `Atomic.new(0)`, `.load(.Acquire)`, `.store(v, .Release)`, `.fetch_add(1, .AcqRel)`, `.compare_exchange(exp, des, ok, fail)`. |
| `let mut x = 0;` | `let x: u64 = 0` | `let mut` is rejected (`old_syntax`). |
| `x as u64` / `usize` | `x.to_u64()` / `u64` | No `as`, no `usize`/`isize`. Integer `to_*` widens by source signedness; float `to_*` saturates (NaN -> `0`). |
| `format!("len={}", n)` | `"len=$n"` or `"len=${buf.len()}"` | `$$` escapes `$`. Use `r"..."` for raw strings. |
| `b'a'`, `b"hi"` | `'a'`, `b"hi"` | No `b'x'`; char literal takes slot's integer type (`let c: u8 = 'a'`). `b"hi"` is `[u8; 2]`. |
| `u64::MAX` | `std.u64.MAX` | Dot paths, never `::`. |
| `#[derive(Copy, Clone, Debug, PartialEq)]` | `@derive(Copy, Show, Eq)` | Never derive or `impl` `std.Clone`, `std.Copy`, `std.Discard`, `std.Storable`, `std.Portable`, `std.Shareable`. |
| `HashMap<K, V>` | `Map<K, V>` / `std.SecureMap<K, V>` | `Map` is unseeded (not HashDoS-safe). Use `std.SecureMap` for untrusted keys. Prefer `m.get_view(k)` over cloning `m.get(k)`. |
| `Drop` | `linear struct` + `defer` | Force single consumption via `linear`; clean up via `defer close_quiet(move h)` or `errdefer`. |
| `vec[i]` moved out | `std.Vec.replace` / `std.Vec.take` / `.clone()` | `move v[i]` is `move_from_index`. |
| `iter().filter(...).map(...).collect()` | `[f(x) for x in xs if pred(x)]` or `for` | No `Vec.iter()` / `Map.iter()`. Use comprehensions, `for x in xs`, `for x in mut xs`, `for x in move xs`, or `v.retain { ... }`. |
| `match x { Some(v) => v, None => 0 }` | `match x { .Some(v) => v, .None => 0 }` | Expressions require `.Some(v)` / `Option.Some(v)` / `.None` (never bare `Some`/`None`). |
| `if let Some(v) = x { ... }` | `if x is .Some(v) { ... }` | Early exit: `let .Some(v) = x else { return }`. |
| `Option<T>` / `Result<T, E>` `?` | `-> T fails { E }` + `?` / `??` | On `Option`/`Result` values, `?` early-returns `.None`/`.Err(e)` when the enclosing fn returns that enum. |
| `unsafe { ... }` | Remove or `extern service` | Zero `unsafe` in `.blood`; native FFI requires `ffi: Ffi { symbols: [...] }` in `package.blood`. |
| `#[test]` | `test "name" { assert ... }` | Place in `*_tests.blood`. Use `(seed: u64, mut random: std.Tape)` for property tests. |

## Field-Sensitive Borrowing Advantage

Blood accepts patterns Rust's borrow checker rejects:
- `advance(mut g)` modifies only `g.score`, so a `view` of `g.name` survives the call.
- Returning a `view` from one branch and mutating the source in the other works when no local keeps the `Option`:
  ```blood
  pub fn Names.first_or_add(mut n: Names) -> view str {
      if n.first() is .Some(v) { return v }
      n.vals.push("none")
      n.vals[0]
  }
  ```

## Worked Example: Lifetimes, `tokio::select!`, `trait`, and Arena

**Rust:**
```rust
use tokio::time::{timeout, Duration};

pub trait UserRepo: Send + Sync {
    fn find_name<'a>(&'a self, id: u64) -> Option<&'a str>;
    fn save(&mut self, id: u64, name: String) -> Result<(), String>;
}

pub async fn fetch_fastest<'a>(
    primary: &'a str,
    replica: &'a str,
    buf: &'a [u8],
) -> Result<&'a str, String> {
    let label = format!("len={}", buf.len());
    let winner = timeout(Duration::from_millis(50), async {
        tokio::select! {
            _ = tokio::time::sleep(Duration::from_millis(40)) => primary,
            _ = tokio::time::sleep(Duration::from_millis(10)) => replica,
        }
    })
    .await
    .map_err(|_| label)?;
    Ok(winner)
}

pub fn temp_sum(n: usize) -> u64 {
    let mut tmp = vec![2u64; n];
    tmp.iter().copied().sum()
}
```

**Blood (`v0.0.19`):**
```blood
namespace app.users

@derive(Show)
pub struct RepoError { message: str }

@derive(Show)
pub struct FetchError { message: str }

pub shareable service UserRepo {
    fn find_name(id: u64) -> Option<str>
    fn save(id: u64, move name: str) fails { RepoError }
}

pub fn fetch_fastest(
    primary: view str,
    replica: view str,
    buf: [u8],
) -> str needs { std.tasks.Tasks } fails { FetchError } {
    try {
        with_timeout(std.time.millis(50)) {
            race {
                {
                    let _ = try std.tasks.sleep(std.time.millis(40))
                    primary.to_owned()
                },
                {
                    let _ = try std.tasks.sleep(std.time.millis(10))
                    replica.to_owned()
                },
            }
        }
    } catch {
        std.tasks.Timeout { .. } => fail FetchError { message: "len=${buf.len()}" },
    }
}

pub fn temp_sum(n: u64) -> u64 {
    provide { std.mem.Arena } {
        let xs: [u64] = std.slice.new(n, 2)
        let total: u64 = 0
        for x in xs { total += x }
        total
    }
}

test "fetch_fastest picks replica deterministically" {
    provide { std.tasks.Tasks.Deterministic } {
        let buf: [u8; 3] = b"abc"
        let got = fetch_fastest("primary", "replica", buf)?
        assert got == "replica"
    }
}

test "temp_sum sums arena slice" {
    assert temp_sum(4) == 8
}
```

Key shifts made:
- `UserRepo` becomes a `shareable service` because it is an I/O boundary and the Rust contract allowed cross-thread use; `find_name` returns `Option<str>` (owned) because a `service` op cannot lend internal store storage across layers without a `from` lender param.
- `'a` lifetimes disappeared; `view str` and `[u8]` keep borrowing zero-copy.
- `async`/`.await`/`tokio::select!`/`timeout` became `needs { std.tasks.Tasks }` + `with_timeout` (keyword, NOT `std.tasks.with_timeout`) + `race`. Format the timeout message only on the timeout path.
- Returned `str` via `.to_owned()` rather than `view str` because `fork`/`race` worker arms require `Portable` outcomes (keep `view str` for same-scope borrowed text).
- Scratch `vec![2u64; n]` became `provide { std.mem.Arena } { let xs: [u64] = std.slice.new(n, 2) ... }`; the `u64` scalar escapes cleanly while `xs` stays inside the arena block (`region_escape_return`).

## Traits vs Services Checklist

- Keep as `trait`: pure value contracts (`Eq`, `Ord`, `Hash`, `Show`, domain math/encoding).
  - Plain `<T>` on `fn`/`trait`/`impl` requires `Discard`; add `<T: ?Discard>` for linear values.
  - Blanket `impl<T> Trait for T` is forbidden (`blanket_impl`); write a generic helper `fn Trait.helper<T: Bound>(x: T)` or default method instead.
  - Orphan rule applies (`orphan_impl`).
- Convert to `service` + `layer`: clocks, filesystems, HTTP clients, databases, loggers, queues, repos, anything mocked in tests.
  - Use `shareable service` when called inside `fork` / `par_map` / `par_for`.
