"""Preview is metadata-only, including on an already onboarded project."""
import json
from pathlib import Path
import subprocess

import pytest

from compoundops.cli.main import main
from compoundops.manifest.template import TEMPLATE_NAMES, TEMPLATE_WRAPPERS

MANIFEST = ".ops/project-ops.yaml"


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, p.stat().st_mode,
            p.read_bytes() if p.is_file() else None) for p in root.rglob("*")}


def preview(root, capsys, *args):
    before = snapshot(root)
    assert main(["init", "--project-dir", str(root), "--json", "--dry-run", *args]) == 0
    captured = capsys.readouterr()
    assert snapshot(root) == before
    assert "private sentinel" not in captured.out + captured.err
    data = json.loads(captured.out)
    assert data["dry_run"] and data["ok"] and data["command"] == "init"
    assert data["review"] and "validate" in data["next_step"]
    return data


@pytest.mark.parametrize("marker,template", [
    (None, "default"), ("scripts/deploy.sh", "scripts"), ("scripts/test.sh", "scripts"),
    ("compose.yaml", "compose"), ("package.json", "web-service")])
def test_detect_preview_metadata_only(tmp_path, capsys, monkeypatch, marker, template):
    root = tmp_path / "sample project"
    root.mkdir()
    if marker:
        f = root / marker
        f.parent.mkdir(exist_ok=True)
        f.write_text("private sentinel")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("executed a command"))
    data = preview(root, capsys, "--template", "mysql", "--detect")
    assert data["template"] == template
    assert (marker or "no matching") in data["reason"]
    assert data["files"] == {MANIFEST: "create"}


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_preview_matches_actual_init(tmp_path, capsys, name):
    args = ["--template", name]
    data = preview(tmp_path, capsys, *args)
    assert data["template"] == name
    assert set(data["files"].values()) == {"create"}
    assert main(["init", "--project-dir", str(tmp_path), *args]) == 0
    assert set(data["files"]) == {p for p, info in snapshot(tmp_path).items() if info[2] is not None}
    assert main(["validate", "--project-dir", str(tmp_path)]) == 0


@pytest.mark.parametrize("name", TEMPLATE_WRAPPERS)
def test_conflicts_and_force(tmp_path, capsys, name):
    args = ["--template", name]
    wrapper = f"scripts/{TEMPLATE_WRAPPERS[name][0]}.sh"
    for path in (wrapper, MANIFEST):
        f = tmp_path / path
        f.parent.mkdir()
        f.write_text("private sentinel")
    data = preview(tmp_path, capsys, *args)
    assert data["files"][MANIFEST] == "conflict"
    assert "create" not in data["files"].values()
    assert "keep" in data["next_step"].lower()
    forced = preview(tmp_path, capsys, *args, "--force")
    assert forced["files"][MANIFEST] == "replace"
    assert forced["files"][wrapper] == "skip"
    assert main(["init", "--project-dir", str(tmp_path), *args, "--force"]) == 0
    assert (tmp_path / wrapper).read_text() == "private sentinel"
    assert all((tmp_path / p).is_file() for p in forced["files"])


def test_parent_conflict(tmp_path, capsys):
    (tmp_path / "scripts").write_text("private sentinel")
    data = preview(tmp_path, capsys, "--template", "mysql")
    assert "conflict" in data["files"].values() and "create" not in data["files"].values()


def test_preview_does_not_open_existing_files(tmp_path, capsys, monkeypatch):
    (tmp_path / ".ops").mkdir()
    (tmp_path / MANIFEST).write_text("private sentinel")
    old = Path.open

    def guarded(path, *a, **kw):
        assert not path.is_relative_to(tmp_path)
        return old(path, *a, **kw)
    monkeypatch.setattr(Path, "open", guarded)
    assert main(["init", "--project-dir", str(tmp_path), "--dry-run", "--detect"]) == 0
    text = capsys.readouterr().out
    for term in ("default", "conflict", MANIFEST, "project.name", "validate"):
        assert term in text


def test_skill_preview_precedes_scaffolding(tmp_path):
    assert main(["skill-install", "--target", str(tmp_path)]) == 0
    skill = (tmp_path / "compound-ops/SKILL.md").read_text(encoding="utf-8")
    assert skill.index("init --help") < skill.index("init --detect --dry-run --json")
    assert skill.index("preview only") < skill.index("## Setup check")
    assert "never fall back" in skill


def test_preview_reports_only_template_commands(tmp_path, capsys):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/deploy.sh").write_text("private sentinel")
    data = preview(tmp_path, capsys, "--detect")
    assert data["template_commands"] == {
        task: f"./scripts/{task}.sh" for task in ("test", "deploy", "rollback")}
    assert "scripts/deploy.sh" in data["reason"] and "rollback" not in data["reason"]


