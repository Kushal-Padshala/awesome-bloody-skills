---
name: blood-ffi-and-wasm
description: Use when writing Blood `ffi: Ffi { symbols }`, `extern service`, `@export`, `@c_fn`, `signal_safe: true`, `@objc_block`, `@repr(C)`, `abi.C`, `bind.Pack`, `std.Unsafe`, `std.ffi.{Ptr,MutPtr,CStr}`, building `cdylib`/`staticlib`/`dylib`/`--emit-header`, or targeting `wasm32-unknown-unknown` / `wasm32-wasip1` / `BLOOD_WASM_LD`.
---

# Blood FFI, C ABI, and WebAssembly

Playbook for safe C interop, native library exports, signal handlers, wire packing, and WebAssembly builds in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Manifest `ffi.symbols` Rules

`symbols: ["*"]` does **NOT** cover `"@indirect"`. List every special entry explicitly:

```blood
Package {
    name: "native_bridge"
    ffi: Ffi {
        symbols: ["*", "@indirect", "_Block_copy", "count", "NSString"]
        common: Link { libs: ["myclib"] }
    }
}
```

- Exact names or trailing `*` cover normal C symbols, Objective-C selectors (`"count"`), and classes (`"NSString"`).
- **`"@indirect"`** must be named literally; no `*` wildcard matches it.
- **`"_Block_copy"`** is required when using `@objc_block`.
- With no C symbols of your own, `Ffi {}` suffices for `std.os.Libc`.
- External deps using or wrapping FFI need `Dep { allow_ffi: true }` (or root `Grant { via, allow_ffi: true }`) and callback names in `allow_callbacks: [...]`.

## `@export` and `@c_fn` Constraints

```blood
@export("nb_open")
pub fn nb_open(title: [u8], mut err: [u8]) -> i32 {
    if title.len() == 0 { -1 } else { 0 }
}
```

- **Forbidden on `@export`:** generics, `fails` clauses, non-`extern` services in `needs`, or `extern service`s using `@indirect`.
- **Wiring services inside `@export`:** use `provide { L }` inside a needs-free local-FFI export (nest `provide { std.Unsafe }` if needed).
- **Slices across C ABI:** `[T]`/`mut [T]` pass `(ptr, size_t)`. `(NULL, 0)` is empty; **`(NULL, n>0)` traps**. `mut` regions must be disjoint.
- **No slice returns:** return `std.ffi.Ptr<u8>` + `mut u32` out-param, or pack into `u64`.
- **`std.ffi.CStr`:** `c"..."` is static; `from_str`/`from_bytes` need `std.mem.Arena` and fail `std.Malformed` on embedded NUL.
- **`std.ffi.{Ptr, MutPtr}`:** `from_raw`, `read`, `write`, and arithmetic need `std.Unsafe` (local `ffi` packages only); `raw`, `null`, and `is_null` do not.

## `signal_safe: true` Trap

- `@c_fn("on_sig", signal_safe: true)` is the **only** callback permitted as a POSIX signal handler. Never install a plain `@export` or `@c_fn`.
- **Compile-time rejection (`extern_signature`):** opening `provide` (including `std.mem.Arena` or any layer), task scopes (`scope`/`fork`/`all`/`race`), or adding `@budget` is rejected.
- **Trap behavior:** traps bypass `@__blood_trap_*` reporting, `longjmp` unwind, and the `--cdylib` firewall, lowering directly to `@llvm.trap()` + `unreachable` (`SIGTRAP`/`SIGILL` on POSIX). Shared Blood callees are **not** checked for async-signal safety.

## WebAssembly (`wasm32-unknown-unknown`)

**Always target `wasm32-unknown-unknown` — NOT `wasm32-wasip1`.** `wasm32-wasip1` links only code making zero system calls, so even printing fails.

```sh
blood build app.main --target wasm32-unknown-unknown -o app.wasm
blood build lib --target wasm32-unknown-unknown --emit cdylib -o lib.wasm
```

- **Allowed `ld_flags`:** `-pthread`, `--allow-undefined`, `--export-memory`, attached `-L<dir>`, `-Wl,-rpath,<dir>`.
- **Any other flag (e.g. `--allow-undefined-file=imports.txt`):** point `BLOOD_WASM_LD` at a wrapper script (`exec /path/to/wasm-ld "$@" --allow-undefined-file=imports.txt`). **Cache pitfall:** Blood relinks when the script changes, NOT when `imports.txt` or the real `wasm-ld` changes — edit the script to force a relink.
- **Wasm-only `ld_flags`:** `common: Link { ld_flags: ["--allow-undefined"] }` needs its own package; `--emit cdylib` automatically passes `--export-memory`.
- **JS interop:**
  - `u32` arrives as signed `Number` → convert with `x >>> 0`.
  - `u64` arrives as `BigInt`.
  - Rebuild all typed views after `memory.grow`.
  - Scratch allocation: `e.blood_alloc(n, 16) >>> 0` (`0` means failure) and `e.blood_free(p, n)`.
  - Call `__wasm_call_ctors()` once if exported.

## `abi.C` vs `bind.Pack` (Signed Varint Trap)

- `@derive(bind.Pack)` uses canonical unsigned varints (rejects `80 00` as `std.Malformed`) and **ZigZag** for signed `i8`–`i64`: **`-1` encodes as `0x01`, NOT LEB128 `0x7F`**.
- For real LEB128, use `binfmt` (`read_uleb128`/`read_sleb128` on `SpanCursor`; `push_uleb128`/`push_sleb128` on `ByteSink`).
- `@repr(C)` + `@derive(abi.C)` emits C11 declarations (`abi.C.c_decl`, `abi.c_header`).

Full build target & header matrix: [c-abi-and-wasm.md](references/c-abi-and-wasm.md).

## Offline Auditor

Run `python3 scripts/audit_ffi.py <dir-or-files>` (zero deps; ignores comments and string literals):
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`signal_safe_forbidden`, `wasip1_target`, `export_fails_clause`, `export_slice_return`).
- Exit `2`: missing, empty, or unreadable target path.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `symbols: ["*"]` with `@indirect` | `*` never matches `"@indirect"`; list it explicitly |
| `@export` with `<T>`, `fails`, or `-> [u8]` | Rejected by C ABI rules; monomorphize, drop `fails`, return ptr+len or `u64` |
| `provide { std.mem.Arena }` or `@budget` in `signal_safe: true` | Rejected with `extern_signature` |
| Targeting `wasm32-wasip1` for I/O or printing | Links only zero-syscall code; use `wasm32-unknown-unknown` |
| Assuming `bind.Pack` emits LEB128 | Signed `-1` is `0x01` (ZigZag), not `0x7F`; use `binfmt` for LEB128 |
