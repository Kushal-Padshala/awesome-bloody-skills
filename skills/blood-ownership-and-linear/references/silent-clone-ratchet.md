# Silent-Clone Ratchet & Linear Resource Reference (`v0.0.19`)

Source: `anomalyco/blood` `v0.0.19` `tools/std-silent-clone-ratchet.tsv`, `skills/blood/references/traps.md`, `docs/guide/ownership.md`, and `pkg/bsqlite/README.md`.

## Full `std` Silent-Clone Ratchet (31 Entries)

Every `pub fn` below carries a `Clone`/`std.Clone` bound without a clone-signaling name:

| File | Symbol | Zero-Clone Alternative |
|---|---|---|
| `std/arena.blood` | `Arena.at` | Borrow/view handle inside the arena block |
| `std/arena.blood` | `Arena.ensure_for` | Retain owned entry outside hot loop |
| `std/arena.blood` | `Arena.get` | Arena view access |
| `std/arena.blood` | `Arena.values` | Iterate without materializing a cloned `Vec` |
| `std/map.blood` | `std.Map.get` | `m.get_view(k)` (`Option<view V>`) |
| `std/map.blood` | `std.Map.get_str` | `m.get_view_str(k)` (`Option<view V>`) |
| `std/map.blood` | `std.Map.keys` | `m.keys_view()` or `m.for_each` |
| `std/map.blood` | `std.Map.lookup` | `m.get_view(k)` |
| `std/map.blood` | `std.Map.lookup_bytes` | `m.contains_bytes(b)` (no `get_view_bytes` yet) |
| `std/map.blood` | `std.Map.lookup_str` | `m.get_view_str(k)` |
| `std/map.blood` | `std.Map.values` | `m.values_view()` / `m.values_view_mut()` |
| `std/map/ordered.blood` | `std.OrderedMap.at_index` | `key_view_at(i)` + `value_view_at(i)` |
| `std/map/ordered.blood` | `std.OrderedMap.entries` | `m.for_each` / `m.into_entries()` |
| `std/map/ordered.blood` | `std.OrderedMap.get` | `m.get_view(k)` |
| `std/map/ordered.blood` | `std.OrderedMap.key_at` | `m.key_view_at(i)` |
| `std/map/ordered.blood` | `std.OrderedMap.keys` | `m.for_each` / `m.into_entries()` |
| `std/map/ordered.blood` | `std.OrderedMap.value_at` | `m.value_view_at(i)` |
| `std/map/ordered.blood` | `std.OrderedMap.values` | `m.for_each` / `m.into_entries()` |
| `std/map/secure.blood` | `SecureMap.get` | Check `blood map --sig 'std.SecureMap*'` for view access |
| `std/map/secure.blood` | `SecureMap.keys` | Avoid materializing in hot loops |
| `std/map/secure.blood` | `SecureMap.values` | Avoid materializing in hot loops |
| `std/map/table.blood` | `std.Map.entries` | `m.for_each` / `m.into_entries()` |
| `std/map/table.blood` | `std.Map.get_or_insert_with` | Probe with `get_view` before inserting |
| `std/map/table.blood` | `std.Set.items` | `s.items_view()` or `s.for_each` |
| `std/mem/box.blood` | `std.Box.get` | Borrow through field/method rather than cloning |
| `std/result.blood` | `std.Result.error` | `match move r` or `.err()` (consuming) |
| `std/result.blood` | `std.Result.value` | `match move r` or `.ok()` (consuming) |
| `std/vec.blood` | `std.Vec.filter` | `v.retain(keep)` or `for x in v` |
| `std/vec.blood` | `std.Vec.get` | `v.get_view(i)` or `v[i]` |
| `std/vec.blood` | `std.Vec.slice` | `v.view_of()[a..b]` or `v.slice_mut(a, b)` |
| `std/vec/find.blood` | `std.Vec.find` | `v.find_index(pred)` or `for x in v` |

