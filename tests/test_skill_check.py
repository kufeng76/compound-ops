"""skill-check: drift detection between packaged and installed skill copies."""
import json
import shutil
from pathlib import Path

import pytest

from compoundops import __version__
from compoundops.skillcheck import (
    SKILL_HOST_DIRS, check_location, compare_versions, discover_locations,
    package_files, read_marker, read_plugin_version,
)


@pytest.fixture(autouse=True)
def _no_real_claude_plugin_state(monkeypatch):
    """A developer running the suite from inside Claude Code may carry
    CLAUDE_CONFIG_DIR / CLAUDE_CODE_PLUGIN_CACHE_DIR in the environment:
    the real plugin installs they point at must never leak into a test."""
    for var in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_PLUGIN_CACHE_DIR", "DSH_HOME"):
        monkeypatch.delenv(var, raising=False)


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


def write_registry(plugins: Path, payload) -> None:
    """Write an installed_plugins.json with whatever shape the test needs."""
    plugins.mkdir(parents=True, exist_ok=True)
    (plugins / "installed_plugins.json").write_text(json.dumps(payload), encoding="utf-8")


def install_fake_plugin(plugins: Path, *, version: str,
                        edits: dict[str, str] | None = None,
                        marketplace: str = "compound-ops") -> Path:
    """Handcraft what `/plugin install compound-ops@compound-ops` leaves under
    Claude Code's plugins root (`~/.claude/plugins` by default): the copy
    under cache/<marketplace>/<plugin>/<version>/ and the
    installed_plugins.json record Claude Code loads from. No VERSION marker
    — a plugin copy carries its version in the plugin manifest one level up.
    Returns the plugin root."""
    root = plugins / "cache" / marketplace / "compound-ops" / version
    install_fake(root / "skills", edits=edits)
    (root / ".claude-plugin").mkdir()
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "compound-ops", "version": version}), encoding="utf-8")
    write_registry(plugins, {"version": 2, "plugins": {f"compound-ops@{marketplace}": [{
        "scope": "user", "installPath": str(root), "version": version}]}})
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


