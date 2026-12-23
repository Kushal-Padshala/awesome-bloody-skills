import re
import sys
from pathlib import Path

RULES = [
    ("old_dialect_effect_decl", re.compile(r"^\s*(?:pub\s+|priv\s+)?effect\s+[A-Z]\w*\s*\{"), "Use `service Name { ... }` and `layer Name.Live: Name` instead of `effect`."),
    ("old_dialect_perform", re.compile(r"\bperform\s+[A-Z]\w*\."), "Call service ops directly (`Service.op(...)`) and declare `needs { Service }`."),
    ("old_dialect_effect_row", re.compile(r"\)\s*(?:->\s*[^\n{]+)?\s*/\s*\{"), "Use `needs { ... }` after `-> ReturnType`, not `/ { ... }`."),
    ("old_dialect_region", re.compile(r"\bregion\s*\{"), "Use `provide { std.mem.Arena } { ... }` instead of `region { ... }`."),
    ("old_dialect_recur", re.compile(r"\brecur\s*\("), "Use `continue(...)` in stateful `loop` instead of `recur(...)`."),
    ("rust_let_mut", re.compile(r"\blet\s+mut\b"), "Blood `let` is mutable by default; write `let x = ...` (no `let mut`)."),
    ("rust_path_sep", re.compile(r"(?<![\"'])::(?![\"'])"), "Use dot paths (`.`), never `::`."),
    ("block_comment", re.compile(r"/\*"), "Blood rejects `/* */`; use `//` or `///`."),
    ("rust_usize_isize", re.compile(r"\b(?:usize|isize)\b"), "Blood has no `usize`/`isize`; use `u64`/`i64`."),
    ("rust_ref_param", re.compile(r"\(\s*&(?:mut\s+)?[a-zA-Z_]"), "Blood has no `&`/`&mut`; bare params borrow, `mut x: T` mutates, `move x: T` moves."),
    ("rust_lifetime", re.compile(r"<'[a-z]\w*|&'[a-z]\w*"), "Blood has no lifetime parameters; use `view T` and inferred origins (or `from { ... }`)."),
    ("rust_as_cast", re.compile(r"\bas\s+(?:u8|u16|u32|u64|i8|i16|i32|i64|f32|f64|usize|isize)\b"), "Blood has no `as` cast; use `.to_u64()`, `.to_i64()`, `.to_u8()`, etc."),
    ("rust_string_type", re.compile(r"\bString\b"), "Use `str` (24B owned, <=23B inline SSO) or `view str`, not `String`."),
    ("rust_derive_attr", re.compile(r"#\[derive\("), "Use `@derive(...)`, not `#[derive(...)]`."),
    ("blood_derive_clone", re.compile(r"@derive\([^)]*\b(?:std\.)?Clone\b"), "`.clone()` is built in; remove `Clone` from `@derive(...)`."),
    ("blood_impl_structural", re.compile(r"\bimpl\b[^{]*\b(?:std\.)?(?:Clone|Copy|Discard|Storable|Portable|Shareable)\b"), "Structural traits cannot be manually implemented."),
    ("rust_bare_variant_expr", re.compile(r"(?:^|return|=|\(|,|\{)\s*(?:Some|None|Ok|Err)\b(?!\s*\([^)]*\)\s*=>|\s*=>|\s*\{|\s*\|)"), "Prefix expression variants with `.` (`.Some(x)`, `.None`, `.Ok(x)`, `.Err(e)`) or the enum name."),
    ("rust_old_named_variant", re.compile(r"\b(?:Option\.Some|Result\.Ok|Result\.Err)\s*\{"), "Single-field variants take position 0: write `.Some(x)`, `.Ok(x)`, `.Err(e)`."),
    ("rust_async_await", re.compile(r"\b(?:async\s+fn|async\s*\{|\.await\b|Future<)"), "Use `needs { std.tasks.Tasks }` with `scope`/`fork`/`all`/`race`/`race_ok` instead of `async`/`await`."),
    ("rust_pipe_closure", re.compile(r"(?:\bfilter|\bmap|\bretain|\bsort_by|\bfor_each|\bwith|\bwith_mutex)\s*\(\s*\|\|?[^|]*\|"), "Use canonical brace closures `{ x => ... }` or `retry() { ... }` instead of `|x|`."),
    ("rust_needs_before_ret", re.compile(r"\b(?:needs|fails)\s*\{[^}]*\}\s*->"), "Put `-> ReturnType` before `needs { ... }` and `fails { ... }`."),
    ("rust_copy_struct", re.compile(r"\bcopy\s+(?:struct|enum)\b"), "Use `@derive(Copy)` instead of `copy struct`/`copy enum`."),
    ("go_goroutine", re.compile(r"\bgo\s+func\s*\("), "Use `scope { let t = fork { ... } ... }` instead of `go func()`."),
    ("go_chan_make", re.compile(r"\bmake\s*\(\s*chan\b"), "Use `std.sync.Channel.new<T>(cap)` instead of `make(chan T)`."),
    ("ts_promise", re.compile(r"\b(?:Promise<|Promise\.(?:race|all)\b|AbortController\b|setTimeout\b)"), "Use `std.tasks` (`race`, `race_ok`, `all`, `with_timeout`, `CancelSource`)."),
    ("ts_finally", re.compile(r"\bfinally\s*\{"), "Use `defer` (structured exits) or `errdefer` (failure only) instead of `finally`."),
    ("blood_unsafe", re.compile(r"\bunsafe\s*\{"), "Blood has no `unsafe` blocks; use safe APIs or `extern service` with `ffi` manifest."),
    ("blood_old_slice_len", re.compile(r"\bstd\.os\.print\s*\("), "Use `std.sys.Stdio.write_out(s)?` (in `Host`) instead of `std.os.print`."),
    ("blood_qualified_with_timeout", re.compile(r"\bstd\.tasks\.with_timeout\s*\("), "`with_timeout(d) { ... }` is a keyword, not `std.tasks.with_timeout`."),
]

