"""Read-side skill-copy drift detection (spec: 2026-10-15-skill-check-design).

skill-install (cli/main.py do_skill_install) is the write side and drops a
VERSION marker per target; this module only reads. Byte-comparison decides
whether a copy drifted; the marker only decides direction. Lives here, NOT
under compoundops/skill/ — that directory ships as skill data.
"""

from __future__ import annotations

from contextlib import ExitStack
from importlib.resources import as_file, files
from pathlib import Path

from compoundops import __version__

SKILL_HOST_DIRS = {
    "claude": (".claude", "skills"),
    "codex": (".agents", "skills"),   # open Agent Skills dir, read natively by Codex
    "cursor": (".cursor", "skills"),
}


def package_files() -> dict[str, str]:
    """Packaged skill files (rel path -> content), same ignore rules as
    install (install also drops VERSION post-copy; check ignores it)."""
    with ExitStack() as stack:
        src = stack.enter_context(as_file(files("compoundops.skill")))
        return {
            str(p.relative_to(src)): p.read_text(encoding="utf-8")
            for p in sorted(src.rglob("*"))
            if p.is_file() and p.name != "__init__.py"
            and "__pycache__" not in p.parts
        }


def read_marker(path: Path) -> str | None:
    """First line of a copy's VERSION marker, stripped; None when absent,
    unreadable or empty."""
    try:
        first = (path / "VERSION").read_text(encoding="utf-8").splitlines()[0]
    except (OSError, UnicodeDecodeError, IndexError):
        return None
    return first.strip() or None


def compare_versions(a: str, b: str) -> int | None:
    """Dot-separated integer compare; -1/0/1; None if either unparseable.
    Missing segments count as 0 ("0.6" == "0.6.0")."""
    def parse(v: str) -> tuple[int, ...] | None:
        try:
            return tuple(int(p) for p in v.strip().split("."))
        except ValueError:
            return None
    pa, pb = parse(a), parse(b)
    if pa is None or pb is None:
        return None
    width = max(len(pa), len(pb))
    pa += (0,) * (width - len(pa))
    pb += (0,) * (width - len(pb))
    return (pa > pb) - (pa < pb)


IGNORE_AT_CHECK = {"__init__.py", "__pycache__", "VERSION"}


def remedy_for(path: Path | str, kind: str) -> str:
    """Install/refresh command for one installed copy (also
    surfaced in --json so agents get the fix, not just humans)."""
    parts = Path(path).parts
    if kind == "project":
        return "compoundops skill-install --project"
    if ".cursor" in parts:
        return "compoundops skill-install --host cursor"
    return "compoundops skill-install --host all"


def overall_remedy(overall: str) -> str | None:
    if overall == "not_installed":
        return "compoundops skill-install --host all"
    return None


def _installed_files(path: Path) -> dict[str, str] | None:
    """Rel path -> content of an installed copy (ignore rules mirror install,
    plus VERSION); None when the directory cannot be walked/read."""
    out: dict[str, str] = {}
    try:
        for p in sorted(path.rglob("*")):
            if not p.is_file() or p.name in IGNORE_AT_CHECK \
                    or "__pycache__" in p.parts:
                continue
            out[str(p.relative_to(path))] = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return out


def check_location(path: Path, pkg: dict[str, str] | None = None) -> dict:
    """Spec §4.1 decision table for one installed copy. Every non-match
    verdict carries a `remedy`; a match carries none (null)."""
    # Read the copy before package_files(): a copy that cannot be walked must
    # verdict drift_unknown even when the caller did not pass pkg (the test
    # for this monkeypatches Path.rglob, which package_files() also uses).
    marker = read_marker(path)
    installed = _installed_files(path)
    if installed is None:
        return {"status": "drift_unknown", "skill_version": marker,
                "diff": {"reason": "directory unreadable"},
                "remedy": remedy_for(path, "user")}
    pkg = pkg if pkg is not None else package_files()
    missing = [k for k in pkg if k not in installed]
    differing = [k for k in pkg if k in installed and installed[k] != pkg[k]]
    extra = [k for k in installed if k not in pkg]
    diff = {"missing": len(missing), "differing": len(differing),
            "extra": len(extra)}
    if not (missing or differing or extra):
        return {"status": "match", "skill_version": marker, "diff": diff,
                "remedy": None}
    base = {"skill_version": marker, "diff": diff}
    if marker is None:
        return {"status": "drift_unknown", **base, "remedy": None}
    order = compare_versions(__version__, marker)
    if order is None:
        return {"status": "drift_unknown", **base, "remedy": None}
    if order > 0:
        return {"status": "cli_newer", **base,
                "remedy": remedy_for(path, "user")}
    if order < 0:
        return {"status": "skill_newer", **base,
                "remedy": remedy_for(path, "user")}
    return {"status": "modified", **base, "remedy": remedy_for(path, "user")}


def discover_locations(project_dir: Path) -> list[tuple[str, Path]]:
    """(kind, path) for every existing installed copy — user-level hosts plus
    the project's .claude/.agents skill dirs. A copy reachable both ways
    (project dir == HOME) is listed once."""
    home = Path.home()
    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def _add(kind: str, p: Path) -> None:
        resolved = p.resolve()
        if p.is_dir() and resolved not in seen:
            seen.add(resolved)
            found.append((kind, p))

    for a, b in SKILL_HOST_DIRS.values():
        _add("user", home / a / b / "compound-ops")
    proj = Path(project_dir)
    for a, b in ((".claude", "skills"), (".agents", "skills")):
        _add("project", proj / a / b / "compound-ops")
    return found


def _diff_summary(loc: dict) -> str:
    d = loc["diff"]
    if "reason" in d:
        return d["reason"]
    bits = [f"{d[k]} {k}" for k in ("missing", "differing", "extra") if d.get(k)]
    return ", ".join(bits) or "no file diff"


def render_report(data: dict) -> str:
    lines = [f"skill check (cli v{data['cli_version']}):"]
    for loc in data["locations"]:
        remedy = loc.get("remedy") or remedy_for(loc["path"], loc["kind"])
        ver = f" (v{loc['skill_version']})" if loc["skill_version"] else ""
        if loc["status"] == "match":
            lines.append(f"  {loc['path']}   match{ver}")
        elif loc["status"] == "cli_newer":
            lines.append(
                f"  {loc['path']}   cli newer (v{data['cli_version']} > "
                f"v{loc['skill_version']}, {_diff_summary(loc)}) — "
                f"remedy: {remedy}")
        elif loc["status"] == "skill_newer":
            lines.append(
                f"  {loc['path']}   skill newer (v{loc['skill_version']} > "
                f"v{data['cli_version']}, {_diff_summary(loc)}) — "
                f"upgrade CLI first, then: {remedy}")
        elif loc["status"] == "modified":
            lines.append(
                f"  {loc['path']}   modified locally (same version, "
                f"{_diff_summary(loc)}) — remedy: {remedy}")
        else:
            lines.append(
                f"  {loc['path']}   differs, direction unknown "
                f"({loc['skill_version'] or 'no version marker'}, "
                f"{_diff_summary(loc)}) — upgrade CLI to the matching tag, "
                f"then: {remedy}")
    if data["overall"] == "not_installed":
        lines.append("no installed skill copies found — remedy: "
                     "compoundops skill-install --host all")
    lines.append(f"overall: {data['overall'].replace('_', ' ')}")
    return "\n".join(lines)
