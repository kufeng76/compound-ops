"""skill-check: drift detection between packaged and installed skill copies."""
from pathlib import Path

import pytest

from compoundops import __version__
from compoundops.skillcheck import (
    SKILL_HOST_DIRS, check_location, compare_versions, discover_locations,
    package_files, read_marker,
)


class TestSKillHostDirs:
    def test_mapping_moved_from_cli(self):
        import compoundops.cli.main as m
        assert m.SKILL_HOST_DIRS is SKILL_HOST_DIRS


class TestPackageFiles:
    def test_lists_skill_files_without_plumbing(self):
        pkg = package_files()
        assert set(pkg) >= {"SKILL.md", "references/safety.md",
                            "references/workflows.md"}
        assert not any("__init__" in k or "__pycache__" in k for k in pkg)
        assert pkg["SKILL.md"].startswith("---")


class TestReadMarker:
    def test_reads_first_line_stripped(self, tmp_path):
        (tmp_path / "VERSION").write_text("0.5.2\n")
        assert read_marker(tmp_path) == "0.5.2"

    def test_missing_returns_none(self, tmp_path):
        assert read_marker(tmp_path) is None

    def test_empty_returns_none(self, tmp_path):
        (tmp_path / "VERSION").write_text("\n")
        assert read_marker(tmp_path) is None

    def test_garbage_binary_returns_none(self, tmp_path):
        (tmp_path / "VERSION").write_bytes(b"\xff\xfe\x00")
        assert read_marker(tmp_path) is None


class TestCompareVersions:
    @pytest.mark.parametrize("a,b,want", [
        ("0.6.0", "0.6.0", 0),
        ("0.6.0", "0.5.2", 1),
        ("0.5.2", "0.6.0", -1),
        ("0.6", "0.6.0", 0),      # missing segments count as 0
        ("1.0.0", "0.9.9", 1),
        ("abc", "0.6.0", None),   # unparseable
        ("0.6.x", "0.6.0", None),
    ])
    def test_pairs(self, a, b, want):
        assert compare_versions(a, b) == want