NON_CODE = re.compile(
    r'(?P<comment>//[^\n]*)'
    r'|\br(?P<hashes>#*)".*?"(?P=hashes)'
    r'|"""\n.*?"""'
    r'|"(?:\\[^\n]|[^"\\\n])*"'
    r"|'(?:\\[^\n]|[^'\\\n])'",
    re.DOTALL,
)
HAND_STAMP = re.compile(r"///?\s*hand:")
NAMESPACE = re.compile(r"^\s*namespace\b")
SLICE_BINDING = re.compile(r"^\s*let\s+[a-zA-Z_]\w*\s*=\s*[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*\[\s*[^\]]*\.\.[^\]]*\]")
SLICE_ADVISORY = "unannotated_slice_view"


def strip_non_code(source: str) -> tuple[str, set[int]]:
    hand_stamps: set[int] = set()
    line, offset = 1, 0

    def mask(match: re.Match[str]) -> str:
        nonlocal line, offset
        line += source.count("\n", offset, match.start())
        offset = match.end()
        comment = match["comment"]
        if comment is not None:
            if HAND_STAMP.match(comment):
                hand_stamps.add(line)
            return ""
        # Preserve line numbers and a literal placeholder at each end.
        newlines = match[0].count("\n")
        line += newlines
        return '""' + ("\n" * newlines + '""' if newlines else "")

    return NON_CODE.sub(mask, source), hand_stamps


def check_file(path: Path) -> list[tuple[int, str, str]]:
    findings: list[tuple[int, str, str]] = []
    code, hand_stamps = strip_non_code(path.read_text(encoding="utf-8"))
    for idx, code_line in enumerate(code.split("\n"), start=1):
        for rule_id, pattern, hint in RULES:
            if pattern.search(code_line):
                findings.append((idx, rule_id, hint))
        if idx in hand_stamps:
            findings.append((idx, "blood_hand_stamp", "Do not emit // hand: comment stamps."))
        if code_line.rstrip().endswith(";") and not NAMESPACE.match(code_line):
            findings.append((idx, "trailing_semicolon", "Omit trailing ; in Blood."))
        if SLICE_BINDING.search(code_line):
            findings.append((idx, SLICE_ADVISORY, "If the slice need not own its data, consider : view str or : [T]."))
    return findings


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: python3 scripts/check_migration.py <file.blood|directory> [...]", file=sys.stderr)
        return 2
    exit_code = 0
    for arg in argv[1:]:
        p = Path(arg)
        try:
            files = sorted(p.rglob("*.blood")) if p.is_dir() else [p]
        except OSError as exc:
            print(f"{p}: {exc}", file=sys.stderr)
            return 2
        if not files:
            print(f"{p}: no .blood files found", file=sys.stderr)
            return 2
        for f in files:
            try:
                findings = check_file(f)
            except (OSError, UnicodeError) as exc:
                print(f"{f}: {exc}", file=sys.stderr)
                return 2
            for line_no, rule_id, hint in findings:
                if rule_id != SLICE_ADVISORY:
                    exit_code = 1
                print(f"{f}:{line_no}: [{rule_id}] {hint}")
    if exit_code == 0:
        print("OK: no blocking migration findings")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
