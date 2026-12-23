import io
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import check_migration


class MigrationCheckerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write_source(self, source):
        file = self.root / "port.blood"
        file.write_text(source, encoding="utf-8")
        return file

    def run_checker(self, *paths):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = check_migration.main(["check_migration.py", *map(str, paths)])
        return status, stdout.getvalue(), stderr.getvalue()

    def test_ignores_migration_syntax_in_comments_and_literals(self):
        source = "\n".join([
            "// Discuss /*, Rust::path, and let mut in docs.",
            'let a = "/* // hand: Rust::path"',
            'let b = r#"quotes " and // hand: let mut x"#',
            'let c = """',
            "    /* let mut x = String::new()",
            "    // hand: this is inside a block string",
            '    """',
            'let d = b"// hand: /*"',
            "let quote: u8 = '\"' // /* let mut x",
            "let arg = std.os.args()[1]",
        ])
        self.assertEqual(check_migration.check_file(self.write_source(source)), [])

    def test_reports_code_and_real_hand_stamp_at_original_lines(self):
        source = "\n".join([
            'let message = """',
            "    let mut ignored = String::new()",
            '    """',
            "let mut x = y / z; // Rust::path",
            "/* unsupported comment */",
            "/// hand: clone explanation",
            "priv fn read(x: &'a str) {}",
            "let val = Some(x)",
            "let matched = match x { Some(v) => v, None => 0 }",
        ])
        result = check_migration.check_file(self.write_source(source))
        self.assertEqual([(line, rule) for line, rule, _ in result], [
            (4, "rust_let_mut"),
            (4, "trailing_semicolon"),
            (5, "block_comment"),
            (6, "blood_hand_stamp"),
            (7, "rust_lifetime"),
            (8, "rust_bare_variant_expr"),
        ])

    def test_slice_finding_is_advisory(self):
        self.write_source("let tail = text[1..]")
        status, out, err = self.run_checker(self.root)
        self.assertEqual(status, 0)
        self.assertIn("[unannotated_slice_view]", out)
        self.assertEqual(err, "")

    def test_directory_reports_blockers(self):
        self.write_source("go func() {}")
        status, out, err = self.run_checker(self.root)
        self.assertEqual(status, 1)
        self.assertIn("[go_goroutine]", out)
        self.assertEqual(err, "")

    def test_no_files_or_unreadable_file_is_an_error(self):
        status, out, err = self.run_checker(self.root)
        self.assertEqual(status, 2)
        self.assertEqual(out, "")
        self.assertIn("no .blood files", err)

        invalid = self.root / "invalid.blood"
        invalid.write_bytes(b"\xff")
        status, out, err = self.run_checker(self.root)
        self.assertEqual(status, 2)
        self.assertEqual(out, "")
        self.assertIn(str(invalid), err)

    def test_reference_examples_have_no_findings(self):
        references = Path(check_migration.__file__).resolve().parents[1] / "references"
        checked = 0
        for reference in sorted(references.glob("*.md")):
            text = reference.read_text(encoding="utf-8")
            for example in re.findall(r"^[ \t]*```blood\n(.*?)^[ \t]*```", text, re.M | re.S):
                with self.subTest(reference=reference.name, example=checked):
                    self.assertEqual(check_migration.check_file(self.write_source(example)), [])
                checked += 1
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main()