def install_fake(target: Path, *, version: str | None = None,
                 edits: dict[str, str] | None = None,
                 extra: list[str] | None = None) -> Path:
    """Handcraft an installed copy from the packaged files."""
    pkg = package_files()
    root = target / "compound-ops"
    root.mkdir(parents=True)
    for rel, content in pkg.items():
        if edits and rel in edits:
            content = edits[rel]
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    for name in (extra or []):
        (root / name).write_text("local note\n", encoding="utf-8")
    if version is not None:
        (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    return root


class TestCheckLocation:
    def _edit(self):
        return {"SKILL.md": package_files()["SKILL.md"] + "\nlocal edit\n"}

    def test_match_fresh_install(self, tmp_path):
        root = install_fake(tmp_path, version=__version__)
        out = check_location(root)
        assert out["status"] == "match"
        assert out["skill_version"] == __version__
        assert out["diff"] == {"missing": 0, "differing": 0, "extra": 0}

    def test_match_without_marker(self, tmp_path):
        # files identical, marker absent (legacy install): still a match
        root = install_fake(tmp_path, version=None)
        assert check_location(root)["status"] == "match"

    def test_cli_newer(self, tmp_path):
        root = install_fake(tmp_path, version="0.0.1", edits=self._edit())
        out = check_location(root)
        assert out["status"] == "cli_newer"
        assert out["diff"]["differing"] == 1

    def test_skill_newer(self, tmp_path):
        root = install_fake(tmp_path, version="999.0.0", edits=self._edit())
        out = check_location(root)
        assert out["status"] == "skill_newer"

    def test_modified_same_version_files_differ(self, tmp_path):
        root = install_fake(tmp_path, version=__version__, edits=self._edit())
        out = check_location(root)
        assert out["status"] == "modified"

    def test_drift_unknown_no_marker(self, tmp_path):
        root = install_fake(tmp_path, version=None, edits=self._edit())
        out = check_location(root)
        assert out["status"] == "drift_unknown"
        assert out["skill_version"] is None

    def test_drift_unknown_bad_marker(self, tmp_path):
        root = install_fake(tmp_path, version="not.a.version!!", edits=self._edit())
        out = check_location(root)
        assert out["status"] == "drift_unknown"

    def test_extra_files_count_as_drift(self, tmp_path):
        root = install_fake(tmp_path, version="0.0.1", extra=["NOTES.md"])
        out = check_location(root)
        assert out["status"] == "cli_newer"   # direction still known
        assert out["diff"]["extra"] == 1

    def test_missing_file_counts(self, tmp_path):
        root = install_fake(tmp_path, version="0.0.1")
        (root / "references" / "safety.md").unlink()
        out = check_location(root)
        assert out["diff"]["missing"] == 1

    def test_version_file_itself_ignored(self, tmp_path):
        root = install_fake(tmp_path, version=__version__)
        assert check_location(root)["status"] == "match"  # VERSION not in diff

    def test_unreadable_dir(self, tmp_path, monkeypatch):
        root = install_fake(tmp_path, version="0.5.2")

        def boom(self, *a, **k):
            raise OSError("unreadable")
        monkeypatch.setattr(Path, "rglob", boom)
        out = check_location(root)
        assert out["status"] == "drift_unknown"
        assert "reason" in out["diff"]


class TestDiscoverLocations:
    def test_user_and_project(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        install_fake(tmp_path / ".claude" / "skills")
        proj = tmp_path / "proj"
        install_fake(proj / ".agents" / "skills")
        found = discover_locations(proj)
        kinds = {str(p): k for k, p in found}
        assert kinds[str(tmp_path / ".claude" / "skills" / "compound-ops")] == "user"
        assert kinds[str(proj / ".agents" / "skills" / "compound-ops")] == "project"

    def test_only_existing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
        assert discover_locations(tmp_path) == []

    def test_home_equals_project_no_duplicates(self, tmp_path, monkeypatch):
        # running compoundops with the project dir == HOME must not list the
        # same copy twice (once as user, once as project)
        monkeypatch.setenv("HOME", str(tmp_path))
        install_fake(tmp_path / ".claude" / "skills")
        found = discover_locations(tmp_path)
        paths = [str(p) for _, p in found]
        assert len(paths) == len(set(paths))


from compoundops.cli.main import main


class TestSkillCheckCli:
    # NOTE: --project-dir is always pinned to a scratch dir so a repo-root
    # .claude/skills install on a dev machine can never leak into the tests.

    def test_match_overall_ok(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        install_fake(tmp_path / "home" / ".claude" / "skills",
                     version=__version__)
        assert main(["skill-check", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "match" in out and "overall: ok" in out

    def test_drift_needs_attention_exit_zero(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        install_fake(tmp_path / "home" / ".claude" / "skills", version="0.0.1",
                     edits={"SKILL.md": "old"})
        assert main(["skill-check", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "cli newer" in out and "overall: needs attention" in out
        assert "skill-install --host all" in out

    def test_project_remedy(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
        proj = tmp_path / "proj"
        install_fake(proj / ".claude" / "skills", version="999.0.0",
                     edits={"SKILL.md": "new"})
        assert main(["skill-check", "--project-dir", str(proj)]) == 0
        out = capsys.readouterr().out
        assert "skill newer" in out
        assert "upgrade CLI first, then: compoundops skill-install --project" in out

    def test_cursor_host_remedy(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        install_fake(tmp_path / "home" / ".cursor" / "skills", version="0.0.1",
                     edits={"SKILL.md": "old"})
        assert main(["skill-check", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "cli newer" in out
        assert "compoundops skill-install --host cursor" in out
        assert "--host all" not in out

    def test_not_installed(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
        assert main(["skill-check", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "no installed skill copies found" in out
        assert "overall: not installed" in out

    def test_json_shape(self, tmp_path, monkeypatch, capsys):
        import json
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        install_fake(tmp_path / "home" / ".claude" / "skills", version="0.0.1",
                     edits={"SKILL.md": "old"})
        assert main(["skill-check", "--project-dir", str(tmp_path),
                     "--json"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True and out["command"] == "skill-check"
        data = out["data"]
        assert data["cli_version"] == __version__
        assert data["overall"] == "needs_attention"
        loc = data["locations"][0]
        assert loc["kind"] == "user" and loc["status"] == "cli_newer"
        assert loc["skill_version"] == "0.0.1"
        assert loc["diff"] == {"missing": 0, "differing": 1, "extra": 0}

    def test_works_without_manifest(self, tmp_path, monkeypatch):
        # no .ops/project-ops.yaml at all — dispatch is pre-manifest
        monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
        assert main(["skill-check", "--project-dir", str(tmp_path)]) == 0

    def test_help_exits_zero(self):
        with pytest.raises(SystemExit) as exc:
            main(["skill-check", "--help"])
        assert exc.value.code == 0


class TestRemedyField:
    """--json output must carry the remedy the human report
    prints — SKILL.md sends agents to --json."""

    def test_json_locations_carry_remedy(self):
        from compoundops.skillcheck import check_location, package_files
        import json as _json
        from compoundops.skillcheck import render_report
        pkg = package_files()
        # synthesize a cli_newer location via a stale VERSION marker
        import tempfile, shutil as _sh
        with tempfile.TemporaryDirectory() as td:
            loc_dir = Path(td) / "sk"
            loc_dir.mkdir(parents=True)
            (loc_dir / "VERSION").write_text("0.0.1\n")
            entry = {"path": str(loc_dir), "kind": "user"}
            entry.update(check_location(loc_dir, pkg))
            assert entry["status"] == "cli_newer"
            assert entry.get("remedy") == "compoundops skill-install --host all"

    def test_json_locations_remedy_null_on_match(self):
        from compoundops.skillcheck import check_location, package_files
        pkg = package_files()
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            loc_dir = Path(td) / "sk"
            loc_dir.mkdir(parents=True)
            for rel in pkg:
                dst = loc_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(pkg[rel])
            entry = {"path": str(loc_dir), "kind": "user"}
            entry.update(check_location(loc_dir, pkg))
            assert entry["status"] == "match"
            assert entry.get("remedy") is None

    def test_not_installed_overall_has_install_hint(self):
        from compoundops.skillcheck import overall_remedy
        assert "skill-install --host all" in overall_remedy("not_installed")
        assert overall_remedy("ok") is None
