# TypeScript to Blood Migration Reference

Target: `anomalyco/blood` (`v0.0.19`).

## Core Conceptual Shifts

TypeScript is garbage-collected, dynamically object-shaped, single-threaded event-loop `async`/`await`, with first-class closures and `throw`/`try..catch`. Blood is statically typed, Zero-RC ownership-checked, compiles to native code or WebAssembly, uses explicit `service`/`layer` DI, structured concurrency (`std.tasks`), and **second-class closures**.

| TypeScript | Blood | Rule / Trap |
|---|---|---|
| `interface Repo { get(k: string): T \| undefined }` | `pub service Repo { fn get(k: str) -> Option<T> }` | Use `service` for injectable services/I/O/APIs; `trait` for pure data shapes. |
| `class App { constructor(private readonly cfg: ConfigService) {} }` | Functions declare `needs { ConfigService }` + root `provide { ... }` | No DI container or constructor wiring inside helpers. |
| `async function f(): Promise<T>` | `fn f() -> T needs { std.tasks.Tasks }` | No `async`/`await`, no `Promise<T>`, no function coloring. |
| `await Promise.all([a(), b()])` | `let (x, y) = all { a()?, b()? }` | For dynamic list of URLs/items: `std.tasks.all_n` or `par_map`. |
| `await Promise.race([a(), b()])` | `race { a()?, b()? }` | First settlement wins, even if it is a failure. A Blood race cancels and joins the losers; JavaScript's race alone does not. |
| `new AbortController()` + `setTimeout` + `try..finally` | `with_timeout(std.time.millis(ms)) { ... }` + `scope_token()` | Keyword (not `std.tasks.with_timeout`). Automatic cancellation + join of siblings; manual cancel: `CancelSource`. |
| `string \| undefined` / `T \| null` | `Option<str>` / `Option<T>` | `.Some(x)` / `.None`, `o ?? fallback`, `if o is .Some(v) { ... }`. |
| `throw new Error("msg")` / `try {} catch (e) {}` | `fail MyError { message: "msg" }` / `try { ... } catch { MyError { message } => ... }` | Declare `fails { MyError }` in signature; never catch with untyped `e` unless single error type. |
| `finally { cleanup() }` | `defer cleanup()` | Runs LIFO on all structured exits (traps skip). Use `errdefer` for failure-only cleanup. |
| `Record<string, T>` / `Map<K, V>` | `Map<K, V>` / `std.SecureMap<K, V>` | `Map` is unseeded; use `std.SecureMap` for untrusted/user keys. |
| `Set<T>` | `Set<T>` | `Set.new()`, `mut .insert`, `.contains`, `.items_view()`. |
| `T[]` | `Vec<T>` (owned) / `[T]` (borrowed slice) | `[]` builds empty typed `Vec`, `Map`, or `Set`. |
| `arr.map(f).filter(p)` | `[f(x) for x in arr if p(x)]` or `for` | No `Vec.iter()`; `v.retain { x => keep }` filters in place without cloning. |
| `const fn = (x: number) => x + 1` | Named `priv fn add_one(x: u64) -> u64 { x + 1 }` | **Closures are second-class**: cannot be stored in locals, fields, or returned! |
| `a + b` (string concat) | `"$a$b"` / `"${expr}"` / `s.push(b)` | No `+` on `str`. Template literals use `$name` / `${expr}`, NOT `${}` inside backticks. |
| `` `hi ${user.name}` `` | `"hi ${user.name}"` | `$$` escapes literal `$`. `"$user.name"` parses as `user` then literal `.name`. |
| `number` | `u64`, `i64`, `f64` | Pick exact width and signedness. Arithmetic traps on overflow in both dev and release. |
| `JSON.parse` / `JSON.stringify` | `@derive(std.Json)` + `std.json.decode<T>` / `encode` | Streaming zero-alloc parser: `std.json.Cursor.new(bytes)`. |
| `class Foo { x: number; y: string }` | `pub struct Foo { x: u64, y: str }` + companion `pub fn Foo.method(...)` | No inheritance; use structs, enums, companions, `trait`, or `service`. |
| Discriminated union `{ kind: "ok"; v: T } \| { kind: "err"; e: E }` | `pub enum Out { Ok { v: T }, Err { e: E } }` | Exhaustive `match`; single-field variants take position 0: `.Ok(v)`. |
| HTTP API route handler + client | `@derive(http.Api) service Users { ... }` | Generates both router and client; test with `http.Call.Loopback` without sockets. |

## TypeScript-Specific Traps