class TestSkillCheckPluginInstall:
    """The same skill also ships as a Claude Code plugin, and that install
    never touches the skill-install dirs. skill-check used to report a
    plugin-only machine as `not_installed`, which sent the agent to
    `skill-install --host all` for a duplicate copy."""

    def _check(self, tmp_path, monkeypatch, capsys, config: Path) -> dict:
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
        assert main(["skill-check", "--project-dir", str(tmp_path / "proj"),
                     "--json"]) == 0
        return json.loads(capsys.readouterr().out)["data"]

    def _report(self, tmp_path, monkeypatch, capsys, config: Path) -> str:
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
        assert main(["skill-check", "--project-dir", str(tmp_path / "proj")]) == 0
        return capsys.readouterr().out

    def test_plugin_only_is_installed_and_ok(self, tmp_path, monkeypatch, capsys):
        config = tmp_path / "claude-config"
        root = install_fake_plugin(config / "plugins", version=__version__)
        data = self._check(tmp_path, monkeypatch, capsys, config)
        assert data["overall"] == "ok"
        assert data["remedy"] is None
        [loc] = data["locations"]
        assert loc["kind"] == "plugin"
        assert loc["path"] == str(root / "skills" / "compound-ops")
        assert loc["status"] == "match"

    def test_plugin_and_skill_install_copies_both_reported(self, tmp_path, monkeypatch,
                                                           capsys):
        config = tmp_path / "claude-config"
        root = install_fake_plugin(config / "plugins", version=__version__)
        install_fake(config / "skills", version=__version__)
        data = self._check(tmp_path, monkeypatch, capsys, config)
        assert data["overall"] == "ok"
        assert {(loc["kind"], loc["path"]) for loc in data["locations"]} == {
            ("plugin", str(root / "skills" / "compound-ops")),
            ("user", str(config / "skills" / "compound-ops")),
        }

    def test_neither_installed(self, tmp_path, monkeypatch, capsys):
        # a Claude Code config dir holding some other plugin is not a copy
        config = tmp_path / "claude-config"
        other = config / "plugins" / "cache" / "some-market" / "other-plugin" / "1.0.0"
        install_fake(other / "skills")
        write_registry(config / "plugins", {"version": 2, "plugins": {
            "other-plugin@some-market": [
                {"scope": "user", "installPath": str(other), "version": "1.0.0"}]}})
        data = self._check(tmp_path, monkeypatch, capsys, config)
        assert data["overall"] == "not_installed"
        assert data["locations"] == []
        assert data["remedy"] == "compoundops skill-install --host all"

    # A plugin copy has no VERSION marker: its version is the one in the
    # plugin manifest one level up, and it decides the drift direction.
    # Claude Code manages that copy, so the remedy is a `claude plugin`
    # command — `skill-install` would only add the duplicate this check
    # exists to avoid. `update` is a no-op at the latest version, so
    # same-version drift needs a reinstall.

    @pytest.mark.parametrize("version,status,remedy", [
        ("0.0.1", "cli_newer", "claude plugin update compound-ops@compound-ops"),
        (__version__, "modified",
         "claude plugin uninstall compound-ops@compound-ops"
         " && claude plugin install compound-ops@compound-ops"),
        ("999.0.0", "skill_newer", "claude plugin update compound-ops@compound-ops"),
    ])
    def test_drifted_plugin_gets_a_plugin_command_never_skill_install(
            self, tmp_path, monkeypatch, capsys, version, status, remedy):
        config = tmp_path / "claude-config"
        install_fake_plugin(config / "plugins", version=version, edits={"SKILL.md": "edited"})
        data = self._check(tmp_path, monkeypatch, capsys, config)
        [loc] = data["locations"]
        assert loc["status"] == status
        assert loc["skill_version"] == version
        assert loc["diff"] == {"missing": 0, "differing": 1, "extra": 0}
        assert loc["remedy"] == remedy
        assert data["overall"] == "needs_attention"
        report = self._report(tmp_path, monkeypatch, capsys, config)
        assert remedy in report
        assert "skill-install" not in report

    def test_plugin_without_readable_version_is_drift_unknown(self, tmp_path, monkeypatch,
                                                              capsys):
        config = tmp_path / "claude-config"
        root = install_fake_plugin(config / "plugins", version="0.0.1",
                                   edits={"SKILL.md": "edited"})
        (root / ".claude-plugin" / "plugin.json").unlink()
        data = self._check(tmp_path, monkeypatch, capsys, config)
        [loc] = data["locations"]
        assert loc["status"] == "drift_unknown"
        assert loc["skill_version"] is None
        assert loc["remedy"] == "claude plugin update compound-ops@compound-ops"

    def test_report_names_the_plugin_copy(self, tmp_path, monkeypatch, capsys):
        # the cache path is long and cryptic: say which line is the plugin
        config = tmp_path / "claude-config"
        root = install_fake_plugin(config / "plugins", version=__version__)
        install_fake(config / "skills", version=__version__)
        report = self._report(tmp_path, monkeypatch, capsys, config)
        assert report.splitlines() == [
            f"skill check (cli v{__version__}):",
            f"  {config / 'skills' / 'compound-ops'}   match (v{__version__})",
            f"  {root / 'skills' / 'compound-ops'}   [claude code plugin]   "
            f"match (v{__version__})",
            "overall: ok",
        ]


