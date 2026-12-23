import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

import audit_caps

SKILL_ROOT = Path(__file__).resolve().parent.parent


def extract_blood_blocks(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return re.findall(r"```blood\n(.*?)```", text, flags=re.DOTALL)


class CapsAuditorTests(unittest.TestCase):
    def test_manifest_catches_string_via_and_source(self):
        manifest = (
            "Workspace {\n"
            '    grants: [Grant { via: "http", caps: [.Net] }]\n'
            '    deps: [Dep { name: "http", source: "pkg/http", caps: [.Net] }]\n'
            "}\n"
        )
        findings = audit_caps.check_text(manifest, is_manifest=True)
        self.assertIn((2, "error", "string_grant_via"), [(l, lv, r) for l, lv, r, _ in findings])
        self.assertIn((3, "warn", "dep_string_source"), [(l, lv, r) for l, lv, r, _ in findings])

    def test_catches_block_comment_and_empty_catch(self):
        code = "/* bad */\nlet x = f() catch { _ => () }\n"
        blockers = [(l, r) for l, lv, r, _ in audit_caps.check_text(code) if lv == "error"]
        self.assertEqual(blockers, [(1, "block_comment"), (2, "empty_catch_swallow")])

    def test_ignores_catch_inside_string_or_line_comment(self):
        code = '// catch { _ => () }\nlet s = "catch { _ => () }"\n'
        self.assertEqual(audit_caps.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        md_files = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]
        count = 0
        for md in md_files:
            for block in extract_blood_blocks(md):
                count += 1
                is_manifest = "Workspace {" in block or "Package {" in block
                blockers = [f for f in audit_caps.check_text(block, is_manifest=is_manifest) if f[1] == "error"]
                self.assertEqual(blockers, [], f"unexpected blockers in {md}: {blockers}")
        self.assertGreater(count, 0)

    def test_empty_directory_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(audit_caps.main([td]), 2)


if __name__ == "__main__":
    unittest.main()
