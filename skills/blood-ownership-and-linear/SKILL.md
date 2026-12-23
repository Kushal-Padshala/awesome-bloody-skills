---
name: blood-ownership-and-linear
description: Use when auditing or refactoring Blood code for silent clones, linear resource leaks, view-origin escapes, aliasing errors, `callee_facts` cascades, secret zeroization, or `std.Vec`/`std.Map`/`std.json`/`bsqlite.Statement` ownership failures.
---

# Blood Ownership and Linear Resources

Targeted playbook for ownership, linear handles, view origins, and silent-clone elimination in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Quick Triage

| Symptom / Code | Root Cause | Fix |
|---|---|---|
| `callee_facts` + earlier error | Cascade from refused callee | Fix the FIRST non-`callee_facts` fault, then re-run `blood check` |
| `region_escape_return` / `region_escape_assign` / `region_escape_loop_control` | View or slice outlives `provide { std.mem.Arena }` | Consume/encode inside the block, or return an owned value |
| `view_escapes` / `live_view` | Borrow outlives lender or conflicts with `mut`/move | End view before write, bind `.clone()`, or annotate `-> view T` |
| `move_from_index` | Attempted `move v[i]` | Use `std.Vec.take(mut v, i)` or `std.Vec.replace(mut v, i, move x)` |
| `linear_not_consumed` / `linear_copy` | Linear handle dropped, copied, or abandoned on error | Pass once to its exact release/finish call; unwind with `defer`/`errdefer` |
| `moved_read_param` | Read param stored, returned, or passed as `move` | Add `move` on parameter or `.clone()` explicitly |
| `call_aliases` / `aliased_call_arguments` / `aliased_loop_source` | Two args or loop source share a `mut` root | Compute one arg into a local first, or iterate by index / copy |
| `mut_place_empty` | `mut` field/place moved out and not refilled | Refill before next use and on every exit (`std.mem.take`/`replace`) |
| `second_class_closure` | Closure stored in local/field or passed across `fork` | Pass literal inline at call site; extract named `fn` for `fork` |

## Silent-Clone Audit & Receiver Disambiguation

Shortest method names in `std` often carry a `std.Clone` bound. Always verify the **receiver type** before rewriting:

| Call | Clones? | Replacement / Action |
|---|---|---|
| `Vec.append_cloned(mut v, more)` | YES | `Vec.append_move(mut v, move more)` (O(1) when `v` is empty) or `Vec.append_copy(mut v, more)` for `Copy` items |
| `Vec.slice(v, a, b)` | YES | `v.view_of()[a..b]` (read) or `v.slice_mut(a, b)` (write) |
| `v.get(i)` on `Vec<T>` | YES | `v.get_view(i)` (`Option<view T>`) or `v[i]` (borrows, traps OOB) |
| `v.find(p)` / `v.filter(k)` | YES | `v.find_index(p)` / `v.retain(k)` or `for x in v` |
| `m.get(k)` / `m.get_str(k)` / `m.lookup*` | YES | `m.get_view(k)` / `m.get_view_str(k)` (`Option<view V>`) |
| `m.keys()` / `values()` / `entries()` | YES | `keys_view()`, `values_view()`, `values_view_mut()`, `for_each`, `into_entries()` |
| `om.get` / `key_at` / `value_at` / `keys` / `values` / `entries` | YES | `get_view`, `key_view_at`, `value_view_at`, `for_each`, `into_entries()` |
| `s.items()` on `Set<T>` | YES | `s.items_view()` or `s.for_each` |
| `j.get(k)` / `j.at(i)` on `std.json.Value` | YES | `j.get_view(k)` / `j.at_view(i)` (`Option<view Value>`) or `std.json.Cursor` |
| `b.get(i)` on `std.buf<T>` | **NO** | Keep: borrows and traps `bounds_check` (no clone, no failure) |
| `h.get(name)` on `http.ClientHeaders` | **NO** | Keep (note: returns first ASCII case-insensitive UTF-8 match or `.None`, never skips invalid UTF-8; use `get_bytes` for raw octets) |
| `h.append(name, value)` on `http.ClientHeaders` | **NO** | Keep: not `Vec.append_cloned` (never rewrite to `append_move`) |
| `raw.to_str()?.clone()` | YES | Drop `.clone()`: `to_str()` already returns an owned `str` |
| `let tail = s[a..b]` | **MAY** | Annotate `let tail: view str = s[a..b]` to guarantee a zero-copy borrow |
| `m.contains(k.clone())` / `remove(k.clone())` | YES | Drop `.clone()`: `contains*`, `remove`, `shift_remove` borrow keys |