class TestPluginDiscovery:
    """Which plugin directories count as an installed copy: exactly the
    ones Claude Code recorded in installed_plugins.json, found under its
    plugins root."""

    def _use(self, tmp_path, monkeypatch, plugins: Path) -> Path:
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(plugins.parent))
        return plugins

    def test_only_the_recorded_install_is_a_copy(self, tmp_path, monkeypatch):
        # an update leaves the previous version directory behind for a while
        # and the marketplace checkout tracks the remote: Claude Code loads
        # neither, so neither may turn up as a drifted copy
        plugins = tmp_path / "claude-config" / "plugins"
        self._use(tmp_path, monkeypatch, plugins)
        root = install_fake_plugin(plugins, version=__version__)
        stale = install_fake(root.parents[1] / "0.0.1" / "skills",
                             edits={"SKILL.md": "stale"})
        (stale.parents[1] / ".orphaned_at").write_text("2026-01-01T00:00:00Z",
                                                       encoding="utf-8")
        install_fake(plugins / "marketplaces" / "compound-ops" / "skills",
                     edits={"SKILL.md": "newer on main"})
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]

    def test_default_root_is_dot_claude_plugins_under_home(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        root = install_fake_plugin(tmp_path / "home" / ".claude" / "plugins",
                                   version=__version__)
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]

    def test_plugins_root_override_wins(self, tmp_path, monkeypatch):
        # CLAUDE_CODE_PLUGIN_CACHE_DIR moves the whole plugins root, away
        # from the config dir
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
        root = install_fake_plugin(tmp_path / "claude-config" / "plugins",
                                   version=__version__, edits={"SKILL.md": "stale"})
        monkeypatch.setenv("CLAUDE_CODE_PLUGIN_CACHE_DIR", str(tmp_path / "plugin-root"))
        write_registry(tmp_path / "plugin-root", {"version": 2, "plugins": {
            "compound-ops@compound-ops": [
                {"scope": "user", "installPath": str(root), "version": __version__}]}})
        # same installPath, other root: the override is the record in force
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]
        (tmp_path / "plugin-root" / "installed_plugins.json").unlink()
        assert discover_locations(tmp_path / "proj") == []

    def test_one_copy_recorded_for_two_scopes_is_listed_once(self, tmp_path, monkeypatch):
        plugins = tmp_path / "claude-config" / "plugins"
        self._use(tmp_path, monkeypatch, plugins)
        root = install_fake_plugin(plugins, version=__version__)
        record = {"scope": "user", "installPath": str(root), "version": __version__}
        write_registry(plugins, {"version": 2, "plugins": {"compound-ops@compound-ops": [
            dict(record, scope="project", projectPath=str(tmp_path / "proj")),
            record]}})
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]

    def test_older_registry_with_one_record_object(self, tmp_path, monkeypatch):
        # before Claude Code kept a list per plugin it wrote a single object
        plugins = tmp_path / "claude-config" / "plugins"
        self._use(tmp_path, monkeypatch, plugins)
        root = install_fake_plugin(plugins, version=__version__)
        write_registry(plugins, {"version": 1, "plugins": {"compound-ops@compound-ops": {
            "scope": "user", "installPath": str(root), "version": __version__}}})
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]

    def test_matched_by_plugin_name_whatever_the_marketplace(self, tmp_path, monkeypatch):
        plugins = tmp_path / "claude-config" / "plugins"
        self._use(tmp_path, monkeypatch, plugins)
        root = install_fake_plugin(plugins, version=__version__, marketplace="team-plugins")
        assert discover_locations(tmp_path / "proj") == [
            ("plugin", root / "skills" / "compound-ops")]

    def test_record_whose_copy_is_gone_is_skipped(self, tmp_path, monkeypatch):
        plugins = tmp_path / "claude-config" / "plugins"
        self._use(tmp_path, monkeypatch, plugins)
        root = install_fake_plugin(plugins, version=__version__)
        shutil.rmtree(root)
        assert discover_locations(tmp_path / "proj") == []

    @pytest.mark.parametrize("raw", [
        "{not json",
        "[]",
        '{"version": 2}',
        '{"plugins": null}',
        '{"plugins": {"compound-ops@compound-ops": [{"installPath": 3}]}}',
        '{"plugins": {"compound-ops@compound-ops": [null]}}',
        '{"plugins": {"compound-ops@compound-ops": {}}}',
    ])
    def test_unusable_registry_means_no_plugin_copy_and_no_crash(
            self, tmp_path, monkeypatch, capsys, raw):
        # a half-written or foreign-shaped record file must not take the
        # command down: the skill-install copies are still reported
        plugins = tmp_path / "claude-config" / "plugins"
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(plugins.parent))
        plugins.mkdir(parents=True)
        (plugins / "installed_plugins.json").write_text(raw, encoding="utf-8")
        install_fake(tmp_path / "home" / ".agents" / "skills", version=__version__)
        assert main(["skill-check", "--project-dir", str(tmp_path), "--json"]) == 0
        data = json.loads(capsys.readouterr().out)["data"]
        assert [loc["kind"] for loc in data["locations"]] == ["user"]
        assert data["overall"] == "ok"


