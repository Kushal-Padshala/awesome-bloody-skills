---
name: blood-sim-fault-injection
description: Use when writing deterministic simulation or fault-injection tests with std.sim (SimHost, NetEnv, SimDisk, SimFs, SimFsFaults, SimNet, SimNetStore, NetFaults, SimPoll, SimClock, SimRandom, SimEnvStore), virtual-time partition/heal loops, shared-tape Env.open_gen/close_gen + std.Gen.FromTape runs, TapeCtrl.take_tape checkouts, or sim_fs_cut_sweep crash-consistency sweeps.
---

# Blood `std.sim` Deterministic Fault Injection

Playbook for single-tape, virtual-clock deterministic simulation testing (network faults, partitions, disk crashes, `cut_sweep`) in `anomalyco/blood` (`v0.0.19`). Assumes the base `blood` skill is already loaded.

## Exact `provide { ... }` Layer Stacks

| Bundle | Required Store Layers (before bundle) | Notes |
|---|---|---|
| `std.sim.SimHost` | `SimTapeStore, SimClockStore, SimNetStore, SimDisk, SimEnvStore, SimHost` | Supplies `Clock`, `Random`, `Fs`, `Net`, `Poll`, `Env`, `Stdio.Null`, `Process.Test` |
| `std.sim.NetEnv` | `SimTapeStore, SimClockStore, SimNetStore, NetEnv` | Supplies `Clock`, `Net`, `Poll`. **No DNS:** add `std.sys.Dns.Memory` + `std.sys.DnsTable` if needed |

```blood
provide { SimTapeStore, SimClockStore, SimNetStore, SimDisk, SimEnvStore, SimHost } {
    Env.seed(77)
    let (client, server): (std.os.Fd, std.os.Fd) = SimNet.pair()?
    defer std.sys.Net.close_quiet(move client)
    defer std.sys.Net.close_quiet(move server)

    Env.set_net_faults(NetFaults {
        short_io: true,
        eagain_one_in: 3,
        reset_one_in: 0,
        base_delay_ns: 5_000_000,
        max_jitter_ns: 10_000_000,
        drop_one_in: 0,
        connect_timeout_one_in: 0,
    })
    let a = Endpoint.host(SIMNET_LOOPBACK)
    let b = Endpoint.loopback(9500)
    Env.partition_both(a, b)          // or one-way: Env.partition(a, b)
    Env.advance(std.time.millis(5))   // clamps negative durations (incl. i64.MIN) to 0, still calls deliver_due
    Env.disk_crash()                  // tape-driven power loss on SimDisk
    Env.heal_both(a, b)               // or Env.heal(a, b) / Env.heal_all()

    let draws = Env.draws()
    Env.replay_strict(draws)
    assert Env.check_exact() is .None
}
```

`Env.seed(s)`, `Env.replay(draws)`, and `Env.replay_strict(draws)` reset `TapeCtrl`, `ClockCtrl`, and `NetCtrl` (they do **not** reset `SimDisk` or `SimEnvStore` — reset disk with `Disk.run(SimOp.Reset)` if reusing the same `SimDisk` scope).

## Shared-Tape `Env.open_gen` / `TapeCtrl.take_tape` Trap Rules

```blood
let h = std.gen.open(std.gen.State { tape: std.tape.fresh(2026), events: [] })
provide { SimTapeStore, SimClockStore, SimNetStore, SimRandom, std.Gen.Memory(h) } {
    Env.seed(2026)
    let lease = Env.open_gen()
    defer { Env.close_gen(move lease) }   // MUST stay in the OUTER std.Gen scope
    let out = provide { std.Gen.FromTape } {
        std.Gen.sometimes("hit", true)
        (std.Gen.bool(), std.sys.Random.bytes(4u64)?)
    }
    let _ = out
}
let final_st = std.gen.close(move h)
```

- **`Env.close_gen(move lease)` scope trap:** calling `Env.close_gen` inside `provide { std.Gen.FromTape }` routes `std.Gen.put_tape` to `TapeCtrl.put_tape` with no tape checked out and **traps**. Always pair `Env.open_gen()` with `defer { Env.close_gen(move lease) }` in the outer `std.Gen` scope so `fails` exits still restore the displaced tape and forward drained `sometimes` events.
- **While `Env.open_gen()` is active:** `Env.seed`, `TapeCtrl.seed`, `load`, `load_strict`, and `load_tape` ALL **trap** (`assertion_failed`). Non-reentrant on the same `TapeCtrl`.
- **Standalone `std.Gen.FromTape`:** without `Env.open_gen()` (`!runner_owned`), `TapeCtrl.record_sometimes` is a silent no-op.
- **While `TapeCtrl.take_tape()` is checked out:** `seed`, `load_tape`, `pick`, `uint_span`, `draws`, `check_exact`, and `replay_token` ALL **trap**. Always guard checkouts with `defer { TapeCtrl.put_tape(move t, tok) }`.