Full 31-entry `std` silent-clone ratchet and receiver matrix: [silent-clone-ratchet.md](references/silent-clone-ratchet.md).

## Linear Resources & Safe Teardown

Handle every linear type once across BOTH normal and error exits:

- **`Option<linear T>`:** `if x is .Some(v)` borrows a local unless written `if move x is .Some(v)`. For a fresh linear binding, use `let .Some(v) = x else { return }`.
- **`Vec` of linear values:** use `Vec.new_linear<T>()`, `push_linear`/`pop_linear`, and `Vec.drain_with(move v) { move x => ... }`.
- **Replace/take without `move v[i]`:** `let old = std.Vec.replace(mut v, i, move next)` or `let item = std.Vec.take(mut v, i)`. For struct fields, use `std.mem.take(mut x)` / `std.mem.replace(mut x, move next)`.
- **`defer` + linear return:** handle cleanup failures locally before returning a linear value; an escaping `defer` failure cancels the transfer (`linear_not_consumed`).
- **`bsqlite.Statement` (linear):** call `bsqlite.Statement.finish(move st, mut db)` on every path and handle ALL three outcomes: normal finish, `Failed(e)` (consumes `st`), and `WrongOwner(st)` (returns `st` for the owning DB). If the parent `Database` closed first, release with `bsqlite.Statement.release_closed(move st)`. For `RETURNING` writes, a yielded row is NOT a commit acknowledgment — `Done`, early `reset`, or `finish` completes the write once and runs autocommit deferred FK checks; always check its error.

```blood
fn take_and_swap(mut items: Vec<str>, idx: u64, move next: str) -> str {
    std.Vec.replace(mut items, idx, move next)
}

fn first_user_name(doc: std.json.Value, raw: std.bytes.Bytes, text: str) -> str fails { NotFound, std.Malformed } {
    let .Some(user) = doc.get_view("user") else { fail .NotFound }
    let .Some(_name) = user.get_view("name") else { fail .NotFound }
    let _tail: view str = text[2..5]
    raw.to_str()?
}
```

## Secrets, Zeroization & Untrusted Keys

- **`match` copies enum payloads:** zeroizing a matched payload leaves the secret bytes inside the enum. Store secrets in a flat non-`Copy` struct or `std.crypto.Secret` and wipe in place via `volatile_zero` without matching out the payload.
- **HashDoS on default maps:** `std.Map`, `std.Set`, and `std.OrderedMap` use an unseeded hash. Store untrusted user/network keys in `std.SecureMap<K, V>` (or `std.SecureMap<T, ()>` for sets); for `bsqlite` on untrusted data, use `*_with_key(..., key: std.crypto.SipKey)` seeded from `std.sys.Random`.
- **Clone ladder:** (1) borrow (`get_view`, `view_of`, `view_of_mut`, `view str`), (2) `move` into a single-caller sink, (3) `.to_owned()` / `.to_vec()` from a view, `.clone()` on an owner. Reuse `Vec`/`Bytes` with `.clear()` inside loops.

## Offline Auditor

Run `python3 scripts/audit_ownership.py <file-or-dir>` (zero deps; ignores comments and string literals):
- Exit `0`: clean or advisory-only (`--strict` turns advisories into failures).
- Exit `1`: blocking defects (`to_str_clone`, `move_from_index`, `append_cloned`, `vec_slice`, `borrowed_key_clone`).
- Exit `2`: missing, empty, or unreadable target path.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| Rewriting `std.buf.get` or `http.ClientHeaders.get` to `get_view` | Neither clones; `ClientHeaders` has no `get_view` |
| Fixing `callee_facts` lines before the first refusal | Wastes turns on compiler echoes of the real fault |
| Treating a `bsqlite` `RETURNING` row as committed | Commit happens at `Done`, `reset`, or `finish`; check that error |
| Calling `volatile_zero` on a `match` arm binding | Wipes the stack copy, leaving the enum's copy intact |
| Using `Map`/`Set`/`OrderedMap` for HTTP/JSON keys | Unseeded hash enables O(n) HashDoS collisions |
| Using `let tail = s[a..b]` without `: view str` | Silently allocates an owned `str` copy |