class TestPluginVersion:
    def test_version_decides_direction_when_the_copy_has_no_marker(self, tmp_path):
        root = install_fake(tmp_path, edits={"SKILL.md": "edited"})
        assert check_location(root)["status"] == "drift_unknown"
        out = check_location(root, version="0.0.1")
        assert out["status"] == "cli_newer"
        assert out["skill_version"] == "0.0.1"

    def test_a_version_marker_in_the_copy_still_wins(self, tmp_path):
        root = install_fake(tmp_path, version="999.0.0", edits={"SKILL.md": "edited"})
        assert check_location(root, version="0.0.1")["status"] == "skill_newer"

    def test_read_from_the_plugin_manifest_one_level_up(self, tmp_path):
        root = install_fake_plugin(tmp_path / "plugins", version="1.2.3")
        assert read_plugin_version(root / "skills" / "compound-ops") == "1.2.3"

    @pytest.mark.parametrize("manifest", [
        None,                                     # no manifest at all
        "not json",                               # corrupt
        '{"name": "compound-ops"}',               # no version
        '{"name": "compound-ops", "version": "  "}',
        '{"name": "compound-ops", "version": 3}',
    ])
    def test_unreadable_or_blank_version_is_none(self, tmp_path, manifest):
        root = install_fake_plugin(tmp_path / "plugins", version="1.2.3")
        plugin_json = root / ".claude-plugin" / "plugin.json"
        if manifest is None:
            plugin_json.unlink()
        else:
            plugin_json.write_text(manifest, encoding="utf-8")
        assert read_plugin_version(root / "skills" / "compound-ops") is None

    def test_a_plain_skill_install_copy_has_no_plugin_version(self, tmp_path):
        root = install_fake(tmp_path / "skills", version="0.0.1")
        assert read_plugin_version(root) is None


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

    def test_plugin_remedy_follows_the_drift(self):
        from compoundops.skillcheck import PLUGIN_REINSTALL, PLUGIN_REMEDY, remedy_for
        path = "/home/you/.claude/plugins/cache/compound-ops/compound-ops/1.0.0"
        assert remedy_for(path, "plugin", "cli_newer") == PLUGIN_REMEDY
        assert remedy_for(path, "plugin", "modified") == PLUGIN_REINSTALL
        assert remedy_for(path, "plugin") == PLUGIN_REMEDY   # no status: the update
        # shell forms: `claude plugin update` has no in-session /plugin form
        assert PLUGIN_REMEDY == "claude plugin update compound-ops@compound-ops"
        assert PLUGIN_REINSTALL == ("claude plugin uninstall compound-ops@compound-ops"
                                    " && claude plugin install compound-ops@compound-ops")

    def test_report_falls_back_to_a_status_aware_plugin_remedy(self):
        # an entry built without a remedy (not by the CLI) still prints the
        # right command for its drift
        from compoundops.skillcheck import PLUGIN_REINSTALL, PLUGIN_REMEDY, render_report
        entry = {"path": "/p/skills/compound-ops", "kind": "plugin", "skill_version": "1.0.0",
                 "diff": {"missing": 0, "differing": 1, "extra": 0}}

        def render(status: str) -> str:
            return render_report({"cli_version": "1.0.0", "overall": "needs_attention",
                                  "locations": [dict(entry, status=status)]})

        assert PLUGIN_REINSTALL in render("modified")
        assert PLUGIN_REMEDY in render("cli_newer")


