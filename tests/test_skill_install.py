"""skill-install: the packaged skill + the subcommand that installs it."""
import re
from pathlib import Path

from compoundops.cli.main import main
from compoundops import __version__

REPO = Path(__file__).resolve().parents[1]
SKILL_FILES = ("SKILL.md", "references/safety.md", "references/workflows.md")


def test_skill_package_is_complete():
    from importlib.resources import files
    root = files("compoundops.skill")
    assert root.joinpath("SKILL.md").is_file()
    for ref in ("safety.md", "workflows.md"):
        assert root.joinpath("references", ref).is_file()


def test_skill_install_copies_to_target(tmp_path, capsys):
    target = tmp_path / "skills"
    rc = main(["skill-install", "--target", str(target)])
    out = capsys.readouterr().out
    assert rc == 0
    assert (target / "compound-ops" / "SKILL.md").is_file()
    assert (target / "compound-ops" / "references" / "safety.md").is_file()
    assert "installed compound-ops skill" in out


def test_skill_install_json(tmp_path, capsys):
    import json
    target = tmp_path / "skills"
    assert main(["skill-install", "--target", str(target), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["command"] == "skill-install"
    files = [f for t in payload["targets"] for f in t["files"]]
    assert "SKILL.md" in files
    # packaging plumbing must not leak into the installed skill
    assert not any("__init__" in f or "__pycache__" in f for f in files)


def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def test_default_host_is_claude(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    assert main(["skill-install"]) == 0
    assert (home / ".claude" / "skills" / "compound-ops" / "SKILL.md").is_file()


def test_host_codex_uses_shared_agents_dir(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    assert main(["skill-install", "--host", "codex"]) == 0
    assert (home / ".agents" / "skills" / "compound-ops" / "SKILL.md").is_file()


def test_host_cursor(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    assert main(["skill-install", "--host", "cursor"]) == 0
    assert (home / ".cursor" / "skills" / "compound-ops" / "SKILL.md").is_file()


def test_host_all_covers_claude_and_agents(tmp_path, monkeypatch):
    # ~/.agents/skills is discovered natively by both Codex and Cursor,
    # so `all` = ~/.claude/skills + ~/.agents/skills (three hosts, two copies)
    home = _home(tmp_path, monkeypatch)
    assert main(["skill-install", "--host", "all"]) == 0
    assert (home / ".claude" / "skills" / "compound-ops" / "SKILL.md").is_file()
    assert (home / ".agents" / "skills" / "compound-ops" / "SKILL.md").is_file()
    assert not (home / ".cursor").exists()


def test_project_install_writes_agents_and_claude(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    assert main(["skill-install", "--project", str(proj)]) == 0
    assert (proj / ".agents" / "skills" / "compound-ops" / "SKILL.md").is_file()
    assert (proj / ".claude" / "skills" / "compound-ops" / "references" / "safety.md").is_file()


def test_project_and_target_conflict(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    rc = main(["skill-install", "--project", str(proj), "--target", str(tmp_path / "s")])
    assert rc == 3


def test_skill_install_replaces_existing(tmp_path):
    target = tmp_path / "skills"
    stale = target / "compound-ops" / "stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("old")
    assert main(["skill-install", "--target", str(target)]) == 0
    assert not stale.exists()
    assert (target / "compound-ops" / "SKILL.md").is_file()


def test_skill_md_is_self_contained():
    from importlib.resources import files
    text = files("compoundops.skill").joinpath("SKILL.md").read_text(encoding="utf-8")
    # links must stay inside the skill (no repo-relative docs/ links that
    # break once installed under ~/.claude/skills)
    for link in re.findall(r"\]\(([^)#]+)", text):
        assert not link.startswith("docs/"), f"repo-relative link breaks installed skill: {link}"


def test_repo_skill_dir_mirrors_package():
    from importlib.resources import files
    for rel in SKILL_FILES:
        packaged = files("compoundops.skill").joinpath(rel).read_text(encoding="utf-8")
        disk = (REPO / "skills" / "compound-ops" / rel).read_text(encoding="utf-8")
        assert packaged == disk, f"{rel}: repo skills/ and src/compoundops/skill/ drifted"


def test_install_writes_version_marker(tmp_path):
    target = tmp_path / "skills"
    assert main(["skill-install", "--target", str(target)]) == 0
    assert (target / "compound-ops" / "VERSION").read_text() == __version__ + "\n"


def test_install_output_and_json_carry_version(tmp_path, capsys):
    import json
    target = tmp_path / "skills"
    assert main(["skill-install", "--target", str(target)]) == 0
    assert f"v{__version__}" in capsys.readouterr().out
    assert main(["skill-install", "--target", str(target), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["targets"], "--json targets must not be empty"
    assert all(t["version"] == __version__ for t in payload["targets"])


def test_install_writes_version_marker_all_modes(tmp_path, monkeypatch):
    home = _home(tmp_path, monkeypatch)
    proj = tmp_path / "proj"
    proj.mkdir()
    assert main(["skill-install", "--host", "all"]) == 0
    assert main(["skill-install", "--project", str(proj)]) == 0
    copies = [
        home / ".claude" / "skills" / "compound-ops",
        home / ".agents" / "skills" / "compound-ops",
        proj / ".claude" / "skills" / "compound-ops",
        proj / ".agents" / "skills" / "compound-ops",
    ]
    for d in copies:
        assert (d / "VERSION").read_text() == __version__ + "\n"
