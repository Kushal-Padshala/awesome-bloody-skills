# Go to Blood Migration Reference

Target: `anomalyco/blood` (`v0.0.19`).

## Core Conceptual Shifts

Go relies on garbage collection, implicit structural interfaces, goroutines, channels, `context.Context`, and `(T, error)` returns. Blood replaces these with compile-time ownership, explicit `service`/`layer` effects, structured concurrency (`std.tasks`), `CancelToken`, and `fails { E }`.

| Go | Blood | Rule / Trap |
|---|---|---|
| `type Clock interface { Now() int64 }` | `pub service Clock { fn now() -> i64 }` | Use `service` for I/O/env/clock/DI boundaries; `trait` for pure data polymorphism. |
| `struct { mu sync.Mutex; items map[K]V }` | `std.sync.Mutex<Map<K, V>>` (or `Shared<Mutex<...>>`) | Zero-heap inline lock; no forgotten `Unlock()`. `m.with { mut map => ... }`. |
| `s.mu.Lock(); defer s.mu.Unlock()` | `s.with { mut inner => ... }` | Automatically unlocks on normal exit and failure (`fail`/`?`); re-entry/poison traps. |
| `context.Context` passed everywhere | `needs { std.tasks.Tasks }` + `std.tasks.scope_token()` | Do not thread a `ctx` parameter through pure functions. Use `std.tasks.CancelSource` for explicit manual cancellation. |
| `context.WithTimeout(ctx, d)` | `with_timeout(d) { ... }` | Keyword (not `std.tasks.with_timeout`). Cancels and joins body, then fails `std.tasks.Timeout`. |
| `go func() { ... }()` | `scope { let t = fork { ... } ... }` | Every task belongs to a lexical scope and joins before exit; `Task<T, E>` is `linear` (`Task.join(move t)` / `Task.join_ok(move t)` / `Task.cancel(move t)`). |
| `make(chan T, cap)` | `std.sync.Channel.new<T>(cap)` | `cap == 0` is **unbounded** in Blood (unlike Go's unbuffered rendezvous channel!). `Channel<T>` is `linear`. |
| `ch <- v` / `v := <-ch` | `ch.send(move v)` / `ch.recv()?` | `recv` fails `std.sync.ChannelClosed`. Non-blocking: `try_send` / `try_recv`. |
| `close(ch)` | `Channel.close(ch)` | Borrows `ch` so live `Sink<T>` producers see `Closed` while draining. Release handle with `Channel.release(move ch)` or `close_drain`. |
| `select { case v := <-a: ... case v := <-b: ... }` | `race { ... }` / `race_ok { ... }` | `race` takes first value OR typed error, cancels/joins siblings. `race_ok` takes first success. |
| `errgroup.WithContext` | `all { ... }` / `all_n(n, max, { i => ... })` | First failure cancels and joins siblings, then raises in caller's `fails`. |
| `sync.WaitGroup` + worker pool | `scope(max_concurrency = N) { ... }` or `par_for` / `par_map` | No manual `Add`/`Done`/`Wait`. |
| `(T, error)` + `if err != nil { return ..., err }` | `-> T fails { MyError }` + `?` | Error types must satisfy `Discard` (`struct`/`enum`). Uncaught failures cannot compile (`unhandled_failure`). |
| `errors.New("msg")` | `@derive(Show) struct MyError { message: str }` | Closed typed failure sets; match by type/variant in `catch`. |
| `defer f.Close()` | `defer std.sys.Fs.close_quiet(move fd)` | Runs LIFO on structured exits (`return`, `?`, `fail`, `break`, `continue`). Traps skip `defer`. |
| `os.Create(p)` / `f.WriteString(s)` | `std.sys.Fs.open(p, .Truncate)?` / `write_all(fd, s)?` | Needs `needs { std.sys.Fs }`, fails `{ std.sys.IoError }`. `fd` is `linear std.os.Fd`. |
| `[]byte` / `bytes.Buffer` | `[u8]` / `Vec<u8>` / `std.bytes.Bytes` | `Bytes` is the growable byte buffer (`push_byte`, `push_str`, `push_bytes`, `to_str`). |
| `map[string]string` | `Map<str, str>` / `std.SecureMap<str, str>` | `Map` is unseeded (HashDoS risk for untrusted keys). `m.get_view(k)` borrows; `m.get(k)` clones. |
| `for k, v := range m` | `m.for_each { k, v => ... }` | `Map` has no `for x in m`. |
| `for _, x := range xs` | `for x in xs` | `for x in mut xs` edits in place; `for x in move xs` consumes `Vec`. |
| `int` / `int64` / `uint64` | `i64` / `u64` | No implicit numeric conversion; use `.to_u64()` / `.to_i64()`. Indexing requires `u64` (or `u8`/`u16`/`u32`). |
| `nil` | `Option<T>` (`.None` / `.Some(v)`) | No null references. |
| `t.Test` fake struct | `provide { std.sys.Clock.Fixed, std.sys.MemFs }` | Fresh isolated state per `provide` block. |

## Concurrency Pitfalls When Porting Go

1. **Unbuffered channel trap**: In Go, `make(chan T)` (cap 0) synchronizes sender and receiver. In Blood, `Channel.new<T>(0)` is **unbounded**. A one-slot `Channel.new<T>(1)` adds backpressure but is **not** a rendezvous; if the sender must know the receiver consumed the value, use an explicit acknowledgement.
2. **Close ordering**: Close input channels before joining consumers; close bounded output channels before joining blocked senders, or tasks deadlock.
3. **Never move non-`Copy` / `linear` outer locals into `fork { ... }`**: `worker_violation`. Borrow `Shareable` state, transfer through a `Channel`, or call `x.share()` on `Shared<T>` inside `fork`.
4. **No `defer` error-return swallow**: Returning a linear value through a fallible `defer close(move fd)?` fails `linear_not_consumed`. Use `close_quiet(move fd)` or handle cleanup errors locally.
5. **Don't replicate `ctx` structs**: `scope_token()` inherits parent scope cancellation automatically.

## Worked Example: Interface, Mutex Map, Race/Timeout, and File Cleanup

**Go:**
```go
type Clock interface {
    Now() int64
}

type Store struct {
    mu    sync.Mutex
    items map[string]string
}

func (s *Store) Put(k, v string) {
    s.mu.Lock()
    defer s.mu.Unlock()
    s.items[k] = v
}

func raceFetch(ctx context.Context, a, b func(context.Context) (string, error)) (string, error) {
    ctx, cancel := context.WithTimeout(ctx, 100*time.Millisecond)
    defer cancel()
    ch := make(chan string, 2)
    errCh := make(chan error, 2)
    go func() {
        v, err := a(ctx)
        if err != nil { errCh <- err; return }
        ch <- v
    }()
    go func() {
        v, err := b(ctx)
        if err != nil { errCh <- err; return }
        ch <- v
    }()
    select {
    case v := <-ch:
        cancel()
        return v, nil
    case <-ctx.Done():
        return "", errors.New("timeout")
    }
}

func writeFile(path, content string) error {
    f, err := os.Create(path)
    if err != nil { return err }
    defer f.Close()
    _, err = f.WriteString(content)
    return err
}
```

**Blood (`v0.0.19`):**
```blood
namespace app.store

@derive(Show)
pub struct FetchError { message: str }

pub service Clock {
    fn now() -> u64
}

pub struct Store {
    items: std.sync.Mutex<Map<str, str>>
}

pub fn Store.new() -> Store {
    Store { items: std.sync.Mutex.new(Map.new()) }
}

pub fn Store.put(s: Store, move k: str, move v: str) {
    s.items.with { mut items => items.insert(move k, move v) }
}

pub fn Store.close(move s: Store) {
    let Store { items } = move s
    let _ = std.sync.Mutex.into_inner(move items)
}

pub fn race_fetch() -> str needs { std.tasks.Tasks } fails { FetchError } {
    try {
        with_timeout(std.time.millis(100)) {
            race_ok {
                fetch_from("primary")?,
                fetch_from("replica")?,
            }
        }
    } catch {
        std.tasks.Timeout { .. } => fail FetchError { message: "timeout" },
        _ => ?,
    }
}

priv fn fetch_from(source: str) -> str needs { std.tasks.Tasks } fails { FetchError } {
    let delay = if source == "replica" { 10 } else { 40 }
    try {
        std.tasks.sleep(std.time.millis(delay))?
        source.clone()
    } catch {
        std.tasks.Cancelled { .. } => fail FetchError { message: "cancelled" },
    }
}

pub fn write_file(path: str, content: str) needs { std.sys.Fs } fails { std.sys.IoError } {
    let fd: std.os.Fd = std.sys.Fs.open(path, std.sys.OpenHow.Truncate)?
    defer std.sys.Fs.close_quiet(move fd)
    std.sys.Fs.write_all(fd, content)?
}

test "store put and file write under MemFs" {
    provide { std.sys.MemFs } {
        let s = Store.new()
        s.put("k", "v")
        Store.close(move s)
        write_file("/out.txt", "hello")?
        assert std.sys.Fs.read_text("/out.txt")? == "hello"
    }
}

test "race_fetch returns faster source" {
    provide { std.tasks.Tasks.Deterministic } {
        assert race_fetch()? == "replica"
    }
}
```

Key shifts made:
- `type Clock interface` → `pub service Clock` (tests can swap `provide { std.sys.Clock.Fixed }`).
- `sync.Mutex` + `defer Unlock()` → `std.sync.Mutex<Map<str, str>>` with `s.items.with { mut items => ... }`. Note `Mutex<T>` is `linear`: consume it cleanly when done (e.g., `Mutex.into_inner`).
- Notice `race_fetch` does **not** store or pass `func(context.Context)` closures into `fork`/`race_ok` as first-class values (Blood closures are second-class — pass literals directly to calls, or wrap in named `fn`s). This example uses `race_ok` because only successful sends can win the Go `select`. It deliberately returns a typed failure when both workers fail; the Go source would still wait for its deadline. It also joins cancelled workers before returning.
- `os.Create` + `defer f.Close()` → `std.sys.Fs.open(..., .Truncate)?` + `defer std.sys.Fs.close_quiet(move fd)`.
- `std.sys.Clock.now()` in Blood returns `u64` nanoseconds (`std.time.nanos(...)` / `std.time.millis(...)`).
