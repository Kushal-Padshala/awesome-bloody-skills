import re
import sys
from pathlib import Path

BENCH_DECLARATION = re.compile(r"\bpub\s+fn\s+bench_[A-Za-z0-9_]*\b\s*")
BENCH_SIGNATURE = re.compile(
    r"\(\s*mut\s+(?:r#)?[A-Za-z_][A-Za-z0-9_]*\s*:\s*std\s*\.\s*perf\s*\.\s*Bencher\s*,?\s*\)"
    r"\s*->\s*u64\b(?!\s*(?:needs|fails|requires)\b)"
)

ADVISORY_RULES = [
    (
        "vec_remove_zero",
        re.compile(r"\.remove\s*\(\s*0(?:u64)?\s*\)"),
        "If this is a `Vec` in a loop, removing its first element shifts the rest. Consider `std.VecDeque.pop_front` or a cursor.",
    ),
    (
        "budget_on_non_test_fn",
        re.compile(r"@budget\s*\([^)]*max_heap_allocs\s*:\s*0"),
        "Place `@budget(max_heap_allocs: 0)` on a private test wrapper, not a hot leaf (cross-unit calls emit TLS deadline frames and block auto-inlining).",
    ),
    (
        "mmap_ro_check",
        re.compile(r"\bmmap_ro_(?:os|fd)\s*\("),
        "`mmap_ro_os`/`mmap_ro_fd` assume immutable files; use `mmap_shm_ro_fd` if another process may modify the mapping.",
    ),
    (
        "simd_u8x64",
        re.compile(r"\bu8x64\b"),
        "On x86-64-v3 prefer two `u8x32` with `boolx32.bitmask()` over `u8x64`.",
    ),
    (
        "pdep_pext",
        re.compile(r"\b(?:pdep|pext)\b"),
        "`pdep`/`pext` are slow on AMD Zen 1 and 2; guard with a CPU check.",
    ),
    (
        "uring_open",
        re.compile(r"\bUring\.open\s*\("),
        "`std.sys.Uring.open` returns `.None` where `io_uring` is blocked; fall back to `std.sys.Poll`.",
    ),
    (
        "sync_ordered_macos",
        re.compile(r"\bSyncMode\.Ordered\b"),
        "On macOS `SyncMode.Ordered` only preserves write order; use `.Stable` for the strongest flush.",
    ),
]


def mask_non_code(source: str) -> str:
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
        if ch == "r" and i + 1 < n and source[i + 1] in ('"', "#"):
            j = i + 1
            hashes = 0
            while j < n and source[j] == "#":
                hashes += 1
                j += 1
            if j < n and source[j] == '"':
                end_tok = '"' + ("#" * hashes)
                out.append(" " * (j - i + 1))
                i = j + 1
                while i < n and not source.startswith(end_tok, i):
                    out.append("\n" if source[i] == "\n" else " ")
                    i += 1
                if i < n:
                    out.append(" " * len(end_tok))
                    i += len(end_tok)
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


def check_text(source: str) -> list[tuple[int, str, str, str]]:
    masked = mask_non_code(source)
    findings = []
    for decl in BENCH_DECLARATION.finditer(masked):
        if not BENCH_SIGNATURE.match(masked, decl.end()):
            line_no = masked.count("\n", 0, decl.start()) + 1
            findings.append((
                line_no,
                "error",
                "bench_bad_signature",
                "`bench_*` must take one `mut b: std.perf.Bencher`, return `u64`, and have no `needs`, `fails`, `requires`, or generics.",
            ))
    for line_no, line in enumerate(masked.splitlines(), 1):
        for rule_id, pattern, message in ADVISORY_RULES:
            if pattern.search(line):
                findings.append((line_no, "warn", rule_id, message))
    return sorted(findings, key=lambda finding: finding[0])


def check_file(path: Path) -> list[tuple[int, str, str, str]]:
    return check_text(path.read_text(encoding="utf-8"))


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
        print("usage: python3 audit_perf_verify.py [--strict] <file-or-dir>...", file=sys.stderr)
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
