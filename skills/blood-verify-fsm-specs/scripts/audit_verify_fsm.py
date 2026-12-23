import re
import sys
from pathlib import Path

BREAKS_NAME_RE = re.compile(r"\bverify\.breaks\s*\(")
ASSERTING_DRIVER_RE = re.compile(
    r"\.\s*(?:explore|liveness|liveness_of|conform|refine|refine_out|linearizable|campaign)\s*\("
)
FOLDED_LIVENESS_RE = re.compile(r"\.fold\s*\(\s*\)\s*\.\s*(?:liveness|liveness_of)\s*\(")
LAW_BIT_FN_RE = re.compile(r"\bfn\s+law_bit\b[^{]*\{")
LAW_BIT_LITERAL = r"(?P<value>[0-9](?:_?[0-9])*)(?:u8)?"
LAW_BIT_DIRECT_RE = re.compile(rf"\s*{LAW_BIT_LITERAL}\s*")
LAW_BIT_MATCH_RE = re.compile(r"\s*match\b[^{}]*\{(?P<arms>[^{}]*)\}\s*")
LAW_BIT_ARM_RE = re.compile(rf"=>\s*{LAW_BIT_LITERAL}\s*(?=,|\Z)")
TEMPORAL_IMPL_RE = re.compile(r"\bimpl\s+(?:verify\.)?Temporal\b")
LAW_FN_RE = re.compile(r"\bfn\s+law\s*\(")
LAW_BIT_DECL_RE = re.compile(r"\bfn\s+law_bit\s*\(")
FAIR_PUSH_RE = re.compile(r"\.\s*push\s*\(\s*(?:(?:verify\.)?Fairness)?\.?(?:Weak|Strong)\b")
EMPTY_ALL_BREAK_RE = re.compile(r"\b(?:verify\.)?all_break\s*\(\s*\[\s*\]\s*\)")
CUSTOM_DOUBLE_PREFIX_RE = re.compile(r"\bFailureKind\.Custom\s*\(\s*\"custom:")
PHASE_ATTR_RE = re.compile(r"@(?:verify\.)?Statechart\s*\([^)]*\bphase\s*:\s*true\b[^)]*\)")
STRUCT_RE = re.compile(r"\bstruct\s+[A-Za-z_]\w*(?:<[^>{}]*>)?\s*\{([^{}]*)\}", re.DOTALL)


def strip_comments(source: str) -> str:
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
            out.append('"""')
            i += 3
            while i < n and not source.startswith('"""', i):
                out.append(source[i])
                i += 1
            if i < n:
                out.append('"""')
                i += 3
            continue
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n and source[i] != '"':
                if source[i] == "\\" and i + 1 < n:
                    out.append(source[i : i + 2])
                    i += 2
                    continue
                out.append(source[i])
                i += 1
            if i < n:
                out.append('"')
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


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
        if (
            ch == "r"
            and i + 1 < n
            and source[i + 1] in ('"', "#")
            and not (i > 0 and (source[i - 1].isalnum() or source[i - 1] == "_"))
        ):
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


def line_at(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def find_matching_delim(text: str, open_pos: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(open_pos, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def check_text(source: str) -> list[tuple[int, str, str, str]]:
    findings: list[tuple[int, str, str, str]] = []
    no_comments = strip_comments(source)
    masked = mask_non_code(source)

    for m in BREAKS_NAME_RE.finditer(masked):
        open_idx = m.end() - 1
        close_idx = find_matching_delim(masked, open_idx, "(", ")")
        args = masked[open_idx + 1 : close_idx]
        if ASSERTING_DRIVER_RE.search(args):
            findings.append(
                (
                    line_at(masked, m.start()),
                    "error",
                    "verify_asserting_in_breaks",
                    "Pass a pure `try_*` verdict into `verify.breaks`, never an asserting driver.",
                )
            )
        if not re.search(r"\b(?:op|kind)\s*:", args):
            findings.append(
                (
                    line_at(masked, m.start()),
                    "warn",
                    "verify_breaks_unpinned",
                    "`verify.breaks` without `op:` or `kind:` allows a mutant to pass by tripping an unrelated bug.",
                )
            )

    for m in FOLDED_LIVENESS_RE.finditer(masked):
        findings.append(
            (
                line_at(masked, m.start()),
                "error",
                "verify_liveness_on_folded",
                "Folded spaces cannot prove liveness; only `try_liveness*` accept folded spaces.",
            )
        )

    for m in LAW_BIT_FN_RE.finditer(masked):
        body_start = m.end()
        body_end = find_matching_delim(masked, body_start - 1, "{", "}")
        if body_end == len(masked):
            continue
        body = masked[body_start:body_end]
        literal = LAW_BIT_DIRECT_RE.fullmatch(body)
        if literal:
            numbers = (literal,)
        else:
            match_expr = LAW_BIT_MATCH_RE.fullmatch(body)
            if not match_expr:
                continue
            body_start += match_expr.start("arms")
            numbers = LAW_BIT_ARM_RE.finditer(match_expr["arms"])

        for num in numbers:
            val = num["value"].replace("_", "").lstrip("0") or "0"
            if len(val) > 2 or int(val) >= 64:
                findings.append(
                    (
                        line_at(masked, body_start + num.start("value")),
                        "error",
                        "verify_law_bit_out_of_range",
                        f"`law_bit` value {val} is out of range (must be in `0..63`; >= 64 returns `Unknown(.InvalidSpec)`).",
                    )
                )

    for m in STRUCT_RE.finditer(masked):
        hits = list(PHASE_ATTR_RE.finditer(m.group(1)))
        if len(hits) > 1:
            findings.append(
                (
                    line_at(masked, m.start(1) + hits[1].start()),
                    "error",
                    "verify_multiple_phase_fields",
                    "At most one struct field may set `@verify.Statechart(phase: true)`.",
                )
            )

    for m in TEMPORAL_IMPL_RE.finditer(masked):
        open_idx = masked.find("{", m.end())
        if open_idx == -1:
            continue
        close_idx = find_matching_delim(masked, open_idx, "{", "}")
        body = masked[open_idx:close_idx]
        if LAW_FN_RE.search(body) and not LAW_BIT_DECL_RE.search(body):
            if len(FAIR_PUSH_RE.findall(body)) >= 2:
                findings.append(
                    (
                        line_at(masked, m.start()),
                        "warn",
                        "verify_duplicate_law_bit_zero",
                        "Multi-law `Temporal` impl omits `fn law_bit`; distinct laws will collide on bit `0` (`DuplicateLawBit`).",
                    )
                )

    for m in EMPTY_ALL_BREAK_RE.finditer(masked):
        findings.append(
            (
                line_at(masked, m.start()),
                "warn",
                "verify_empty_all_break",
                "`verify.all_break([])` always returns `Err(\"no mutants checked...\")`.",
            )
        )

    for m in CUSTOM_DOUBLE_PREFIX_RE.finditer(no_comments):
        if not masked.startswith("FailureKind", m.start()):
            continue
        findings.append(
            (
                line_at(no_comments, m.start()),
                "warn",
                "verify_custom_prefix_collision",
                '`FailureKind.Custom` already adds a `custom:` prefix; omit `"custom:"` in the label.',
            )
        )

    findings.sort(key=lambda item: (item[0], item[2]))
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
        print("usage: python3 audit_verify_fsm.py [--strict] <file-or-dir>...", file=sys.stderr)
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
        except (OSError, UnicodeDecodeError) as exc:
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
