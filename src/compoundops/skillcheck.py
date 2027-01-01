"""Read-side skill-copy drift detection (spec: 2026-10-15-skill-check-design).

skill-install (cli/main.py do_skill_install) is the write side and drops a
VERSION marker per target; this module only reads. Byte-comparison decides
whether a copy drifted; the marker only decides direction. Lives here, NOT
under compoundops/skill/ — that directory ships as skill data.
"""

from __future__ import annotations

import json
import os
import re
import shlex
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


def read_plugin_version(skill_dir: Path) -> str | None:
    """`version` of the Claude Code plugin that ships this copy: a plugin
    copy sits at <plugin root>/skills/compound-ops with no VERSION marker,
    and the plugin manifest one level up declares the version. None when
    there is no readable manifest or no usable version."""
    return _manifest_version(skill_dir.parent.parent / ".claude-plugin" / "plugin.json")


def _manifest_version(path: Path) -> str | None:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version.strip() or None if isinstance(version, str) else None


def read_bundle_version(skill_dir: Path) -> str | None:
    version = _manifest_version(skill_dir.parent.parent / "package.json")
    # Only release versions may be interpolated into a Git install command.
    if version and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version):
        return version
    return None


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

# A plugin copy is Claude Code's to manage: skill-install would only add a
# duplicate next to it. `update` changes nothing while the version is the
# latest one, so a copy that drifted at its own version needs a reinstall.
# Shell forms on purpose: `plugin update` has no in-session /plugin form.
PLUGIN_REMEDY = "claude plugin update compound-ops@compound-ops"
PLUGIN_REINSTALL = ("claude plugin uninstall compound-ops@compound-ops"
                    " && claude plugin install compound-ops@compound-ops")


def remedy_for(path: Path | str, kind: str, status: str | None = None,
               skill_version: str | None = None) -> str:
    """Install/refresh command for one installed copy (also
    surfaced in --json so agents get the fix, not just humans)."""
    if kind == "plugin":
        return PLUGIN_REINSTALL if status == "modified" else PLUGIN_REMEDY
    if kind == "dsh-bundle":
        # Keep the profile path, even if pnpm symlinks the package elsewhere.
        profile = Path(path).parents[3].name
        tag = skill_version if status == "skill_newer" and skill_version else __version__
        spec = f"github:kufeng76/compound-ops#v{tag}"
        if profile.lower() == "desktop":
            return f"In DeepSeek Harness Desktop, remove compound-ops, then Add plugin: {spec}"
        command = f"dsh plugin --profile {shlex.quote(profile)}"
        add = f"{command} add {spec}"
        if status == "modified":
            return f"{command} remove compound-ops && {add}"
        return add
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


def check_location(path: Path, pkg: dict[str, str] | None = None,
                   version: str | None = None, *, kind: str = "user") -> dict:
    """Spec §4.1 decision table for one installed copy. Every non-match
    verdict carries a `remedy`; a match carries none (null). `version`
    stands in for the VERSION marker of a copy that keeps its version
    elsewhere (read_plugin_version)."""
    # Read the copy before package_files(): a copy that cannot be walked must
    # verdict drift_unknown even when the caller did not pass pkg (the test
    # for this monkeypatches Path.rglob, which package_files() also uses).
    if kind == "dsh-bundle":
        marker = read_bundle_version(path)
    else:
        marker = read_marker(path) or version
        if kind == "plugin" and marker is None:
            marker = read_plugin_version(path)

    def verdict(status: str, diff: dict) -> dict:
        return {"status": status, "skill_version": marker, "diff": diff,
                "remedy": None if status == "match" else remedy_for(path, kind, status, marker)}

    installed = _installed_files(path)
    if installed is None:
        return verdict("drift_unknown", {"reason": "directory unreadable"})
    pkg = pkg if pkg is not None else package_files()
    missing = [k for k in pkg if k not in installed]
    differing = [k for k in pkg if k in installed and installed[k] != pkg[k]]
    extra = [k for k in installed if k not in pkg]
    diff = {"missing": len(missing), "differing": len(differing),
            "extra": len(extra)}
    if not (missing or differing or extra):
        return verdict("match", diff)
    order = compare_versions(__version__, marker) if marker else None
    if order is None:
        return verdict("drift_unknown", diff)
    if order > 0:
        return verdict("cli_newer", diff)
    if order < 0:
        return verdict("skill_newer", diff)
    return verdict("modified", diff)


def claude_config_dir() -> Path:
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(config) if config else Path.home() / ".claude"


def user_skills_dir(host: str) -> Path:
    if host == "claude":
        return claude_config_dir() / "skills"
    return Path.home().joinpath(*SKILL_HOST_DIRS[host])


