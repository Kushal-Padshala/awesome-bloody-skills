import re
import sys
from pathlib import Path

UI_DEP_RE = re.compile(r"\bDep\s*\{[^{}]*\bname\s*:\s*\"ui\"[^{}]*\}", re.DOTALL)
ALLOW_FFI_TRUE_RE = re.compile(r"\ballow_ffi\s*:\s*true\b")
LIVE_RELAYOUT_CB_RE = re.compile(r"\"blood_ui_live_relayout_cb\"")

FORBIDDEN_FB_WRITE_RE = re.compile(r"(?:\bcore\.fb|\.\s*a11y_[A-Za-z_]\w*)\s*=(?!=)")
STYLE_ID_FIELD_RE = re.compile(r"^\s*(?:pub\s+|priv\s+)?[A-Za-z_]\w*\s*:\s*(?:ui\.)?StyleId\b")
TRI_SHARP_RE = re.compile(r"\b(?:ui\.engine\.)?TRI_SHARP_(?:AB|BC|CA)\b")
LINT_LAYOUT_FRAME_RE = re.compile(r"\blint_layout_frame\s*\(")
THEME_DIRECT_EQ_RE = re.compile(r"\btheme\s*[!=]=")
ON_INPUT_BORROW_RE = re.compile(r"\.on_input\s*\(\s*\|\s*(?!move\b)[A-Za-z_]\w*")
FROST_STYLE_RE = re.compile(r"\b(?:ui\.)?Style\s*\{[^{}]*\bfrost\s*:[^{}]*\}", re.DOTALL)
OVERLAY_TRUE_RE = re.compile(r"\boverlay\s*:\s*true\b")
SHELL_GLOBAL_RE = re.compile(r"\.\s*(?:on_quit|every|at|fd|frame)\s*\(")
SHELL_WIN_RE = re.compile(r"\.\s*window(?:_with)?\s*\(")
SHELL_ATTACH_RE = re.compile(r"\.\s*(?:on_close|on_change)\s*\(")
STRUCT_START_RE = re.compile(r"\bstruct\s+[A-Za-z_]\w*(?:<[^>{}]*>)?\s*\{")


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


def check_text(source: str, is_manifest: bool = False) -> list[tuple[int, str, str, str]]:
    findings: list[tuple[int, str, str, str]] = []
    no_comments = strip_comments(source)

    if is_manifest:
        for m in UI_DEP_RE.finditer(no_comments):
            block = m.group(0)
            if ALLOW_FFI_TRUE_RE.search(block) and not LIVE_RELAYOUT_CB_RE.search(block):
                findings.append(
                    (
                        line_at(no_comments, m.start()),
                        "error",
                        "ui_missing_live_relayout_cb",
                        '`Dep { name: "ui", allow_ffi: true }` must include `allow_callbacks: ["blood_ui_live_relayout_cb"]`.',
                    )
                )
        return findings

    masked = mask_non_code(source)
    lines = masked.splitlines()
    last_win_cleared = False
    struct_depth = 0
    in_struct = False

    for line_no, line in enumerate(lines, 1):
        if FORBIDDEN_FB_WRITE_RE.search(line):
            findings.append(
                (
                    line_no,
                    "error",
                    "ui_forbidden_fb_write",
                    "Never write `Window.core.fb` or `sh.a11y_*` directly.",
                )
            )
        if LINT_LAYOUT_FRAME_RE.search(line):
            findings.append(
                (
                    line_no,
                    "warn",
                    "ui_lint_layout_frame_no_overflow",
                    "`lint_layout_frame` skips `AuditKind.TextOverflow`; call `ui.audit_frame_panes` with `run_advances`.",
                )
            )
        if TRI_SHARP_RE.search(line):
            findings.append(
                (
                    line_no,
                    "warn",
                    "ui_tri_sharp_linux",
                    "`TRI_SHARP_*` edge flags are ignored on Linux `wgpu`.",
                )
            )
        if THEME_DIRECT_EQ_RE.search(line):
            findings.append(
                (
                    line_no,
                    "warn",
                    "ui_theme_direct_eq",
                    "`ui.tokens.Theme` does not derive `Eq`; use `ui.app.theme_eq(a, b)`.",
                )
            )
        if ON_INPUT_BORROW_RE.search(line):
            findings.append(
                (
                    line_no,
                    "warn",
                    "ui_on_input_borrow_param",
                    "`v.on_input` closure must bind `move e` because `InputEvent` owns `str` payloads.",
                )
            )
        if SHELL_WIN_RE.search(line):
            last_win_cleared = False
        elif SHELL_GLOBAL_RE.search(line):
            last_win_cleared = True
        elif SHELL_ATTACH_RE.search(line) and last_win_cleared:
            findings.append(
                (
                    line_no,
                    "warn",
                    "ui_shell_on_close_after_global",
                    "`on_close`/`on_change` attaches to the window declared immediately above; prior `on_quit`/`every`/`at`/`fd`/`frame` cleared `last_win`.",
                )
            )
        if in_struct:
            if STYLE_ID_FIELD_RE.search(line):
                findings.append(
                    (
                        line_no,
                        "warn",
                        "ui_style_id_in_struct",
                        "`ui.StyleId` is frame-scoped and must not be cached inside a struct across rebuilds.",
                    )
                )
            struct_depth += line.count("{") - line.count("}")
            if struct_depth <= 0:
                in_struct = False
                struct_depth = 0
        elif STRUCT_START_RE.search(line):
            depth = line.count("{") - line.count("}")
            if depth > 0:
                in_struct = True
                struct_depth = depth

    for m in FROST_STYLE_RE.finditer(masked):
        if not OVERLAY_TRUE_RE.search(m.group(0)):
            findings.append(
                (
                    line_at(masked, m.start()),
                    "warn",
                    "ui_frost_without_overlay",
                    "`QUAD_FROST` applies only to `Style.overlay: true` quads on macOS (max 8 per frame).",
                )
            )

    findings.sort(key=lambda item: (item[0], item[2]))
    return findings


def check_file(path: Path) -> list[tuple[int, str, str, str]]:
    return check_text(path.read_text(encoding="utf-8"), is_manifest=(path.name == "package.blood"))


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
        print("usage: python3 audit_ui.py [--strict] <file-or-dir>...", file=sys.stderr)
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
