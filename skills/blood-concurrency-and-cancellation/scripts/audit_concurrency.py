import re
import sys
from pathlib import Path

BLOCKER_RULES = [
    (
        "par_for_chunks_zero",
        re.compile(r"\bpar_for_chunks_mut\s*\([^,\n]+,\s*0(?:u64)?\s*,"),
        "`par_for_chunks_mut` traps when `chunk_len == 0`.",
    ),
    (
        "closure_in_fork",
        re.compile(r"\bfork\s*\{[^\n]*\bShared\.with(?:_mutex)?\s*\([^)]*\)\s*\{"),
        "Inline closure calls inside `fork { ... }` hit `unsupported:closure`; extract a named `fn`.",
    ),
]

ADVISORY_RULES = [
    (
        "non_waking_cancel_wait",
        re.compile(r"\.(?:recv|acquire)\s*\(\s*\)|\b(?:latch|Latch)\w*\.wait\s*\(\s*\)"),
        "Not woken by `CancelToken.cancel()`; use `_timeout` variant or close channel in cancellable scopes.",
    ),
    (
        "blocking_channel_send",
        re.compile(r"\b(?:ch|chan|tx|out)\w*\.send\s*\("),
        "`Channel.send` is not woken by `CancelToken.cancel()`; prefer `try_send` or close channel.",
    ),
    (
        "wait_any_vm_caveat",
        re.compile(r"\bwait_any\s*\("),
        "`CancelToken.cancel()` does not wake `wait_any` on VM fibers (`--engine vm`).",
    ),
    (
        "non_lending_pool_io",
        re.compile(r"\b(?:Bytes\.read_from_fd|std\.os\.[A-Za-z_]+)\s*\("),
        "Does not lend `PoolTasks` worker slot while blocking; avoid starving worker pool.",
    ),
    (
        "net_send_partial_write",
        re.compile(r"\bstd\.sys\.Net\.send\s*\("),
        "`Net.send` can partially write before `WouldBlock` without count; use `send_from`.",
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
    for line_no, line in enumerate(masked.splitlines(), 1):
        for rule_id, pattern, message in BLOCKER_RULES:
            if pattern.search(line):
                findings.append((line_no, "error", rule_id, message))
        for rule_id, pattern, message in ADVISORY_RULES:
            if pattern.search(line):
                findings.append((line_no, "warn", rule_id, message))
    return findings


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
        print("usage: python3 audit_concurrency.py [--strict] <file-or-dir>...", file=sys.stderr)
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
