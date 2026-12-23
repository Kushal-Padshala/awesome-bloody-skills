# Profiling & `pkg/verify` Reference (`v0.0.19`)

Source: `anomalyco/blood` `v0.0.19` `docs/guide/perf.md`, `docs/guide/testing.md`, `docs/blood-defaults.md`, `skills/blood/references/traps.md`, and `pkg/verify/README.md`.

## `blood profile` & `blood bench` Commands

| Question | Command |
|---|---|
| Compiler stage bottleneck | Add `--self-profile` (`--self-profile-json`, `--self-profile-trace FILE`) |
| Where program spends time | `blood profile ENTRY --lines` (`--callers SUBSTR`) |
| Compiled assembly | `blood profile ENTRY --fn SUBSTR --asm` |
| Allocations & exit leaks | `blood profile ENTRY --alloc`, `--heap-live` |
| Remaining traps & spills | `blood profile ENTRY --static` (`--prove` counts checks before LLVM) |
| PGO hit counts | `blood profile --profdata PATH` |
| Regression gate | `--save TAG`, then `--compare TAG` (exits 2 on regression) |
| Head-to-head rival | `--against CMD` (`--runs` even, >= 6; add `--no-checksum` if output varies) |

In-program counters: `std.perf.now_ns()`, thread-local `heap_allocs()`, `heap_bytes()`, `buffer_copies()`, and `x.black_box()`.

## CPU Targets & `BLOOD_CPU`

- Default targets: `x86-64-v3` (AVX2), Linux arm64 `armv8.2-a` + dotprod/LSE, macOS arm64 `apple-m1`, Wasm SIMD128.
- Override: `BLOOD_CPU=generic` drops optional CPU flags (`BLOOD_CPU=no-simd128` passes `-mno-simd128` on Wasm).
- `@inline` (hint), `@inline(always)`, `@inline(never)`, `@cold` (never put `@inline` and `@cold` on the same function).
- `@derive(std.SoA)` stores each struct field in its own `Vec`.

## `pkg/verify` Complete Matrix

| Engine | Asserting Shell (`needs { std.test.Asserts }`) | Pure Core (Returns `Proof<A>`) |
|---|---|---|
| State-space safety | `sp.explore` | `sp.try_explore` |
| Liveness | `sp.liveness` | `sp.try_liveness` |
| Conformance (`Sut<S, A>`) | `sp.conform` | `sp.try_conform` |
| Linearizability | `sp.linearizable` (moves `Spec`) | `sp.try_linearizable` (moves `Spec`) |
| Tape property | `verify.property` | `verify.check` |
| Differential | `verify.compare` | `verify.check_compare` |
| Simulation / Sweep | None | `verify.simulate`, `simulate_with`, `verify.campaign`, `sp.sweep` |

- `Model<S, A>`: `init`, `actions` (required), `step -> Option<S>`, `check` (optional default no-op). `actions` and `check` fill caller-owned `mut Vec` buffers.
- `Symmetric<S>`: `canonical(m, s) -> S`; `sp.fold()` reduces equivalent states.
- `Named<A>`: stable failure-ID name decoupled from `std.Show`.
- `Proof<A>` variants: `.Proved`, `.Bounded` (`MaxStates`/`MaxDepth`), `.Sampled` (`accepted`/`rejected`/`masked`), `.Violated` (`id`/`detail`/`witness`/`secondary`), `.Unknown`.
- Mutation gate: `verify.breaks(mutant, proof, op: .Some(...), kind: .Some(...)).assert_caught()` and `verify.assert_all_break(checks)`.
- Concurrency explorer (`conc.blood`): separate `ConcVerdict`, `ConcFailure`, `shrink_choices` over `Vec<u16>`.