## `SimFsFaults` & Shrinking Invariants

| Field | Default | Effect |
|---|---|---|
| `eio_at` | required (`0`) | Fail the `N`th write/sync/truncate with `EIO` (`0`: never) |
| `space` | required (`0`) | Fail growth past `space` bytes with `ENOSPC` (`0`: uncapped) |
| `eintr_mask` | `0` | Bit `i` (`0..63`, 0-indexed) fails the `i`th I/O call with `EINTR`; changing mask resets `eintr_ops = 0` |
| `read_eio_at` | `0` | Fail the `N`th read op with `EIO` |
| `meta_eio_at` | `0` | Fail the `N`th metadata op (`list`/`stat`/`remove`/etc.) with `EIO` |
| `short_write_at` | `0` | Apply a partial write prefix then fail `EIO` |
| `drop_dirty_on_sync_eio` | `false` | Drop dirty file pages when `sync` fails `EIO` |
| `ordered_volatile` | `false` | `SyncMode.Ordered` records a volatile global `SimBarrier` instead of flushing durable storage |
| `subsector_tear` | `false` | Adds intra-512 B partial sector tears to crash outcomes |

- **Shrinking invariant (`simnet_roll`):** `one_in == 0` never fires; `one_in == 1` always fires (still calls `TapeCtrl.pick(1)` for tape alignment); `one_in >= 2` fires when `TapeCtrl.pick(one_in) == 1` — so choice **`0` always takes the healthy path**, letting ShortLex shrinking strip unnecessary faults. Same holds for `sim_fs_faults_from` and `sim_fs_crash_from`.

## Crash-Consistency Cut Sweep (`sim_fs_cut_sweep`)

```blood
priv layer MyCutTarget: std.sim.CutSweepTarget needs { std.sys.Fs } {
    fn setup() fails { std.sys.IoError } { setup_tree()? }
    fn run() fails { std.sys.IoError } { write_durable_op()? }
    fn verify() -> bool fails { std.sys.IoError } { tree_is_valid()? }
}
let sweep = provide { std.sim.SimDisk, std.sys.SimFs, MyCutTarget } {
    std.sim.sim_fs_cut_sweep()?
}
assert sweep.baseline() && sweep.passed()
```

- **Check count:** `CUT_CRASH_SEEDS * (1 + 2 * edges)` where `CUT_CRASH_SEEDS = 16` (`16` post-completion crash replays + `16` before and `16` after every mutating edge `1..=edges`).
- **Cut signal (`CUT_ERRNO = 91`):** cuts fail as `IoError.Other { code: 91 }` (no trap, no `Process` cap). Once fired, **every subsequent mutating or sync op also fails `91`** so `errdefer` cleanup cannot hide leftover temp files.
- **`first_bad()`:** returns `(0, true)` when the **post-completion** crash replay failed (or `run` failed on a post-completion pass), or `(edge_idx, before)` for the first failing cut.

Full `SimOp`/`SimOut`, controller services, `SimFs` crash modes, `SimNet`/`SimPoll` details, and `SimEnvStore`: [sim-fault-injection-reference.md](references/sim-fault-injection-reference.md).

## Offline Auditor

From this skill's directory, run [`python3 scripts/audit_sim.py <dir-or-files>`](scripts/audit_sim.py). The auditor checks common lexical patterns, not control flow. Use a cut-sweep test to verify that `CutSweepTarget.run` propagates the cut error.
- Exit `0`: clean or advisory-only (`--strict` promotes advisories).
- Exit `1`: blocking defects (`sim_close_gen_inside_from_tape`, `sim_seed_inside_open_gen`, `sim_host_missing_store`, `sim_netenv_missing_store`).
- Exit `2`: missing input, a directory with no `.blood` files, or an unreadable or non-UTF-8 file.

## Common Mistakes & Red Flags

| Red Flag | Why It Fails |
|---|---|
| `provide { SimHost }` missing any of the 5 stores | Fails capability resolution |
| `provide { NetEnv }` assuming DNS is included | Add `std.sys.Dns.Memory` + `std.sys.DnsTable` |
| Calling `Env.close_gen` inside `provide { std.Gen.FromTape }` | Traps in `TapeCtrl.put_tape` |
| Calling `Env.seed` / `TapeCtrl.seed` / `load*` while `open_gen` is active | Traps with `assertion_failed` |
| `TapeCtrl.take_tape()` without `defer { put_tape(...) }` | Traps later tape ops on early `?` exit |
| Catching/swallowing `IoError` code `91` in `CutSweepTarget.run` | Breaks `sim_fs_cut_sweep` cut detection |
