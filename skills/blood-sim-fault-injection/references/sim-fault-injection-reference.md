# `std.sim` Fault-Injection Reference (`v0.0.19`)

## Controller Services

| Service | Layer | Key Methods |
|---|---|---|
| `TapeCtrl` | `SimTapeStore()` | `seed`, `load`, `load_strict`, `load_tape`, `take_tape`→`(std.Tape, u64)`, `put_tape`, `record_sometimes`, `enter_gen`, `leave_gen`, `pick`, `uint_span`, `draws`, `check_exact`, `replay_token` |
| `ClockCtrl` | `SimClockStore()` | `now_ns`, `peek_ns`, `wall_now`, `advance`, `set_mono`, `set_wall_base`, `set_wall_skew`, `set_step`, `sleep`, `sleeps`, `reset` |
| `NetCtrl` | `SimNetStore()` | `socket`, `listen`, `accept`, `connect`, `connect_start`/`finish`, `send_chunk`, `recv_chunk`, `readable`, `shutdown_write`, `bind`, `send_to`, `recv_from`, `close`, `deliver_due`, `next_delivery_ns`, `faults`/`set_faults`, `partition`/`partition_both`/`heal`/`heal_both`/`heal_all`, `reset_socket`, `open_socket_count`, `in_flight_count`, `partition_count`, `reset` |
| `std.sim.Disk` | `std.sim.SimDisk()` | `run(SimOp) -> SimOut`, `crash(seed)`, `crash_from(mut t)`, `faults(SimFsFaults)`, `faults_from(mut t, max_eio_op, max_space)` |
| `EnvCtrl` | `SimEnvStore()` | `set`, `push_arg`, `set_hostname`, `var`, `var_bytes`, `vars_bytes`, `arg`, `arg_bytes`, `hostname` |

## `SimFs` Two-Tier Crash Semantics (`std/sim/fs.blood`)

- Every file has a `live` tier (what reads see) and a `disk` tier (what survives power loss). `Fs.sync` on a file lands its bytes; `Fs.sync` on a directory lands its pending creates/renames/removes.
- `Fs.write` (`SimOp.Write`) models whole-file atomic replacement (`std.os.save_atomic`): durable immediately on return with a fresh inode, leaving open fds/hardlinks on the old inode.
- **`sim_fs_crash` / `sim_fs_crash_from`:**
  1. If `ordered_volatile` recorded `SimBarrier` entries (`SyncMode.Ordered`), picks a barrier cutoff (choice `0..=n_bar`).
  2. Each directory's unlanded names land or drop wholesale (choice `0` drops on tape).
  3. Each dirty durable file picks from: keep `base` (`0`), land whole `cur` (`1`), tear at prefix offset (`2`), random 512 B subset of differing sectors (`3`), optional intra-512 B `subsector_tear` (`4`), or zero-extend `base` to `cur.len()`.
  4. Resets `live` to `disk`, clears all barriers, pending renames/exchanges/origins, open fds, and locks.
- **`SimOp` extras:** `Cut { at, before }`, `CutState`, `CutCrash { seed }`, `Dump` (sorted `(path, bytes)`), `Reset`, `OrderedVolatile`, `SyncAs { fd, mode }`, `Exchange { from, to }`, `Link`, `Symlink`, `SetTimes`, `Lock`.
- **`SimOut` variants:** `Done`, `Bytes`, `Text`, `Entries`, `Meta`, `Flag`, `Fd`, `Cut { edges, hit }`, `Files`.
- **`SimFsFaults`:** `eintr_mask` is 0-indexed (`bit = fs.eintr_ops`) and changing it resets `eintr_ops = 0`. Whole-file lock conflicts fail `EAGAIN` even with no faults configured.

## `SimNet` & `SimPoll` Details (`std/sim/net.blood`)

- Constants: `SIMNET_FD_BASE = 100` (separate from stdio `0..2` and `SimFs` `3..`), `SIMNET_EPHEMERAL_BASE = 49152`, `SIMNET_LOOPBACK = 0x7f000001`, `SIMNET_LOOPBACK_V6 = Ipv6Addr { hi: 0, lo: 1 }`.
- `Endpoint` helpers: `any()`, `host(addr)`, `of(addr, port)`, `loopback(port)` (`addr == 0` or `port == 0` acts as wildcard).
- Generation tags prevent FD-reuse corruption on delayed close and stale in-flight chunks; closing across an active partition does **not** deliver instant EOF.
- `NetCtrl.listen` validates `ListenOptions` (`reuse_addr: true`, `reuse_port: false`, `backlog <= 0` clamps to `128`) and fails `ENOTSUP` before mutating state or drawing from the tape.
- `Env.step_partition(a, b, flip_one_in)` (`tape_partition_step`): `0` never toggles; returns whether `a` and `b` are partitioned afterward.
- `SimPoll`: advances virtual clock via `ClockCtrl.set_mono` directly to the next packet delivery or timeout deadline without sleeping, then calls `NetCtrl.deliver_due`. Tracks `InterestFlag.Edge` per poller without stealing across pollers.
- `Env.advance(d)`: clamps negative durations (including `i64.MIN`) to `0`, and still runs `NetCtrl.deliver_due(ClockCtrl.peek_ns())` so chunks already due at `now` deliver.

## `SimEnvStore`, `Stdio.Null` & `Process.Test`

- `SimEnvStore` defaults to hostname `"sim-host"` and uses `EnvCase.Exact` on every OS for cross-platform determinism. Invalid names or NUL values in `Env.set_var` are ignored without mutating existing entries.
- `std.sys.Process.Test`: `pid() == 1`, `allows_native_spawn() == false`, `kill` fails `ESRCH`.
- `SimClock`: UTC only (`zone_offset` returns `0`); `set_wall_skew(skew_ns: i64)` shifts wall clock without breaking monotonic `now()`. `set_step(step_ns: u64)` advances monotonic clock after each `now`/`wall` read (`peek_ns` does not step). Both take raw nanoseconds, not `std.time.Duration` (use `Env.advance(d)` for `std.time.Duration`).
- For GPU API fault injection (device loss, deferred fences, `SIM_ISSUER_TAG`), see `pkg/gpu`'s `Gpu.Sim` layer in `blood-ui-gpu-apps`.