1. **First-class callbacks**: TypeScript stores and passes callbacks such as `(url, signal) => Promise<string>`. Blood closures are **second-class**: pass literals directly at call sites or use a `shareable service` for an injectable worker operation.
2. **Dynamic races**: `std.tasks.race_n_ok(n, max_concurrency)` is for first *success*, not dynamic `Promise.race`. It requires positive `n` and `max_concurrency`, takes a `Result`-returning worker, and returns the lowest-index error if all workers fail (unlike `Promise.any`'s aggregate rejection). Verify callback captures and service requirements against the target toolchain. For a dynamic first-settled race, design an explicit first-result coordinator rather than substituting `race_n_ok`; define empty-input, loser cleanup, and ordering behavior.
3. **Owned `str` vs `view str`**: `s.trim()` already returns an **owned** `str`; `s[a..b]` needs `: view str` to avoid allocating; `s.lines()` / `s.split("\n")` return `Vec<str>` (whereas `std.text.split_views` returns `Vec<view str>`).
4. **No `===` vs `==`**: `==` uses `std.Eq` (`@derive(Eq)` for structs/enums).
5. **No `async` on `main`**: `pub fn main() -> u8` is ordinary code; wrap host layers with `provide { std.tasks.PoolTasks, http.Client.Live } { ... }` (or rely on `default` layers for eligible `main`).

## Worked Example: DI Interface, `Promise.race` + `AbortController`, and String Pipeline

**TypeScript:**
```ts
export interface ConfigService {
  get(key: string): string | undefined;
}

export class App {
  constructor(private readonly config: ConfigService) {}

  async loadOrDefault(key: string, fallback: string): Promise<string> {
    const val = this.config.get(key);
    if (val !== undefined) return val;
    return fallback;
  }
}

export async function raceWithTimeout(
  urls: [string, string],
  fetcher: (url: string, signal: AbortSignal) => Promise<string>,
  ms: number,
): Promise<string> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    return await Promise.race([
      fetcher(urls[0], controller.signal),
      fetcher(urls[1], controller.signal),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

export function trimLines(input: string): string[] {
  return input
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}
```

**Blood (`v0.0.19`):**
```blood
namespace app.config

@derive(Show)
pub struct FetchError { message: str }

pub service ConfigService {
    fn get(key: str) -> Option<str>
}

pub shareable service HttpFetcher {
    fn get(url: str) -> str fails { FetchError }
}

pub fn load_or_default(key: str, fallback: str) -> str needs { ConfigService } {
    ConfigService.get(key) ?? fallback.clone()
}

pub fn race_with_timeout(
    primary: str,
    replica: str,
    ms: i64,
) -> str needs { HttpFetcher, std.tasks.Tasks } fails { FetchError } {
    try {
        with_timeout(std.time.millis(ms)) {
            race {
                HttpFetcher.get(primary)?,
                HttpFetcher.get(replica)?,
            }
        }
    } catch {
        std.tasks.Timeout { .. } => fail FetchError { message: "timeout" },
        _ => ?,
    }
}

pub fn trim_lines(input: str) -> Vec<str> {
    let out: Vec<str> = []
    for line in input.lines() {
        let trimmed = line.trim()
        if !trimmed.is_empty() {
            out.push(trimmed)
        }
    }
    out
}

layer ConfigService.Static: ConfigService {
    fn get(key: str) -> Option<str> {
        if key == "host" { .Some("localhost") } else { .None }
    }
}

test "load_or_default uses provided ConfigService layer" {
    provide { ConfigService.Static } {
        assert load_or_default("host", "0.0.0.0") == "localhost"
        assert load_or_default("missing", "0.0.0.0") == "0.0.0.0"
    }
}

test "trim_lines removes blanks and trims whitespace" {
    let lines = trim_lines("  a \n\n  b\n   ")
    assert lines.len() == 2 && lines[0] == "a" && lines[1] == "b"
}
```

Key shifts made:
- `interface ConfigService` + constructor injection → `pub service ConfigService` + `needs { ConfigService }` + `provide { ConfigService.Static }` in tests.
- `race` preserves first settlement: an early `FetchError` wins even if the other request could succeed. Blood also cancels and joins the losing request, unlike the TypeScript source, which only clears the timer on settlement. Workers must cooperate with cancellation.
- The TypeScript timeout depends on the fetcher honoring `AbortSignal`; Blood maps `std.tasks.Timeout` to a typed error and forwards fetch failures. The example uses exactly two URLs to avoid changing a dynamic race's contract.
- `split("\n").map(...).filter(...)` → `input.lines()` + `line.trim()` (note: `line.trim()` already owns `str`, so no `.clone()` needed!).