def test_newly_appeared_file_is_not_overwritten(tmp_path):
    from compoundops.manifest.scaffold import plan_scaffold
    plan = plan_scaffold(tmp_path, "scripts", False, False)
    (tmp_path / ".ops").mkdir()
    (tmp_path / MANIFEST).write_text("keep")
    with pytest.raises(FileExistsError):
        plan.write(tmp_path)
    assert (tmp_path / MANIFEST).read_text() == "keep"


def test_preview_ascii_terminal(tmp_path):
    import sys
    result = subprocess.run(
        [sys.executable, "-X", "utf8=0", "-m", "compoundops", "init", "--detect", "--dry-run"],
        cwd=tmp_path, capture_output=True,
        env={"PYTHONIOENCODING": "ascii", "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert result.returncode == 0, result.stderr
    assert b"Preview only" in result.stdout and not list(tmp_path.iterdir())


def test_preview_rejects_regular_file_as_project(tmp_path):
    project = tmp_path / "file"
    project.write_text("private sentinel")
    for args in (["--dry-run"], []):
        assert main(["init", "--project-dir", str(project), "--detect", *args]) == 3
    assert project.read_text() == "private sentinel"


@pytest.mark.parametrize("link", [".ops", "scripts", MANIFEST])
def test_force_cannot_write_through_links(tmp_path, capsys, link):
    project = tmp_path / "project"
    external = tmp_path / "outside"
    external.mkdir()
    (project / link).parent.mkdir(parents=True)
    (external / "project-ops.yaml").write_text("private sentinel")
    target = external / "project-ops.yaml" if link == MANIFEST else external
    try:
        (project / link).symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("symlink creation unavailable")
    args = ["--template", "mysql", "--force"]
    before = snapshot(tmp_path)
    plan = preview(project, capsys, *args)
    assert "conflict" in plan["files"].values()
    assert main(["init", "--project-dir", str(project), *args]) == 3
    assert snapshot(tmp_path) == before


def test_cli_preview_attempts_no_mutation_even_temporary(tmp_path):
    """A before/after tree alone misses a write followed by deletion."""
    import os
    import sys
    project = tmp_path / "existing"
    (project / ".ops").mkdir(parents=True)
    (project / MANIFEST).write_text("private sentinel")
    (project / "compose.yaml").write_text("private sentinel")
    check = """
import os, sys
from compoundops.cli.main import main
events = []
def audit(event, args):
    if event == "open":
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            events.append(event)
    if event in {"os.mkdir", "os.rmdir", "os.remove", "os.rename", "os.chmod",
                 "os.link", "os.symlink", "os.utime", "os.system", "subprocess.Popen",
                 "socket.connect"}:
        events.append(event)
sys.addaudithook(audit)
code = main(["init", "--detect", "--force", "--dry-run", "--json"])
assert not events, events
sys.exit(code)
"""
    result = subprocess.run([sys.executable, "-B", "-c", check], cwd=project,
                            capture_output=True, text=True, timeout=15,
                            env={**os.environ, "HOME": str(tmp_path), "COMPOUNDOPS_HOME": str(tmp_path),
                                 "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["files"] == {MANIFEST: "replace"}


def test_forced_init_never_truncates_a_shared_inode(tmp_path, capsys):
    project = tmp_path / "project"
    (project / ".ops").mkdir(parents=True)
    outside = tmp_path / "other"
    outside.write_text("private sentinel")
    (project / MANIFEST).hardlink_to(outside)
    plan = preview(project, capsys, "--force")
    assert plan["files"][MANIFEST] == "conflict"
    assert main(["init", "--project-dir", str(project), "--force"]) == 3
    assert outside.read_text() == "private sentinel"


@pytest.mark.parametrize("swap_parent", [True, False])
def test_force_rechecks_links_at_write_time(tmp_path, swap_parent):
    from compoundops.manifest.scaffold import plan_scaffold
    project = tmp_path / "project"
    (project / ".ops").mkdir(parents=True)
    outside = tmp_path / "other"
    outside.mkdir()
    victim = outside / "project-ops.yaml"
    victim.write_text("sentinel")
    target = project / MANIFEST
    target.write_text("original")
    plan = plan_scaffold(project, "default", False, True)
    target.unlink()
    if swap_parent:
        target.parent.rmdir()
        target.parent.symlink_to(outside, target_is_directory=True)
    else:
        target.symlink_to(victim)
    with pytest.raises(OSError):
        plan.write(project)
    assert victim.read_text() == "sentinel"
