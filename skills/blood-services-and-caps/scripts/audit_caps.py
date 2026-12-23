import re
import sys
from pathlib import Path

BLOCKER_RULES = [
    (
        "block_comment",
        re.compile(r"/\*"),
        "Blood rejects `/* */`; use `//` or `///`.",
    ),
    (
        "string_grant_via",
        re.compile(r'\bGrant\s*\{[^}\n]*\bvia\s*:\s*"'),
        "`Grant.via` must be an array of path segments (e.g. `[\"http\", \"tls\"]`), not a string.",
    ),
    (
        "empty_catch_swallow",
        re.compile(r"\bcatch\s*\{\s*_\s*=>\s*(?:\(\)|\"\"|\{\s*\})\s*\}"),
        "Do not swallow all failures with `catch { _ => () }`; match error variants explicitly.",
    ),
]

ADVISORY_RULES = [
    (
        "dep_string_source",
        re.compile(r'\bDep\s*\{[^}\n]*\bsource\s*:\s*"'),
        "`Dep.source` uses `.Blood`, `.Path { path: \"...\" }`, or `.Git { ... }`, not a bare string.",
    ),
    (
        "catch_wildcard_arm",
        re.compile(r"\bcatch\s*\{[^}\n]*_\s*=>\s*(?!\?)"),
        "Check `SilentCatch`: prefer explicit error variants or `_ => ?`.",
    ),
    (
        "bare_host_in_test",
        re.compile(r"\bprovide\s*\{\s*std\.sys\.Host\s*\}"),
        "In tests, prefer deterministic layers (`MemFs`, `Clock.Test`, `Env.Test`, `Stdio.Capture`).",
    ),
    (
        "dbg_call",
        re.compile(r"\b(?:std\.)?dbg\s*\("),
        "External packages must use `needs { std.Log }`; `dbg` fails `dbg_in_external`.",
    ),
]


def mask_non_code(source: str, preserve_strings_for_manifest: bool = False) -> str:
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
        if source[i : i + 2] == "/*":
            out.append("/*")
            i += 2
            continue
        if preserve_strings_for_manifest:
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
        if ch in ("c", "b") and i + 1 < n and source[i + 1] == '"':
            out.append("  ")
            i += 2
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
    masked = mask_non_code(source, preserve_strings_for_manifest=is_manifest)
    findings = []
    for line_no, line in enumerate(masked.splitlines(), 1):
        for rule_id, pattern, message in BLOCKER_RULES:
            if pattern.search(line):
                findings.append((line_no, "error", rule_id, message))
        for rule_id, pattern, message in ADVISORY_RULES:
            if pattern.search(line):
                findings.append((line_no, "warn", rule_id, message))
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
        print("usage: python3 audit_caps.py [--strict] <file-or-dir>...", file=sys.stderr)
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