def claude_plugins_dir() -> Path:
    """Claude Code's plugins root: $CLAUDE_CODE_PLUGIN_CACHE_DIR when set,
    else `plugins/` under its config dir ($CLAUDE_CONFIG_DIR, else ~/.claude)."""
    override = os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR")
    if override:
        return Path(override)
    return claude_config_dir() / "plugins"


def _registry_installs(registry: object) -> list[dict]:
    """Install records that belong to a plugin named like the skill, in
    either shape Claude Code has written them: a list since it can record
    one plugin at several scopes, a single object before that."""
    if not isinstance(registry, dict) or not isinstance(registry.get("plugins"), dict):
        return []
    found: list[dict] = []
    for plugin_id, installs in registry["plugins"].items():   # "<plugin>@<marketplace>"
        if not isinstance(plugin_id, str) or plugin_id.partition("@")[0] != "compound-ops":
            continue
        for install in (installs if isinstance(installs, list) else [installs]):
            if isinstance(install, dict):
                found.append(install)
    return found


def plugin_skill_dirs() -> list[Path]:
    """Skill dirs of the compound-ops plugin as Claude Code installed it.
    `/plugin install` records the install in installed_plugins.json — the
    file Claude Code loads from — and the copy sits at
    `<installPath>/skills/compound-ops`. Neither the marketplace checkout
    nor the older version directories an update leaves under cache/ are in
    that record, so they are not copies. A missing or unusable record file
    means there is no plugin copy."""
    try:
        registry = json.loads(
            (claude_plugins_dir() / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    dirs: list[Path] = []
    for install in _registry_installs(registry):
        root = install.get("installPath")
        if isinstance(root, str) and root:
            dirs.append(Path(root) / "skills" / "compound-ops")
    return dirs


def dsh_skill_dirs() -> list[Path]:
    """Read installed dependencies only. A link: spec points to a developer checkout."""
    home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh")
    try:
        profiles = sorted((home / "profiles").iterdir())
    except OSError:
        return []
    dirs = []
    for profile in profiles:
        try:
            manifest = json.loads((profile / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        deps = manifest.get("dependencies") if isinstance(manifest, dict) else None
        spec = deps.get("compound-ops") if isinstance(deps, dict) else None
        if isinstance(spec, str) and spec and not spec.startswith("link:"):
            dirs.append(profile / "node_modules/compound-ops/skills/compound-ops")
    return dirs


def discover_locations(project_dir: Path) -> list[tuple[str, Path]]:
    """(kind, path) for every existing installed copy — user-level hosts,
    the project's .claude/.agents skill dirs, Claude Code plugins and
    DeepSeek Harness bundles. A copy reachable both ways
    (project dir == HOME) is listed once."""
    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def _add(kind: str, p: Path) -> None:
        resolved = p.resolve()
        if p.is_dir() and resolved not in seen:
            seen.add(resolved)
            found.append((kind, p))

    for host in SKILL_HOST_DIRS:
        _add("user", user_skills_dir(host) / "compound-ops")
    proj = Path(project_dir)
    for a, b in ((".claude", "skills"), (".agents", "skills")):
        _add("project", proj / a / b / "compound-ops")
    for skill_dir in plugin_skill_dirs():
        _add("plugin", skill_dir)
    for skill_dir in dsh_skill_dirs():
        _add("dsh-bundle", skill_dir)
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
        remedy = (loc.get("remedy")
                  or remedy_for(loc["path"], loc["kind"], loc["status"], loc["skill_version"]))
        ver = f" (v{loc['skill_version']})" if loc["skill_version"] else ""
        head = f"  {loc['path']}"
        if loc["kind"] == "plugin":
            head += "   [claude code plugin]"
        elif loc["kind"] == "dsh-bundle":
            head += "   [deepseek harness bundle]"
        if loc["status"] == "match":
            lines.append(f"{head}   match{ver}")
        elif loc["status"] == "cli_newer":
            lines.append(
                f"{head}   cli newer (v{data['cli_version']} > "
                f"v{loc['skill_version']}, {_diff_summary(loc)}) — "
                f"remedy: {remedy}")
        elif loc["status"] == "skill_newer":
            lines.append(
                f"{head}   skill newer (v{loc['skill_version']} > "
                f"v{data['cli_version']}, {_diff_summary(loc)}) — "
                f"upgrade CLI first, then: {remedy}")
        elif loc["status"] == "modified":
            lines.append(
                f"{head}   modified locally (same version, "
                f"{_diff_summary(loc)}) — remedy: {remedy}")
        else:
            lines.append(
                f"{head}   differs, direction unknown "
                f"({loc['skill_version'] or 'no version marker'}, "
                f"{_diff_summary(loc)}) — upgrade CLI to the matching tag, "
                f"then: {remedy}")
    if data["overall"] == "not_installed":
        lines.append("no installed skill copies found — remedy: "
                     "compoundops skill-install --host all")
    lines.append(f"overall: {data['overall'].replace('_', ' ')}")
    return "\n".join(lines)
