import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import audit_sim

SKILL_MD = Path(__file__).resolve().parent.parent / "SKILL.md"
BLOOD_BLOCK_RE = re.compile(r"```blood\n(.*?)```", re.DOTALL)


class SimAuditorTests(unittest.TestCase):
    def test_detects_missing_stores_and_gen_traps(self):
        code = """
fn bad() {
    provide { SimTapeStore, SimHost } {
        let lease = Env.open_gen()
        Env.seed(2u64)
        provide { std.Gen.FromTape } {
            Env.close_gen(move lease)
        }
    }
    provide { SimTapeStore, NetEnv } {
        let _ = 1
    }
}
"""
        findings = [(f[1], f[2]) for f in audit_sim.check_text(code)]
        self.assertIn(("error", "sim_host_missing_store"), findings)
        self.assertIn(("error", "sim_netenv_missing_store"), findings)
        self.assertIn(("error", "sim_close_gen_inside_from_tape"), findings)
        self.assertIn(("error", "sim_seed_inside_open_gen"), findings)

    def test_detects_advisories(self):
        code = """
fn adv() {
    let (t, tok) = TapeCtrl.take_tape()
    let _ = NetFaults { drop_one_in: 1 }
}
"""
        findings = [(f[1], f[2]) for f in audit_sim.check_text(code)]
        self.assertIn(("warn", "sim_take_tape_no_defer_put"), findings)
        self.assertIn(("warn", "sim_net_faults_one_in_one"), findings)

    def test_cut_signal_can_be_inspected_without_swallowing_it(self):
        code = """
fn is_cut(code: i32) -> bool { code == CUT_ERRNO }
let expected = std.sys.IoError { kind: .Other { code: 91 }, path: "" }
"""
        self.assertEqual(audit_sim.check_text(code), [])

    def test_deferred_close_does_not_end_the_lease_immediately(self):
        code = """
fn scenario() {
    let initialized = .{ seed: 7 }
    let lease = Env.open_gen()
    defer { Env.close_gen(move lease) }
    Env.seed(2026)
    provide { std.Gen.FromTape } {
        TapeCtrl.load(draws)
    }
}
"""
        findings = audit_sim.check_text(code)
        self.assertEqual(
            [(f[0], f[1], f[2]) for f in findings],
            [(6, "error", "sim_seed_inside_open_gen"), (8, "error", "sim_seed_inside_open_gen")],
        )

    def test_seed_after_immediate_close_is_not_flagged(self):
        code = """
fn scenario() {
    let lease = Env.open_gen()
    Env.close_gen(move lease)
    Env.seed(2026)
}
"""
        findings = [f[2] for f in audit_sim.check_text(code)]
        self.assertNotIn("sim_seed_inside_open_gen", findings)

    def test_deferred_seed_is_not_treated_as_an_immediate_call(self):
        code = """
fn scenario() {
    let lease = Env.open_gen()
    defer { Env.seed(2026) }
    defer { Env.close_gen(move lease) }
}
"""
        self.assertEqual(audit_sim.check_text(code), [])

    def test_clean_sim_passes(self):
        code = """
fn good() {
    provide { SimTapeStore, SimClockStore, SimNetStore, SimDisk, SimEnvStore, SimHost } {
        Env.seed(7)
        let lease = Env.open_gen()
        defer { Env.close_gen(move lease) }
        provide { std.Gen.FromTape } {
            let _ = std.Gen.bool()
        }
        let (t, tok) = TapeCtrl.take_tape()
        defer { TapeCtrl.put_tape(move t, tok) }
        Disk.crash_from(mut t)
    }
}
"""
        self.assertEqual(audit_sim.check_text(code), [])

    def test_ignores_comments_and_strings(self):
        code = """
// provide { SimHost } {}
let s = "Env.close_gen(move lease) drop_one_in: 1"
"""
        self.assertEqual(audit_sim.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        blocks = BLOOD_BLOCK_RE.findall(text)
        self.assertGreaterEqual(len(blocks), 3)
        for idx, block in enumerate(blocks):
            findings = audit_sim.check_text(block)
            blockers = [f for f in findings if f[1] == "error"]
            self.assertEqual(blockers, [], f"block {idx}: {blockers}")

    def test_cli_exit_codes(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            bad = Path(tmp) / "bad.blood"
            bad.write_text("fn f() { provide { SimHost } { } }\n", encoding="utf-8")
            self.assertEqual(audit_sim.main([str(bad)]), 1)

            warn = Path(tmp) / "warn.blood"
            warn.write_text("fn f() { let _ = NetFaults { eagain_one_in: 1 } }\n", encoding="utf-8")
            self.assertEqual(audit_sim.main([str(warn)]), 0)
            self.assertEqual(audit_sim.main(["--strict", str(warn)]), 1)

            invalid = Path(tmp) / "invalid.blood"
            invalid.write_bytes(b"\xff")
            self.assertEqual(audit_sim.main([str(invalid)]), 2)

            missing = Path(tmp) / "missing.blood"
            self.assertEqual(audit_sim.main([str(missing)]), 2)


if __name__ == "__main__":
    unittest.main()
