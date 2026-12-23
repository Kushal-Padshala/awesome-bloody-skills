import re
import sys
from pathlib import Path

BLOCKER_RULES = [
    (
        "wasip1_target",
        re.compile(r"\bwasm32-wasip1\b"),
        "Use `wasm32-unknown-unknown`: `wasm32-wasip1` links only zero-syscall code so even printing fails.",
    ),
    (
        "export_fails_clause",
        re.compile(r"@export\([^)]*\)\s*(?:pub\s+)?fn\s+[^\n{]*\bfails\s*\{"),
        "`@export` functions cannot declare `fails`.",
    ),
    (
        "export_slice_return",
        re.compile(r"@export\([^)]*\)\s*(?:pub\s+)?fn\s+[^\n{]*->\s*(?:mut\s+)?\[[^\]]+\]"),
        "`@export` cannot return slices; return `std.ffi.Ptr<u8>` + `mut u32` or pack `u64`.",
    ),
    (
        "signal_safe_forbidden",
        re.compile(r"signal_safe\s*:\s*true[^\n]*(?:provide\s*\{|@budget|\b(?:scope|fork|all|race)\s*\{)"),
        "`signal_safe: true` forbids `provide`, `scope`/`fork`/`all`/`race`, and `@budget` (`extern_signature`).",
    ),
]

ADVISORY_RULES = [
    (
        "wildcard_only_ffi_symbols",
        re.compile(r'symbols\s*:\s*\[\s*"\*"\s*\]'),
        "`\"*\"` does not cover `\"@indirect\"`; list `\"@indirect\"` and `\"_Block_copy\"` explicitly if used.",
    ),
    (
        "export_generic_fn",
        re.compile(r"@export\([^)]*\)\s*(?:pub\s+)?fn\s+[A-Za-z_][A-Za-z0-9_]*\s*<"),
        "`@export` functions cannot be generic.",
    ),
    (
        "cstr_from_str",
        re.compile(r"\bCStr\.from_(?:str|bytes)\s*\("),
        "`CStr.from_str`/`from_bytes` need `std.mem.Arena` and fail `std.Malformed` on embedded NUL.",
    ),
]


def mask_non_code(source: str, preserve_strings: bool = False) -> str:
    out = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        if source[i : i + 2] == "//":
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if preserve_strings:
            out.append(ch)
            i += 1
            continue
        if source.startswith('"""', i):
            out.append("   ")
            i += 3
            while i < n and not source.startswith('"""', i):
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("   ")
                i += 3
            continue
        if source.startswith("@export(", i) or source.startswith("@c_fn(", i):
            start = i
            depth = 0
            while i < n:
                if source[i] == "(":
                    depth += 1
                elif source[i] == ")":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            out.append(source[start:i])
            continue
        if ch == '"':
            out.append(" ")
            i += 1
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    out.append("\n" if source[i + 1] == "\n" else "  ")
                    i += 2
                    continue
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def check_text(source: str, is_manifest: bool = False) -> list[tuple[int, str, str, str]]:
    masked = mask_non_code(source, preserve_strings=is_manifest)
    findings = []
    lines = masked.splitlines()
    for line_no, line in enumerate(lines, 1):
        window = line if line_no == len(lines) else line
        for rule_id, pattern, message in BLOCKER_RULES:
            if pattern.search(window):
                findings.append((line_no, "error", rule_id, message))
        for rule_id, pattern, message in ADVISORY_RULES:
            if pattern.search(window):
                findings.append((line_no, "warn", rule_id, message))
    in_signal_safe = False
    brace_depth = 0
    for line_no, line in enumerate(lines, 1):
        if "signal_safe" in line and "true" in line:
            in_signal_safe = True
            brace_depth = 0
        if in_signal_safe:
            if re.search(r"@budget|\bprovide\s*\{|\b(?:scope|fork|all|race)\s*\{", line):
                entry = (line_no, "error", "signal_safe_forbidden", "`signal_safe: true` forbids `provide`, `scope`/`fork`/`all`/`race`, and `@budget` (`extern_signature`).")
                if entry not in findings:
                    findings.append(entry)
            brace_depth += line.count("{") - line.count("}")
            if "}" in line and brace_depth <= 0:
                in_signal_safe = False
    return findings


def check_file(path: Path) -> list[tuple[int, str, str, str]]:
    is_manifest = path.name in ("package.blood", "workspace.blood")
    return check_text(path.read_text(encoding="utf-8"), is_manifest=is_manifest)


def collect_files(targets: list[str]) -> list[Path]:
    files = []
    for raw in targets:
        p = Path(raw)
        if not p.exists():
            raise FileNotFoundError(f"path not found: {raw}")
        if p.is_dir():
            found = sorted(p.rglob("*.blood"))
            if not found:
                raise FileNotFoundError(f"no .blood files found under: {raw}")
            files.extend(found)
        else:
            files.append(p)
    if not files:
        raise FileNotFoundError("no input files provided")
    return files


def main(argv: list[str]) -> int:
    strict = False
    targets = []
    for arg in argv:
        if arg == "--strict":
            strict = True
        else:
            targets.append(arg)
    if not targets:
        print("usage: python3 audit_ffi.py [--strict] <file-or-dir>...", file=sys.stderr)
        return 2
    try:
        files = collect_files(targets)
    except (FileNotFoundError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    blockers = 0
    advisories = 0
    for f in files:
        try:
            findings = check_file(f)
        except OSError as exc:
            print(f"error: cannot read {f}: {exc}", file=sys.stderr)
            return 2
        for line_no, level, rule_id, message in findings:
            print(f"{f}:{line_no}: [{level}] {rule_id}: {message}")
            if level == "error":
                blockers += 1
            else:
                advisories += 1
    if blockers > 0 or (strict and advisories > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