Also outside `std`: `std.json.Value.get(v, key)` and `std.json.Value.at(v, i)` clone the entire matched subtree; use `Value.get_view(v, key)` / `Value.at_view(v, i)` or `std.json.Cursor`.

## Receiver Disambiguation

- `std.buf.get<T>(b, i) -> T`: borrows, traps `bounds_check`, zero clone, no `fails`.
- `std.Vec.get<T: std.Clone>(v, i) -> T fails { std.NotFound }`: clones on hit.
- `std.json.Value.get(v, k) -> Value fails { NotFound }`: clones entire subtree; wrapper helpers hide this cost.
- `http.ClientHeaders.get(h, name) -> Option<str>`: first ASCII case-insensitive match decoded as UTF-8 (`.None` if absent or first match is invalid UTF-8); `get_bytes` returns raw octets.
- `http.ClientHeaders.append(mut h, name, value) fails { InvalidHeader }`: header mutation, NOT `Vec.append_cloned`.

## Linear Resource Teardown Matrix

| Linear Type | Normal / Error Consumer | Special Trap |
|---|---|---|
| `std.sync.Shared<T>` | `release`, `release_mutex`, `release_atomic`, `release_with` | Call `x.share()` inside `fork { ... }` |
| `std.sync.Channel<T>` | `release(move ch)`, `close_drain(move ch) { move x => ... }`, `into_vec(move ch)` | `close(ch)` only wakes waiters; it keeps the handle |
| `std.sync.Sink<T>` | `Sink.release(move s)` | Last sink release closes the channel and wakes waiters |
| `std.os.Fd` / `DirFd` | `std.sys.Fs.close(move fd)` / `close_quiet(move fd)` | `defer close(move fd)?` fails on exit; handle errors before returning linear values |
| `std.tasks.Task<T, E>` | `Task.join(move t)`, `Task.join_ok(move t)`, `Task.cancel(move t)` | Scope still joins cancelled tasks |
| `std.r#test.TempDir` | `close(move t)` or `keep(move t) -> str` | `close` needs `Fs`, fails `IoError` |
| `bsqlite.Statement` | `Statement.finish(move st, mut db)` | Handle `Failed(e)` (consumed), `WrongOwner(st)` (returned); closed parent uses `release_closed(move st)` |
| `http.OpenedResponse` | Close/consume per `pkg/http` API | Linear stream handle |
| `http.HttpStream` | `defer http.HttpStream.close(move s)` | Per-phase deadlines + `CancelToken` |
| `http.BoundServer` | `run` / `run_tls*` / `close` | Paired `ServerHandle` is also non-`Discard` |
| `sql.Tx` | Scoped via `sql.tx` / `sql.tx_write` / `sql.tx_with` | Nested work uses `provide { sql.InTx(tx.id()) }` |
| `kv.KvDb` | Explicit close consumer | Never store in non-linear container without `Vec.new_linear` |

## Zero-Copy View Rules

- `std.text.split_views` produces `Vec<view str>`; `Vec<str>` never borrows.
- Returned views carry their inputs' origins (`from { a, b }` sets the ceiling).
- `view T` fields keep their lender live across holder move/clone.
- `for x in vec` borrows; `for x in move xs` owns.
- FIFO drain without `Vec.remove(0)`: `v.reverse()` then `v.pop()`, or `std.VecDeque.pop_front`, or a cursor.
- `v.append_move(mut v, move more)` steals `more` in O(1) when `v` is empty (skip `Vec.with_capacity` on `v`).
- For byte-slice map lookups, keep `Map<Vec<u8>, V>` and call `m.index_of_slice(data[a..b])?` (or `std.SecureMap` for untrusted keys).
- Memory debug env vars: `BLOOD_RT_SCRUB=1` (`0xDD` scrub on free), `BLOOD_RT_NOCACHE=1` (direct system allocator for ASan/`leaks`), `BLOOD_RT_GUARD=1` (guard pages).
