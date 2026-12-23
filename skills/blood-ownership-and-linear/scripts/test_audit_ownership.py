import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import audit_ownership

SKILL_ROOT = Path(__file__).resolve().parent.parent


def extract_blood_blocks(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return re.findall(r"```blood\n(.*?)```", text, flags=re.DOTALL)


class OwnershipAuditorTests(unittest.TestCase):
    def test_blocks_planted_defects_with_exact_lines(self):
        source = (
            "fn f(mut dst: Vec<str>, more: Vec<str>, raw: std.bytes.Bytes, m: Map<str, u64>, k: str) {\n"
            "    let _t = raw.to_str()?.clone()\n"
            "    let _x = move dst[0]\n"
            "    dst.append_cloned(more)\n"
            "    let _s = Vec.slice(dst, 0, 1)\n"
            "    let _c = m.contains(k.clone())\n"
            "}\n"
        )
        findings = audit_ownership.check_text(source)
        by_rule = {rule: line for line, level, rule, _ in findings if level == "error"}
        self.assertEqual(
            by_rule,
            {
                "to_str_clone": 2,
                "move_from_index": 3,
                "append_cloned": 4,
                "vec_slice": 5,
                "borrowed_key_clone": 6,
            },
        )

    def test_ignores_comments_and_string_literals(self):
        source = (
            "// raw.to_str()?.clone() move v[0] Vec.slice(v, 0, 1)\n"
            'let s = "dst.append_cloned(more) m.contains(k.clone())"\n'
            'let r = r#"raw.to_str()?.clone()"#\n'
            'let m = """\n'
            "move v[0]\n"
            '"""\n'
        )
        self.assertEqual(audit_ownership.check_text(source), [])

    def test_advisories_do_not_block_without_strict(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sample.blood"
            p.write_text("fn g(s: str) {\n    let tail = s[1..3]\n}\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = audit_ownership.main([str(p)])
            self.assertEqual(rc, 0)
            self.assertIn("unannotated_slice_let", out.getvalue())
            with redirect_stdout(io.StringIO()):
                rc_strict = audit_ownership.main(["--strict", str(p)])
            self.assertEqual(rc_strict, 1)

    def test_skill_blood_blocks_have_no_blockers(self):
        md_files = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]
        count = 0
        for md in md_files:
            for block in extract_blood_blocks(md):
                count += 1
                blockers = [f for f in audit_ownership.check_text(block) if f[1] == "error"]
                self.assertEqual(blockers, [], f"unexpected blockers in {md}: {blockers}")
        self.assertGreater(count, 0)

    def test_empty_or_missing_directory_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(audit_ownership.main([td]), 2)
                self.assertEqual(audit_ownership.main([str(Path(td) / "missing")]), 2)


if __name__ == "__main__":
    unittest.main()
