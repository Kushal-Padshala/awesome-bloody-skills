import re
import sys
from pathlib import Path

SIMHOST_STORES = ("SimTapeStore", "SimClockStore", "SimNetStore", "SimDisk", "SimEnvStore")
NETENV_STORES = ("SimTapeStore", "SimClockStore", "SimNetStore")

PROVIDE_RE = re.compile(r"\bprovide\s*\{([^{}]*)\}\s*\{", re.DOTALL)
SEED_WHILE_GEN_RE = re.compile(r"\b(?:Env\.seed|TapeCtrl\.(?:seed|load|load_strict|load_tape))\s*\(")
CLOSE_GEN_RE = re.compile(r"\bEnv\.close_gen\s*\(")
OPEN_GEN_RE = re.compile(r"\bEnv\.open_gen\s*\(")
TAKE_TAPE_RE = re.compile(r"\bTapeCtrl\.take_tape\s*\(")
PUT_TAPE_DEFER_RE = re.compile(r"\bdefer\s*(?:\{[^{}]*|\s*)put_tape\s*\(", re.DOTALL)
DEFER_RE = re.compile(r"\bdefer\s*(?:\{|[A-Za-z_][\w.]*\s*\()")
NET_ONE_IN_ONE_RE = re.compile(
    r"\b(?:eagain_one_in|reset_one_in|drop_one_in|connect_timeout_one_in)\s*:\s*1(?:u64)?\b"
)
FN_START_RE = re.compile(r"\bfn\s+[A-Za-z_]\w*[^{]*\{")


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


def find_matching_delim(text: str, open_pos: int) -> int:
    opening = text[open_pos]
    closing = {"{": "}", "(": ")"}[opening]
    depth = 0
    for i in range(open_pos, len(text)):
        if text[i] == opening:
            depth += 1
        elif text[i] == closing:
            depth -= 1
            if depth == 0:
                return i
    return len(text)


def enclosing_brace(text: str, pos: int) -> int:
    depth = 0
    for i in range(pos - 1, -1, -1):
        if text[i] == "}":
            depth += 1
        elif text[i] == "{":
            if depth == 0:
                return i
            depth -= 1
    return -1


def check_text(source: str) -> list[tuple[int, str, str, str]]:
    findings: list[tuple[int, str, str, str]] = []
    masked = mask_non_code(source)

    for m in PROVIDE_RE.finditer(masked):
        layers = m.group(1)
        body_open = m.end() - 1
        body_close = find_matching_delim(masked, body_open)
        body = masked[body_open + 1 : body_close]

        if re.search(r"\bSimHost\b", layers):
            missing = [s for s in SIMHOST_STORES if not re.search(rf"\b{s}\b", layers)]
            if missing:
                findings.append(
                    (
                        line_at(masked, m.start()),
                        "error",
                        "sim_host_missing_store",
                        f"`SimHost` requires store layers: {', '.join(missing)}.",
                    )
                )
        elif re.search(r"\bNetEnv\b", layers):
            missing = [s for s in NETENV_STORES if not re.search(rf"\b{s}\b", layers)]
            if missing:
                findings.append(
                    (
                        line_at(masked, m.start()),
                        "error",
                        "sim_netenv_missing_store",
                        f"`NetEnv` requires store layers: {', '.join(missing)}.",
                    )
                )

        if re.search(r"\bFromTape\b", layers):
            for cm in CLOSE_GEN_RE.finditer(body):
                findings.append(
                    (
                        line_at(masked, body_open + 1 + cm.start()),
                        "error",
                        "sim_close_gen_inside_from_tape",
                        "Never call `Env.close_gen` inside `provide { std.Gen.FromTape }`; it traps in `TapeCtrl.put_tape`.",
                    )
                )

    deferred = [(m.start(), find_matching_delim(masked, m.end() - 1)) for m in DEFER_RE.finditer(masked)]

    def defer_at(pos: int) -> int:
        return next((start for start, end in deferred if start < pos < end), -1)

    for m in OPEN_GEN_RE.finditer(masked):
        scope_open = enclosing_brace(masked, m.start())
        scope_end = find_matching_delim(masked, scope_open) if scope_open >= 0 else len(masked)
        lease_end = scope_end
        has_deferred_close = False
        for close in CLOSE_GEN_RE.finditer(masked, m.end(), scope_end):
            defer_start = defer_at(close.start())
            if defer_start < 0:
                lease_end = close.start()
                break
            if enclosing_brace(masked, defer_start) == scope_open:
                has_deferred_close = True

        for seed in SEED_WHILE_GEN_RE.finditer(masked, m.end(), lease_end):
            if defer_at(seed.start()) < 0:
                findings.append(
                    (
                        line_at(masked, seed.start()),
                        "error",
                        "sim_seed_inside_open_gen",
                        "`Env.seed` / `TapeCtrl.{seed,load,load_strict,load_tape}` trap while `Env.open_gen()` is active.",
                    )
                )
        if not has_deferred_close:
            findings.append(
                (
                    line_at(masked, m.start()),
                    "warn",
                    "sim_open_gen_no_defer_close",
                    "Pair `Env.open_gen()` with `defer { Env.close_gen(move lease) }` so `fails` exits restore the tape.",
                )
            )

    for m in FN_START_RE.finditer(masked):
        open_idx = m.end() - 1
        close_idx = find_matching_delim(masked, open_idx)
        body = masked[open_idx + 1 : close_idx]
        for tm in TAKE_TAPE_RE.finditer(body):
            if not PUT_TAPE_DEFER_RE.search(body[tm.end() :]):
                findings.append(
                    (
                        line_at(masked, open_idx + 1 + tm.start()),
                        "warn",
                        "sim_take_tape_no_defer_put",
                        "Pair `TapeCtrl.take_tape()` with `defer { TapeCtrl.put_tape(move t, tok) }` so early `?` exits do not leave the tape checked out.",
                    )
                )

    for m in NET_ONE_IN_ONE_RE.finditer(masked):
        findings.append(
            (
                line_at(masked, m.start()),
                "warn",
                "sim_net_faults_one_in_one",
                "`*_one_in: 1` always injects the fault (and still consumes a `TapeCtrl.pick(1)` draw); confirm this is intentional.",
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
        print("usage: python3 audit_sim.py [--strict] <file-or-dir>...", file=sys.stderr)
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
