import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

import audit_ffi

SKILL_ROOT = Path(__file__).resolve().parent.parent


def extract_blood_blocks(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return re.findall(r"```blood\n(.*?)```", text, flags=re.DOTALL)


class FfiAuditorTests(unittest.TestCase):
    def test_catches_export_and_signal_safe_blockers(self):
        code = (
            '@export("bad_fail") pub fn bad_fail() -> i32 fails { Err } { 0 }\n'
            '@export("bad_ret") pub fn bad_ret(x: [u8]) -> [u8] { x }\n'
            '@c_fn("on_sig", signal_safe: true)\n'
            "pub fn on_sig(sig: i32) {\n"
            "    provide { std.mem.Arena } { () }\n"
            "}\n"
        )
        blockers = [(l, r) for l, lv, r, _ in audit_ffi.check_text(code) if lv == "error"]
        self.assertIn((1, "export_fails_clause"), blockers)
        self.assertIn((2, "export_slice_return"), blockers)
        self.assertIn((5, "signal_safe_forbidden"), blockers)

    def test_manifest_warns_wildcard_only_symbols(self):
        manifest = 'Package { name: "x" ffi: Ffi { symbols: ["*"] } }\n'
        warns = [(l, r) for l, lv, r, _ in audit_ffi.check_text(manifest, is_manifest=True) if lv == "warn"]
        self.assertEqual(warns, [(1, "wildcard_only_ffi_symbols")])

    def test_ignores_comments_and_strings(self):
        code = '// wasm32-wasip1\nlet msg = "@export(\\"x\\") pub fn x() -> [u8] {}"\n'
        self.assertEqual(audit_ffi.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        md_files = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]
        count = 0
        for md in md_files:
            for block in extract_blood_blocks(md):
                count += 1
                is_manifest = "Package {" in block or "Workspace {" in block
                blockers = [f for f in audit_ffi.check_text(block, is_manifest=is_manifest) if f[1] == "error"]
                self.assertEqual(blockers, [], f"unexpected blockers in {md}: {blockers}")
        self.assertGreater(count, 0)

    def test_empty_directory_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(audit_ffi.main([td]), 2)


if __name__ == "__main__":
    unittest.main()
