import io
import re
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

import audit_concurrency

SKILL_ROOT = Path(__file__).resolve().parent.parent


def extract_blood_blocks(md_path: Path) -> list[str]:
    text = md_path.read_text(encoding="utf-8")
    return re.findall(r"```blood\n(.*?)```", text, flags=re.DOTALL)


class ConcurrencyAuditorTests(unittest.TestCase):
    def test_catches_blockers_and_advisories_with_exact_lines(self):
        source = (
            "fn f(items: Vec<u64>, m: Shared<u64>, ch: Channel<u64>, fd: Fd) {\n"
            "    par_for_chunks_mut(items, 0, { i, c => () })\n"
            "    let _t = fork { Shared.with_mutex(m) { mut v => v += 1 } }\n"
            "    let _x = ch.recv()\n"
            "    ch.send(1)\n"
            "    std.sys.Net.send(fd, b\"hi\")\n"
            "}\n"
        )
        findings = audit_concurrency.check_text(source)
        by_rule = {rule: (line, level) for line, level, rule, _ in findings}
        self.assertEqual(by_rule["par_for_chunks_zero"], (2, "error"))
        self.assertEqual(by_rule["closure_in_fork"], (3, "error"))
        self.assertEqual(by_rule["non_waking_cancel_wait"], (4, "warn"))
        self.assertEqual(by_rule["blocking_channel_send"], (5, "warn"))
        self.assertEqual(by_rule["net_send_partial_write"], (6, "warn"))

    def test_ignores_comments_and_strings(self):
        source = '// par_for_chunks_mut(xs, 0, f)\nlet s = "ch.recv() fork { Shared.with_mutex(m) { } }"\n'
        self.assertEqual(audit_concurrency.check_text(source), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        md_files = [SKILL_ROOT / "SKILL.md", *sorted((SKILL_ROOT / "references").glob("*.md"))]
        count = 0
        for md in md_files:
            for block in extract_blood_blocks(md):
                count += 1
                blockers = [f for f in audit_concurrency.check_text(block) if f[1] == "error"]
                self.assertEqual(blockers, [], f"unexpected blockers in {md}: {blockers}")
        self.assertGreater(count, 0)

    def test_empty_directory_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            with redirect_stderr(io.StringIO()):
                self.assertEqual(audit_concurrency.main([td]), 2)


if __name__ == "__main__":
    unittest.main()