def install_fake_bundle(home, profile="web", version=__version__, spec="github:example/repo#v1"):
    base = home / "profiles" / profile
    root = base / "node_modules/compound-ops"
    skill = install_fake(root / "skills")
    (root / "package.json").write_text(json.dumps({"version": version}))
    (base / "package.json").write_text(json.dumps({"dependencies": {"compound-ops": spec}}))
    return skill


@pytest.mark.parametrize("override", [None, "", "custom home"])
def test_dsh_profile_copies(tmp_path, monkeypatch, capsys, override):
    monkeypatch.setenv("HOME", str(tmp_path))
    home = tmp_path / (override or ".dsh")
    if override is not None:
        monkeypatch.setenv("DSH_HOME", str(home) if override else "")
    desktop = install_fake_bundle(home, "desktop")
    web = install_fake_bundle(home)
    install_fake_bundle(home, "dev", spec="link:../checkout")
    install_fake_bundle(home, "stale")
    (home / "profiles/stale/package.json").write_text('{"dependencies": {}}')
    install_fake_bundle(home, "broken")
    (home / "profiles/broken/package.json").write_text("{")
    install_fake(home / "skills")
    assert main(["skill-check", "--json", "--project-dir", str(tmp_path)]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["overall"] == "ok"
    assert [loc["path"] for loc in data["locations"]] == [str(desktop), str(web)]
    for loc in data["locations"]:
        assert loc["kind"] == "dsh-bundle" and loc["skill_version"] == __version__
        assert loc["remedy"] is None


@pytest.mark.parametrize("version,status", [
    ("0.1.0", "cli_newer"), ("99.0.0", "skill_newer"), (__version__, "modified"),
    (None, "drift_unknown"), ("invalid; echo bad", "drift_unknown"),
])
def test_dsh_drift_remedy(tmp_path, monkeypatch, capsys, version, status):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = install_fake_bundle(tmp_path / ".dsh", "web", version)
    (skill / "SKILL.md").write_text("different")
    args = ["skill-check", "--project-dir", str(tmp_path)]
    assert main([*args, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert data["overall"] == "needs_attention"
    [loc] = data["locations"]
    assert loc["status"] == status
    target = version if status == "skill_newer" else __version__
    prefix = "dsh plugin --profile web"
    expected = f"{prefix} add github:kufeng76/compound-ops#v{target}"
    if status == "modified":
        expected = f"{prefix} remove compound-ops && {expected}"
    assert loc["remedy"] == expected
    assert main(args) == 0
    report = capsys.readouterr().out
    assert "[deepseek harness bundle]" in report and expected in report
    assert "skill-install" not in report


def test_dsh_desktop_reinstall_uses_plugin_page(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = install_fake_bundle(tmp_path / ".dsh", "desktop")
    (skill / "SKILL.md").write_text("different")
    assert main(["skill-check", "--project-dir", str(tmp_path), "--json"]) == 0
    [loc] = json.loads(capsys.readouterr().out)["data"]["locations"]
    assert "Add plugin" in loc["remedy"] and "dsh plugin" not in loc["remedy"]
    assert loc["remedy"].endswith(f"github:kufeng76/compound-ops#v{__version__}")


def test_dsh_quotes_profile_in_remedy(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    skill = install_fake_bundle(tmp_path / ".dsh", "work; echo test", "0.1.0")
    (skill / "SKILL.md").write_text("different")
    assert main(["skill-check", "--project-dir", str(tmp_path), "--json"]) == 0
    [loc] = json.loads(capsys.readouterr().out)["data"]["locations"]
    assert loc["remedy"].startswith("dsh plugin --profile 'work; echo test' add ")
