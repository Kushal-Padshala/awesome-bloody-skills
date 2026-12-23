import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import audit_perf_verify

SKILL_ROOT = Path(__file__).resolve().parent.parent


def extract_blood_blocks(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return re.findall(r"```blood\n(.*?)```", text, flags=re.DOTALL)


class PerfVerifyAuditorTests(unittest.TestCase):
    def test_catches_blockers_and_advisories_with_exact_lines(self):
        code = (
            "pub fn bench_bad(mut b: std.perf.Bencher) -> u64 fails { IoError } { 0 }\n"
            "fn drain(mut v: Vec<u64>) { let _ = v.remove(0) }\n"
            "@budget(max_heap_allocs: 0)\n"
            "fn hot(x: u8x64) -> u64 { 0 }\n"
            "fn f() { let _ = std.sys.Uring.open(); let _ = std.os.SyncMode.Ordered }\n"
        )
        findings = audit_perf_verify.check_text(code)
        by_rule = {rule: (line, level) for line, level, rule, _ in findings}
        self.assertEqual(by_rule["bench_bad_signature"], (1, "error"))
        self.assertEqual(by_rule["vec_remove_zero"], (2, "warn"))
        self.assertEqual(by_rule["budget_on_non_test_fn"], (3, "warn"))
        self.assertEqual(by_rule["simd_u8x64"], (4, "warn"))
        self.assertEqual(by_rule["uring_open"], (5, "warn"))
        self.assertEqual(by_rule["sync_ordered_macos"], (5, "warn"))

    def test_rejects_invalid_bench_signatures(self):
        for signature in (
            "() -> u64",
            "(b: std.perf.Bencher) -> u64",
            "(mut b: u64) -> u64",
            "(mut b: std.perf.Bencher, n: u64) -> u64",
            "(mut b: std.perf.Bencher)",
            "<T>(mut b: std.perf.Bencher) -> u64",
            "(mut b: std.perf.Bencher) -> i32",
            "(mut b: std.perf.Bencher) -> u64\n    needs { Timer }",
            "(mut b: std.perf.Bencher) -> u64\n    requires { true }",
        ):
            with self.subTest(signature=signature):
                code = f"// benchmark\npub fn bench_trial{signature} {{ 0u64 }}\n"
                findings = [(line, level, rule) for line, level, rule, _ in audit_perf_verify.check_text(code)]
                self.assertEqual(findings, [(2, "error", "bench_bad_signature")])

    def test_accepts_multiline_bench_signature_and_ignores_private_helpers(self):
        code = (
            "pub fn bench_trial(\n"
            "    mut bencher: std.perf.Bencher, // runner\n"
            ") -> u64\n"
            "{ 0u64 }\n"
            "fn bench_helper() {}\n"
        )
        self.assertEqual(audit_perf_verify.check_text(code), [])

    def test_remove_zero_only_fails_in_strict_mode(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "example.blood"
            path.write_text("fn drop_key(mut m: Map<u64, u64>) { let _ = m.remove(0) }\n", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(audit_perf_verify.main([str(path)]), 0)
                self.assertEqual(audit_perf_verify.main(["--strict", str(path)]), 1)

    def test_ignores_comments_and_strings(self):
        code = '// v.remove(0)\nlet s = "v.remove(0) u8x64 Uring.open()"\n'
        self.assertEqual(audit_perf_verify.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        md_files = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]
        count = 0
        for md in md_files:
            for block in extract_blood_blocks(md):
                count += 1
                blockers = [f for f in audit_perf_verify.check_text(block) if f[1] == "error"]
                self.assertEqual(blockers, [], f"unexpected blockers in {md}: {blockers}")
        self.assertGreater(count, 0)

    def test_empty_directory_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(audit_perf_verify.main([td]), 2)


if __name__ == "__main__":
    unittest.main()
