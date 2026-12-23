---
name: blood-verify-fsm-specs
description: Use when writing pkg/verify finite-state machine specs in Blood (Model, Symmetric, Named, Temporal, Sut, Snapshot), running exhaustive BFS safety (explore), LTL liveness, conformance/refinement (conform, refine, refine_out), linearizability, @derive(verify.Statechart) Mermaid rendering, or fail-first mutation gates (verify.breaks, all_break).
---

# Blood `pkg/verify` Finite-State Specs

Playbook for model-based verification, temporal liveness, SUT refinement, linearizability, Mermaid statecharts, and fail-first mutation gates in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded; for `blood bench`/profiling/SIMD, use `blood-perf-and-verify`.

## Core Trait Contracts

| Trait | Methods & Rules |
|---|---|
| `verify.Model<S, A>` | `init(m, mut out)`, `actions(m, s, mut out)` (required), `step(m, s, a) -> Option<S> from {}`, `check(m, s, mut broken)` (default no-op). Write into caller buffers so walks reuse storage. |
| `verify.Symmetric<S>` | `canonical(m, s) -> S from {}`. Opt in with `sp.fold()`. |
| `verify.Named<A>` | `action_name(m, a) -> str`. Kept separate from `std.Show` so `FailureId` stays stable during shrinking. |
| `verify.Temporal<S, A, P, K>` | `holds(m, p, s) -> bool`, `law(m, a) -> Option<K> from {}` (default `.None`), `law_bit(m, law) -> u8` (default `0u8`, must be unique in `0..63`), `properties(m, mut props, mut fair)` (default empty). |
| `verify.Sut<S, A>` | `reset(mut sut)`, `apply(mut sut, a) fails { Refused }` (returns `()`), `observe(sut) -> S from {}`. |
| `verify.Snapshot<Snap>` | `save(sut) -> Snap from {}`, `restore(mut sut, move snap)`. |

## FSM Verification Recipe

This fragment assumes a model (`SegSpec`), an implementation adapter (`ByteSegSut`), and an output oracle (`expected`). See upstream `pkg/verify/segstore_spec_tests.blood` for the complete model tests.

```blood
let spec = SegSpec { max_gen: 3, fault: SegFault.None }
let seg = verify.spec<SegSpec, SegState, SegAct>(spec)
let found = seg.try_explore(.{ name: "segstore", max_states: .Some(10_000), deadlock: true })
assert found.verdict is verify.Proof.Proved { .. }
assert seg.try_liveness(found.space, .{ name: "segstore" }) is verify.Proof.Proved { .. }

let sut = ByteSegSut.fresh(3)
let refined = seg.try_refine_out(
    found.space, mut sut, .{ name: "segstore_sut", max_stutter: 1 },
    |i: ImplState| -> SegState { i.to_model() },
    |s: SegState, a: SegAct, code: ByteSegSut| -> bool { code.last_out == expected(s, a) },
)
assert refined is verify.Proof.Proved { .. }

let folded = seg.fold().try_explore(.{ name: "segstore_folded", deadlock: true })
assert folded.verdict is verify.Proof.Proved { stats: .Graph { folded: n, .. } } && n > 0

let chart: str = verify.Spec.render_statechart(spec, "segstore", found)
let bad = verify.spec<SegSpec, SegState, SegAct>(SegSpec { max_gen: 3, fault: SegFault.SkipGenFence })
    .try_explore(.{ name: "segstore", deadlock: true }).verdict
assert verify.all_break([
    verify.breaks("skip_gen_fence", bad, op: .Some("wal"), kind: .Some(verify.FailureKind.Custom("gen_fence"))),
]) == Result.Ok(1)
```

## `Spec` Borrow vs Move, Verdicts & Caps

- **Bind once:** `verify.spec<M, S, A>(move m)` produces `Spec<M, S, A, Exact<M, S>>`.
  - **Borrow `Spec` (reusable for non-`Copy` models):** `explore`, `try_explore`, `liveness`, `try_liveness`, `liveness_of`, `try_liveness_of`, `conform`, `try_conform`, `refine`, `try_refine`, `refine_out`, `try_refine_out`.
  - **Move `Spec` (require `Exact<M, S>`):** `linearizable`, `try_linearizable`, `campaign`, `try_campaign`, `sweep`.
