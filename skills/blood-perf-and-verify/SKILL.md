---
name: blood-perf-and-verify
description: Use when benchmarking (`blood bench`, `std.perf.Bencher`), profiling (`blood profile`, `--alloc`, `--heap-live`, `--static`, `--prove`, `--against`, `--compare`), placing `@budget` or `@overflow(wrap)`, optimizing SIMD/atomics/I/O/`mmap`/`Uring`/`SyncMode.Ordered`, debugging allocator bugs (`BLOOD_RT_SCRUB`/`NOCACHE`/`GUARD`), or writing `pkg/verify` model-based, mutation, linearizability, or `--replay` tests.
---

# Blood Performance, Profiling, and Verification

Playbook for zero-regression optimization, OS/SIMD correctness, and `pkg/verify` formal/model-based testing in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## `blood bench` Signature Contract

Every `pub fn bench_*` function must take **one** `mut b: std.perf.Bencher`, return `u64`, and declare **no** `needs`, `fails`, `requires`, or type parameters:

```blood
pub fn bench_sum(mut b: std.perf.Bencher) -> u64 {
    let acc: u64 = 0u64
    while b.step() {
        acc = acc.wrapping_add(1u64)
    }
    acc
}
```

- Release builds keep overflow checks; compare against rivals with overflow checks enabled (`rustc -O -C overflow-checks=yes`).
- Build knobs: `--lto thin`, `--opt 3`, `--pgo generate` / `--pgo use=merged.profdata`.

## `@budget` Placement & `@overflow(wrap)`

- **Why `@budget(max_heap_allocs: 0)` goes on a private test wrapper, NEVER a hot leaf:** calling an external/cross-unit helper outside `heap_clean_bodies` forces a runtime TLS/TLV (`@__blood_heap_deadline`) save/restore frame and suppresses `InlineAttr.Auto` size-heuristic inlining. Put `@budget` on a private test wrapper or outer loop.
- **`@overflow(wrap)` traps:** `+`, `-`, `*`, unary `-` wrap and shift counts mask (`x << 70` masks to `6`). **`MIN / -1`, `MIN % -1`, and division/modulo by zero STILL trap.**

## SIMD, Atomics, Strings & OS Correctness

- **x86-64-v3 SIMD:** prefer **two `u8x32`** vectors with `boolx32.bitmask()` over `u8x64`. Avoid **`pdep`/`pext`** without a CPU check (slow/microcoded on AMD Zen 1 and 2).
- **False sharing:** pad atomics written by different threads with `@align(128)` or `std.sync.CachePadded<T>`.
- **Hot `str` indexing:** repeated `s.byte(i)` on an owned `str` checks where the text lives on every call; hoist `let b: [u8] = s` once before the loop.
- **Loops & containers:** never `Vec.remove(0)` in loops (use `std.VecDeque.pop_front`, a cursor, or `v.reverse()` + `v.pop()`); use `std.bytes.Bytes` + `push_bytes(d[a..b])` instead of byte-by-byte writes; use `write_spare` to skip zero-fill.
- **OS caveats:**
  - `std.os.SyncMode.Ordered` on macOS only keeps writes in order; use `.Stable` for strongest flush.
  - `std.sys.Fs.mmap_ro_os`/`mmap_ro_fd` assume nobody else writes; use **`mmap_shm_ro_fd`** for memory another process may modify.
  - `std.sys.Uring.open` returns `.None` where `io_uring` is blocked; fall back to `std.sys.Poll`.
  - Query optional kernel features via `std.sys.caps_snapshot()` (needs `std.sys.Caps`, NOT in `Host`) — never by OS version number.
- **Runtime memory debug env vars:**
  - `BLOOD_RT_SCRUB=1`: fills freed memory with `0xDD` and checks before reuse.
  - `BLOOD_RT_NOCACHE=1`: bypasses slab/freelist cache straight to system allocator for ASan, `leaks`, and Instruments.
  - `BLOOD_RT_GUARD=1`: places allocations next to guard pages.

## `pkg/verify` Drivers, Verdicts & Replay

- **Bind model once:** `let sp = verify.spec<M, S, A>(move m)` (reusable across non-`Copy` models for borrowing drivers; `Spec.{try_,}linearizable`, `Spec.{try_,}campaign`, and `Spec.sweep` move `Spec`).
- **Asserting shells vs pure `try_*` cores:**
  - Asserting (require `std.test.Asserts`): `explore`, `liveness`, `conform`, `linearizable`.
  - Pure (assert nothing — call `proof.assert_ok()` or pass into `verify.breaks`): `try_explore`, `try_liveness`, `try_conform`, `try_linearizable`, `verify.check`, `verify.check_compare`, `simulate`, `simulate_with`, `verify.campaign`, `Spec.sweep`.
- **`Proof<A>` verdicts:** `.Proved` is the only proof. **`.Bounded` and `.Sampled` are NOT proofs** (`.Sampled` is randomized evidence; `.Bounded` stopped on `MaxStates`/`MaxDepth`). `.Unknown` covers no valid trials or exhausted budgets.
- **Custom failure labels:** use `FailureKind.Custom("...")` (formatted with a `custom:` prefix so user labels never collide with built-ins).
- **CLI `--replay`:** `blood test --replay bt1_<TOKEN>` requires an exact test root taking `(seed: u64)`.

Full profiling command matrix & `pkg/verify` reference: [verify-and-profiling.md](references/verify-and-profiling.md).

## Offline Auditor

Run `python3 scripts/audit_perf_verify.py <dir-or-files>` for a quick scan. It checks the documented benchmark signature, including multiline declarations, but does not resolve types or verify runtime behavior. Run `blood bench -k <substring>` to confirm that a benchmark builds and runs.
- Exit `0`: clean or advisory-only. A `.remove(0)` match is only a hint: confirm that the receiver is a `Vec` and the call is in a loop.
- Exit `1`: a `bench_bad_signature` finding, or any advisory with `--strict`.
- Exit `2`: missing, empty, or unreadable target path.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `@budget(max_heap_allocs: 0)` on a hot cross-unit leaf | Emits TLS `@__blood_heap_deadline` frame and kills auto-inlining |
| Assuming `@overflow(wrap)` disables `MIN / -1` or `% 0` traps | Both still trap |
| Using `mmap_ro_fd` for cross-process shared memory | Use `mmap_shm_ro_fd` |
| Treating `Proof.Bounded` or `Proof.Sampled` as proved | Only `Proof.Proved` is a proof |
| Passing asserting `explore` into `verify.breaks` | Mutation gates require pure `try_*` / `verify.check` cores |
