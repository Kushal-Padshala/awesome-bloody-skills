import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

import audit_ui

SKILL_MD = Path(__file__).resolve().parent.parent / "SKILL.md"
BLOOD_BLOCK_RE = re.compile(r"```blood\n(.*?)```", re.DOTALL)


class UiAuditorTests(unittest.TestCase):
    def test_manifest_missing_live_relayout_callback(self):
        bad = """
Package {
    deps: [
        Dep { name: "ui", source: .Blood, allow_ffi: true },
    ]
}
"""
        findings = audit_ui.check_text(bad, is_manifest=True)
        self.assertEqual([(f[0], f[1], f[2]) for f in findings], [(4, "error", "ui_missing_live_relayout_cb")])

        good = """
Package {
    deps: [
        Dep { name: "ui", source: .Blood, allow_ffi: true, allow_callbacks: ["blood_ui_live_relayout_cb"] },
    ]
}
"""
        self.assertEqual(audit_ui.check_text(good, is_manifest=True), [])

    def test_detects_blockers_and_advisories(self):
        code = """
struct Cached {
    sid: ui.StyleId,
}
fn demo(mut sh: ui.app.Shell<WinId, Msg>, mut v: ui.View<Msg>) {
    sh.core.fb = 0
    sh.window(WinId.Main, "A", 400.0, 300.0)
    sh.every("t", std.time.seconds(1), Msg.Tick)
    sh.on_close(Msg.Close)
    let st = ui.Style {
        frost: 1.0,
        radius: 8.0,
    }
    let _ = ui.engine.TRI_SHARP_AB
    let _ = lint_layout_frame(fb)
    let same = a.theme == b.theme
    v.on_input(|e| .Pass)
}
"""
        findings = [(f[1], f[2]) for f in audit_ui.check_text(code)]
        self.assertIn(("warn", "ui_style_id_in_struct"), findings)
        self.assertIn(("error", "ui_forbidden_fb_write"), findings)
        self.assertIn(("warn", "ui_shell_on_close_after_global"), findings)
        self.assertIn(("warn", "ui_frost_without_overlay"), findings)
        self.assertIn(("warn", "ui_tri_sharp_linux"), findings)
        self.assertIn(("warn", "ui_lint_layout_frame_no_overflow"), findings)
        self.assertIn(("warn", "ui_theme_direct_eq"), findings)
        self.assertIn(("warn", "ui_on_input_borrow_param"), findings)

    def test_ignores_comments_and_strings(self):
        code = """
// sh.core.fb = 0
// lint_layout_frame(fb)
let s = "ui.engine.TRI_SHARP_AB theme == x"
"""
        self.assertEqual(audit_ui.check_text(code), [])

    def test_field_comparison_is_not_a_write(self):
        code = """
let same = row.a11y_label == other.a11y_label
let same_frame = before.core.fb == after.core.fb
let a11y_label = "example"
"""
        self.assertEqual(audit_ui.check_text(code), [])
        writes = audit_ui.check_text("sh.a11y_label = label")
        self.assertEqual([(f[1], f[2]) for f in writes], [("error", "ui_forbidden_fb_write")])

    def test_clean_on_input_and_overlay_frost_and_on_close(self):
        code = """
fn ok(mut sh: ui.app.Shell<WinId, Msg>, mut v: ui.View<Msg>) {
    sh.window(WinId.Main, "A", 400.0, 300.0)
    sh.on_close(Msg.Close)
    sh.on_quit(Msg.Quit)
    let st = ui.Style { frost: 1.0, overlay: true }
    let same = ui.app.theme_eq(a, b)
    v.on_input(|move e| .Pass)
}
"""
        self.assertEqual(audit_ui.check_text(code), [])

    def test_skill_blood_blocks_have_no_blockers(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        blocks = BLOOD_BLOCK_RE.findall(text)
        self.assertGreaterEqual(len(blocks), 2)
        for idx, block in enumerate(blocks):
            is_manifest = "deps:" in block
            findings = audit_ui.check_text(block, is_manifest=is_manifest)
            blockers = [f for f in findings if f[1] == "error"]
            self.assertEqual(blockers, [], f"block {idx}: {blockers}")

    def test_cli_exit_codes(self):
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            bad_manifest = Path(tmp) / "package.blood"
            bad_manifest.write_text('Package { deps: [ Dep { name: "ui", allow_ffi: true } ] }\n', encoding="utf-8")
            self.assertEqual(audit_ui.main([str(bad_manifest)]), 1)

            warn_file = Path(tmp) / "app.blood"
            warn_file.write_text("let x = ui.engine.TRI_SHARP_AB\n", encoding="utf-8")
            self.assertEqual(audit_ui.main([str(warn_file)]), 0)
            self.assertEqual(audit_ui.main(["--strict", str(warn_file)]), 1)

            invalid = Path(tmp) / "invalid.blood"
            invalid.write_bytes(b"\xff")
            self.assertEqual(audit_ui.main([str(invalid)]), 2)

            empty = Path(tmp) / "empty"
            empty.mkdir()
            self.assertEqual(audit_ui.main([str(empty)]), 2)


if __name__ == "__main__":
    unittest.main()
