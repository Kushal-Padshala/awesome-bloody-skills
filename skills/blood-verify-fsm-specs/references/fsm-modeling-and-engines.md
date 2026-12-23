# `pkg/verify` FSM Modeling & Engine Reference (`v0.0.19`)

## `FailureKind` & `Witness<A>` Vocabulary

- **Built-in `FailureKind` variants:** `DiffDiverge`, `ConformRefused`, `ConformAccepted`, `ConformDrift`, `ConformOutput`, `ConformReset`, `ConformRestore`, `HistoryMalformed`, `Linearizability`, `InitNone`, `StepNone`, `Deadlock`, `Liveness`, `DuplicateLawBit`, `SymmetryNonIdempotent`, `SymmetryUnsound`, `Reach { kind, name }`, `ReachSiteMismatch { name }`, `ReachWatermarkMismatch { name }`, and `Custom(str)` (formatted `custom:<name>`).
- **`Witness<A>` variants:** `Trace { steps, root }`, `Lasso { stem, cycle, root }`, `Edge { steps, stutters, root }`, `Tape { witness: TapeWitness }`.
- **`ProofStats`:** `Graph { states, edges, depth, folded, sccs, fair }` or `Linear { calls, configs, keys }`.
- **Default suite names (when `options.name == ""`):** `"property"`, `"compare"`, `"explore"`, `"liveness"`, `"conform"`, `"refine"`, `"linearizable"`, `"campaign"`, `"sweep"`, `"walk"`.

## Linearizability (`linear.blood`)

- Uses Wing–Gong search with Lowe's memo over coupled key components (independent keys stay singletons; keys linked by per-client program order not implied by strict real time are checked jointly).
- `Call.completed<A>(client: u16, invoke_t, return_t, key, move op)`.
- `Call.indeterminate<A>(client: u16, invoke_t, key, move op)` models Porcupine `:info` calls (`return_t: .None`): may linearize at any time `>= invoke_t` or not at all.
- Malformed calls (`return_t < invoke_t`) yield `Violated` (`FailureKind.HistoryMalformed`).
- `LinearOptions { max_configs = 1_000_000, shrink_replays = 512, name = "", replay = "" }`.

## Campaigns, `Trial`, & `Spec.walk` (`run.blood`, `model.blood`)

- `Spec.campaign` / `Spec.try_campaign` / `Spec.sweep` take `CampaignOptions { seed = 1, trials = 128, max_steps = 64, shrink_replays = 256, name = "" }`.
- `Spec.walk` is the one asserting driver with no `try_walk` core; takes `WalkOptions { max_steps = 64, deadlock = false, name = "" }`, needs `{ std.Gen, std.test.Asserts }`, requires `Exact<M, S>`, and marks drift/draw limits as rejected.
- **`Trial.take_tape` / `Trial.put_tape`:** judges moving the tape out MUST return it via `put_tape` before `Judge.run` returns; forgetting or double-taking reports `Unknown(.Internal)`.
- **`Trial.record_span(start, end, tag)`:** when `len_slot` is `Some`, keep the tape **held** (not taken out) when calling `record_span` so it mirrors the span via `t.mark(ls, start)` when `t.at == end`.
- Shrinking (`ShrinkCursor`) is heuristic (`SCAN_LIMIT = 64`), producing small — not guaranteed globally minimal — witnesses.
- Only `ModelJudge` tapes replay directly through `Spec.replay_trace(tok, max_steps)`.

## Reachability & Swarm Masks (`reach.blood`)

- `ReachTracker` is zero-ambient-state: predeclare required sites with `rt.expect(.Always | .Sometimes | .Reachable, name)` to catch vacuous passes.
- `SwarmMask` (max 64 bits): `swarm_mask`, `swarm_fault_mask`, `active_count`, `pick_enabled`.

## Stateless Concurrency Explorer (`conc.blood`)

Separate from `Proof<A>`, `std.Tape`, `FailureId`, `bt1_`, and `ShrinkCursor`:
- `explore_dfs`, `explore_dpor` (DPOR with sleep sets) over deterministic `Vec<u16>` schedule `choices`.
- Uses `ConcVerdict`, `ConcFailure`, `shrink_choices`, `format_conc_failure`.
- Includes `RelayDetector` (`RelayStatus`) for non-progress wake detection and `WeakMem` (`SC_OBJ`) for explicit view-based memory models.

## Modeling Patterns from `pkg/verify/*_spec_tests.blood`

- **Ghost specification registers:** add abstract fields (e.g., `acked_durable_tag`) solely to express safety invariants (`Model.check`) without altering protocol behavior.
- **Fault-enum mutants:** parameterize the model struct with `bug: MyBug` (with `.None` as the clean protocol) so one model drives both proof and every `verify.breaks` mutant.
- **Avoiding false deadlocks:** emit an `Idle` self-loop in `actions` **only** when `out.len() == 0 && done(s)`, keeping `deadlock: true` strict for stuck non-terminal states.
- **Verdict cache:** pure (`needs {}`, fiber-free) tests cache verdicts in the store keyed by compiler image, target, `BLOOD_*`, and transitive cone digest; bypass with `BLOOD_NO_VERDICT_CACHE=1`.