- **Asserting vs pure `try_*`:** ordinary tests call asserting shells (`needs { std.test.Asserts }`); mutation gates (`verify.breaks`) and tests inspecting `ProofStats` MUST pass pure `try_*` verdicts. Any non-`Violated` verdict (`Proved`, `Bounded`, `Sampled`, `Unknown`) counts as `Survived` in `verify.breaks`. `verify.all_break([])` returns `Err`.
- **Verdict lattice (`Proof<A>`):** `.Proved` is the **only** proof. `.Bounded` (`MaxStates`/`MaxDepth`) and `.Sampled` are never proofs. `.Unknown` covers `NoTrials`, `AllRejected`, `EmptyProperties`, `IncompleteSpace`, `BudgetExceeded`, `DriftedReplay`, `FoldedLiveness`, `InvalidSpec`, `Internal`.
- **Hard internal caps:**
  - Symmetry folding (`spec.fold()`): `SYM_CONCRETE_LIMIT = 32_768` concrete states (returns `Unknown(.BudgetExceeded)` if hit).
  - Refinement (`refine`/`refine_out`): `MAX_CONCRETE_PER_STATE = 64` realizations per abstract state and `max(16 * states, 4096)` total (returns `Unknown(.BudgetExceeded)` if hit).
- **`FailureKind.Custom(label)`:** automatically formatted with a `custom:` prefix — never write `"custom:..."` inside `Custom(...)`.

## Liveness, Conformance & Statechart Traps

- **Liveness (`liveness.blood`):** `Property` variants are `Eventually` (`<>P`), `AlwaysEventually` (`[]<>P`), `EventuallyAlways` (`<>[]P`), `LeadsTo` (`P ~> Q`) under `Fairness.{Weak,Strong}`. Multi-law models MUST assign distinct `law_bit` values in `0..63`; leaving the default `0u8` fails closed with `FailureKind.DuplicateLawBit`, and bits `>= 64` return `Unknown(.InvalidSpec)`. Folded spaces can **never** return `Proved` (asserting `liveness*` require `Exact<M, S>`; `try_liveness*` return `Violated` only on a concretely replayed fair lasso, else `Unknown(.FoldedLiveness)`).
- **Conformance & output verification (`conform.blood`):** exact-only (`Exact<M, S>`). Because `Sut.apply` returns `()`, store latest output on the SUT, **exclude it from `Sut.observe` and `Snapshot.save` identity**, and overwrite/clear it on every accepted `apply` so identical concrete states do not split and `check_out` cannot read stale values.
- **`@derive(verify.Statechart)`:**
  - Enum variant attrs: `label`, `initial`, `terminal`, `to` (CSV), `via`.
  - Struct `phase: true` field: at most one field may set `@verify.Statechart(phase: true)` and its type must derive `verify.Statechart` (if exactly one field derives `Statechart`, it is auto-picked).
  - Mermaid honesty comments for unvisited declared nodes: `%% unreachable:` (only `Proved` exact), `%% unvisited within bound:` (`Bounded`), `%% not reached before stop:` (early stop), `%% not a symmetry representative:` (folded).
- **`replay token:` vs `blood test --replay`:** in-process `pkg/verify` drivers print `replay token: <quoted>` (never `blood test --replay`) because the CLI runner replays only test roots taking `(seed: u64)` whose suite matches the exact test root name. Pass in-process tokens back via `replay:`/`regress:`, `LinearOptions.replay`, `verify.replay_simulate`, or `Spec.replay_trace`.
- **Zero-alloc contract (`budget_tests.blood`):** `@budget(max_heap_allocs: 0)` holds on reused `Model.actions`/`Model.check` buffers with reserved capacity, `ReachTracker.{always,sometimes,maximize}` on pre-registered sites, `SwarmMask.enabled`, in-range `std.Tape.pick`, and `verify.spec`/`Spec.fold` on a `Copy` model.

Full `FailureKind`, linearizability (`:info`), `Trial`/`ModelJudge`, `conc.blood`, and `SegStore` patterns: [fsm-modeling-and-engines.md](references/fsm-modeling-and-engines.md).

## Offline Auditor

From this skill's directory, run [`python3 scripts/audit_verify_fsm.py <dir-or-files>`](scripts/audit_verify_fsm.py). The auditor checks literal `law_bit` returns and literal arms of simple tail `match` expressions; it does not evaluate computed values or prove the spec.
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`verify_asserting_in_breaks`, `verify_liveness_on_folded`, `verify_law_bit_out_of_range`, `verify_multiple_phase_fields`).
- Exit `2`: missing input, a directory with no `.blood` files, or an unreadable or non-UTF-8 file.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| Passing asserting `explore`/`liveness`/`conform`/`linearizable` into `verify.breaks` | Mutation gates require pure `try_*` cores |
| Multi-law `Temporal` omitting `law_bit` | Both laws map to bit `0`, failing `DuplicateLawBit` |
| Calling `.fold().liveness(...)` | Folded spaces cannot prove liveness; only `try_liveness*` accept folded spaces |
| Including `last_out` inside `Sut.observe` or `Snapshot.save` | Splits concrete realizations and breaks `refine_out` |
| Writing `FailureKind.Custom("custom:foo")` | Double-prefixes to `custom:custom:foo` |
| Calling `verify.all_break([])` | Fails with `"no mutants checked"` |
| Passing `verify.breaks` without `op:`/`kind:` | Mutant can pass by tripping an unrelated bug |
