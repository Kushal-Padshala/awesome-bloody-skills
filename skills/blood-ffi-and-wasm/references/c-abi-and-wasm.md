# C ABI, Library Builds & WebAssembly Reference (`v0.0.19`)

Source: `anomalyco/blood` `v0.0.19` `docs/guide/ffi.md`, `docs/guide/bytes.md`, and `skills/blood/references/traps.md`.

## Native Build Outputs

```sh
blood build PKG --emit cdylib --emit-header out.h -o libfoo.so
blood build PKG --emit staticlib --target ios-arm64 -o libfoo.a
blood build app.tick --dev --emit dylib --state-type app.State -o tick.dylib
```

| Mode | Details |
|---|---|
| `cdylib` | C-ABI shared library with hidden runtime; `--emit-header` roots every `@export` |
| `staticlib` | `.a` for Apple arm64 (one per slice) or Linux x86-64/arm64 (glibc or musl); NOT Android |
| `dylib` | Hot-reload image reusing a host built with `--export-rt`; pass `--state-type` |

- `--emit-header` declares `blood_thread_enter`/`blood_thread_leave`, `blood_last_trap_code`/`msg`, and `blood_cdylib_last_trap`. Use `--rt-prefix NAME` to rename them.
- Apple targets: `ios-arm64`, `ios-sim-arm64`, `maccatalyst-arm64`, `tvos-*`, `visionos-*`, `watchos-*` (`-arm64` or `-sim-arm64`). Set SDK path with `BLOOD_IOS_SDK`, `BLOOD_XROS_SIMULATOR_SDK`, etc.
- `Link` fields per platform (`common`, `macos`, `linux`, `windows`): `c_sources`, `include_dirs`, `c_flags`, `libs`, `lib_dirs`, `frameworks`, `ld_flags`.

## `extern service` & Pointer Rules

- `[T]` / `mut [T]` pass `(ptr, size_t)`.
- `@ptr` passes a single pointer slot (flat `T`; `NULL` for `Option<[T]>`).
- `fails { std.os.Errno }`: negative C return value fails with thread `errno`.
- `std.ffi.CSize.from_u64` / `to_u64` convert safely across 32/64-bit targets (including Wasm).
- `@repr(C)` records/unions and `@repr(C, uN|iN)` payload enums define ABI shapes; `@repr(C, union)` members share offset 0.
- `@derive(abi.C)` on a non-generic `fn` or `extern service` generates `C_for_<name>() -> str` using the `@export` C name.

## WebAssembly Host Interop Table

| Side | Type / API | Trap / Fix |
|---|---|---|
| Target | `wasm32-unknown-unknown` | Never `wasm32-wasip1` (zero syscalls allowed) |
| SIMD | SIMD128 enabled by default | `BLOOD_CPU=no-simd128` passes `-mno-simd128` |
| Buffers | `[T]`/`mut [T]` or `Option<Ptr<T>>` + `CSize` | Rebuild JS typed views after `memory.grow` |
| JS `u32` return | Arrives as signed JS `Number` | Apply `x >>> 0` |
| JS `u64` return | Arrives as `BigInt` | Handle as `BigInt` |
| Scratch alloc | `e.blood_alloc(n, 16) >>> 0` / `e.blood_free(p, n)` | Return `0` indicates allocation failure |
| Init | `__wasm_call_ctors()` | Call once if exported |
| Custom linker flag | `BLOOD_WASM_LD=/path/to/wrapper.sh` | Edit wrapper script to invalidate cache when `imports.txt` changes |
