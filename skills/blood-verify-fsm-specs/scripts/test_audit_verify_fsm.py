import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import audit_verify_fsm

SKILL_MD = Path(__file__).resolve().parent.parent / "SKILL.md"
BLOOD_BLOCK_RE = re.compile(r"```blood\n(.*?)```", re.DOTALL)


class VerifyFsmAuditorTests(unittest.TestCase):
    def test_detects_blockers(self):
        code = """
struct Bad {
    @verify.Statechart(phase: true) a: PhaseA,
    @verify.Statechart(phase: true) b: PhaseB,
}
impl verify.Temporal<S, A, P, L> for M {
    fn law_bit(_m: Self, _l: L) -> u8 { 64u8 }
}
fn check() {
    let v = verify.breaks("m", sp.explore(.{ name: "x" }).verdict, op: .Some("s"), kind: .Some(.Deadlock))
    sp.fold().liveness(space, .{ name: "x" })
}
"""
        findings = [(f[1], f[2]) for f in audit_verify_fsm.check_text(code)]
        self.assertIn(("error", "verify_multiple_phase_fields"), findings)
        self.assertIn(("error", "verify_law_bit_out_of_range"), findings)
        self.assertIn(("error", "verify_asserting_in_breaks"), findings)
        self.assertIn(("error", "verify_liveness_on_folded"), findings)

    def test_law_bit_checks_literal_returns_not_intermediate_values(self):
        code = """
fn law_bit(_m: Self, l: L) -> u8 { match l { .One => 0u8, .Two => 64u8 } }
fn law_bit(_m: Self, _l: L) -> u8 { 128u8 - 127u8 }
fn law_bit(_m: Self, l: L) -> u8 { match l { .One => 128u8 - 127u8, .Two => 63u8 } }
fn law_bit(_m: Self, _l: L) -> u8 { 1_00u8 }
"""
        findings = audit_verify_fsm.check_text(code)
        self.assertEqual(
            [(f[0], f[1], f[2]) for f in findings],
            [(2, "error", "verify_law_bit_out_of_range"), (5, "error", "verify_law_bit_out_of_range")],
        )

    def test_detects_advisories(self):
        code = """
impl verify.Temporal<S, A, P, L> for M {
    fn holds(_m: Self, _p: P, _s: S) -> bool { true }
    fn law(_m: Self, a: A) -> Option<L> { .Some(.One) }
    fn properties(_m: Self, mut props: Vec<verify.Property<P>>, mut fair: Vec<verify.Fairness<L>>) {
        fair.push(.Weak { law: .One })
        fair.push(.Strong { law: .Two })
    }
}
fn check() {
    let _ = verify.FailureKind.Custom("custom:bad")
    let _ = verify.all_break([])
    let _ = verify.breaks("m", proof, .{})
}
"""
        findings = [(f[1], f[2]) for f in audit_verify_fsm.check_text(code)]
        self.assertIn(("warn", "verify_duplicate_law_bit_zero"), findings)
        self.assertIn(("warn", "verify_custom_prefix_collision"), findings)
        self.assertIn(("warn", "verify_empty_all_break"), findings)
        self.assertIn(("warn", "verify_breaks_unpinned"), findings)

    def test_clean_spec_passes(self):
        code = """
impl verify.Temporal<S, A, P, L> for M {
    fn holds(_m: Self, _p: P, _s: S) -> bool { true }
    fn law(_m: Self, a: A) -> Option<L> { .Some(.One) }
    fn law_bit(_m: Self, l: L) -> u8 { match l { .One => 0, .Two => 1 } }
    fn properties(_m: Self, mut props: Vec<verify.Property<P>>, mut fair: Vec<verify.Fairness<L>>) {
        fair.push(.Weak { law: .One })
        fair.push(.Weak { law: .Two })
    }
}
fn check() {
    let p = sp.try_explore(.{ name: "x" }).verdict
    assert verify.all_break([
        verify.breaks("m", p, op: .Some("wal"), kind: .Some(verify.FailureKind.Custom("bad"))),
    ]) == Result.Ok(1)
}
"""
        self.assertEqual(audit_verify_fsm.check_text(code), [])

    def test_ignores_comments_and_strings(self):
        code = """
// sp.fold().liveness(space, .{})
// verify.all_break([])
let s = "FailureKind.Custom(\\"custom:nope\\")"
"""
        code += '''
let example = """FailureKind.Custom("custom:nope")"""
'''
        self.assertEqual(audit_verify_fsm.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        blocks = BLOOD_BLOCK_RE.findall(text)
        self.assertGreaterEqual(len(blocks), 1)
        for idx, block in enumerate(blocks):
            findings = audit_verify_fsm.check_text(block)
            blockers = [f for f in findings if f[1] == "error"]
            self.assertEqual(blockers, [], f"block {idx}: {blockers}")

    def test_cli_exit_codes(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            bad = Path(tmp) / "bad.blood"
            bad.write_text("fn f() { sp.fold().liveness(s, .{}) }\n", encoding="utf-8")
            self.assertEqual(audit_verify_fsm.main([str(bad)]), 1)

            warn = Path(tmp) / "warn.blood"
            warn.write_text("fn f() { let _ = verify.all_break([]) }\n", encoding="utf-8")
            self.assertEqual(audit_verify_fsm.main([str(warn)]), 0)
            self.assertEqual(audit_verify_fsm.main(["--strict", str(warn)]), 1)

            invalid = Path(tmp) / "invalid.blood"
            invalid.write_bytes(b"\xff")
            self.assertEqual(audit_verify_fsm.main([str(invalid)]), 2)

            missing = Path(tmp) / "nope.blood"
            self.assertEqual(audit_verify_fsm.main([str(missing)]), 2)


if __name__ == "__main__":
    unittest.main()
