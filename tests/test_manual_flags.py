"""The zh manual's exit-code table must match the CLI's real contract."""
import re
from pathlib import Path

from compoundops.cli.main import (
    EXIT_BLOCKED,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_OK,
    build_parser,
)

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "manual-zh.md"


def test_exit_code_table_matches_constants():
    text = DOC.read_text(encoding="utf-8")
    m = re.search(r"^### 退出码\s*$(.*?)^## ", text, flags=re.M | re.S)
    assert m, "exit-code section (`### 退出码`) not found in chapter 1"
    codes = set(int(c) for c in re.findall(r"^\| `(\d+)`", m.group(1), flags=re.M))
    assert codes == {EXIT_OK, EXIT_FAILED, EXIT_BLOCKED, EXIT_CONFIG}, (
        f"manual exit-code table {sorted(codes)} != CLI contract "
        f"{sorted({EXIT_OK, EXIT_FAILED, EXIT_BLOCKED, EXIT_CONFIG})}"
    )


def parser_flags() -> dict[str, set[str]]:
    """command path ("runs list") -> set of --flags it accepts (parent flags included)."""
    out: dict[str, set[str]] = {}
    top = build_parser()._subparsers._group_actions[0].choices
    for name, sp in top.items():
        own = {o for a in sp._actions for o in a.option_strings
               if o.startswith("--") and o != "--help"}
        out[name] = own
        try:
            inner = sp._subparsers._group_actions[0].choices
        except (AttributeError, IndexError):
            continue
        for sub, ssp in inner.items():
            out[f"{name} {sub}"] = own | {o for a in ssp._actions for o in a.option_strings
                                          if o.startswith("--") and o != "--help"}
    return out


def manual_sections() -> dict[str, set[str]]:
    """command path -> flags documented in its `### `compoundops ...`` section."""
    text = DOC.read_text(encoding="utf-8")
    out: dict[str, set[str]] = {}
    matches = list(re.finditer(
        r"^### `compoundops ([a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)?)`", text, flags=re.M))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = re.split(r"^#{2,3} ", text[start:end], maxsplit=1)[0]
        flags = set(re.findall(r"^\| `(--[a-z-]+)`", body, flags=re.M))
        if flags:
            out[m.group(1)] = flags
    return out


def test_every_command_has_a_section():
    """Every command path the parser offers has a manual section heading."""
    text = DOC.read_text(encoding="utf-8")
    documented = set(re.findall(
        r"^### `compoundops ([a-z][a-z0-9-]*(?: [a-z][a-z0-9-]*)?)`", text, flags=re.M))
    missing = set(parser_flags()) - documented
    assert not missing, f"commands without a manual section: {sorted(missing)}"


def test_documented_flags_exist():
    real = parser_flags()
    documented = manual_sections()
    assert documented, "no per-command flag tables found — heading convention drifted"
    errors = []
    for path, flags in documented.items():
        assert path in real, f"manual documents unknown command {path!r}"
        phantom = flags - real[path]
        if phantom:
            errors.append(f"{path}: {sorted(phantom)} not offered by the CLI")
    assert not errors, "\n".join(errors)
