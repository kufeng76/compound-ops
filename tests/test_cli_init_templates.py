"""init --template: scaffold from the packaged template family."""
import json
import os
import shutil
from importlib.resources import as_file

import pytest

from compoundops.cli.main import main
from compoundops.manifest.loader import load_manifest
from compoundops.manifest.template import (
    TEMPLATE_NAMES, WRAPPER_NAMES, template_path, wrapper_path,
)


def test_template_registry():
    assert TEMPLATE_NAMES == (
        "default", "empty", "compose", "scripts", "web-service", "platform-cli",
        "ibmc", "mysql", "postgres", "ai-service",
    )


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_every_template_passes_validation(name, tmp_path):
    ops = tmp_path / ".ops"
    ops.mkdir()
    with as_file(template_path(name)) as p:
        shutil.copyfile(p, ops / "project-ops.yaml")
    load_manifest(tmp_path)  # raises if the template is invalid


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_init_with_template(name, tmp_path, capsys):
    assert main(["init", "--project-dir", str(tmp_path), "--template", name, "--json"]) == 0
    payload = __import__("json").loads(capsys.readouterr().out)
    assert payload["template"] == name
    assert (tmp_path / ".ops" / "project-ops.yaml").is_file()


def test_init_default_is_generic(tmp_path):
    main(["init", "--project-dir", str(tmp_path)])
    text = (tmp_path / ".ops" / "project-ops.yaml").read_text()
    assert "test-host" in text  # the generic template is unchanged


def test_init_unknown_template_rejected(tmp_path):
    with pytest.raises(SystemExit):
        main(["init", "--project-dir", str(tmp_path), "--template", "nope"])


def test_repo_templates_mirror_default():
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    with as_file(template_path("default")) as p:
        packaged = Path(p).read_text(encoding="utf-8")
    assert (repo / "templates" / "project-ops.yaml").read_text(encoding="utf-8") == packaged


def test_wrapper_assets_exist_and_look_like_scripts():
    from compoundops.manifest.template import TEMPLATE_WRAPPERS
    assert WRAPPER_NAMES == TEMPLATE_WRAPPERS["platform-cli"]
    markers = {"platform-cli": "PAAS_TOKEN", "ibmc": "IBMC_HOST",
               "mysql": '-p"$DB_PASSWORD"', "postgres": "PGPASSWORD"}
    for family, names in TEMPLATE_WRAPPERS.items():
        for name in names:
            with as_file(wrapper_path(name)) as p:
                text = p.read_text(encoding="utf-8")
            assert text.startswith("#!/"), name
            assert "set -euo pipefail" in text, name
            assert "# skip-in-doc-test" not in text, name
            assert markers[family] in text, name


def test_ibmc_install_wrapper_contains_three_redfish_verbs():
    with as_file(wrapper_path("ibmc-install-os")) as p:
        text = p.read_text(encoding="utf-8")
    assert "VirtualMedia.InsertMedia" in text
    assert "BootSourceOverrideTarget" in text
    assert "ComputerSystem.Reset" in text
    assert "IBMC_ISO_URL" in text


def test_db_backup_wrappers_declare_dump_contract():
    with as_file(wrapper_path("mysql-backup")) as p:
        mysql = p.read_text(encoding="utf-8")
    assert "--single-transaction" in mysql
    assert "gzip" in mysql
    assert "BACKUP_DIR" in mysql
    with as_file(wrapper_path("postgres-backup")) as p:
        pg = p.read_text(encoding="utf-8")
    assert "-Fc" in pg
    assert "BACKUP_DIR" in pg


class TestPlatformScaffold:
    def test_scaffolds_four_executable_wrappers(self, tmp_path, capsys):
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "platform-cli", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        created = payload["wrappers"]["created"]
        assert len(created) == 4
        assert payload["wrappers"]["skipped"] == []
        for name in WRAPPER_NAMES:
            p = tmp_path / "scripts" / f"{name}.sh"
            assert p.is_file()
            assert p.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash")
            assert os.stat(p).st_mode & 0o111  # executable bit

    def test_text_output_mentions_wrappers(self, tmp_path, capsys):
        assert main(["init", "--project-dir", str(tmp_path),
                     "--template", "platform-cli"]) == 0
        out = capsys.readouterr().out
        assert "scaffolded 4 wrapper script(s) into scripts/ (executable)" in out

    def test_skips_existing_never_overwrites_even_with_force(self, tmp_path, capsys):
        dest = tmp_path / "scripts" / "paas-status.sh"
        dest.parent.mkdir(parents=True)
        dest.write_text("# my customized wrapper\n")
        rc = main(["init", "--project-dir", str(tmp_path), "--template",
                   "platform-cli", "--force", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["wrappers"]["skipped"] == [str(dest)]
        assert len(payload["wrappers"]["created"]) == 3
        # --force governs the manifest only; user-edited wrappers survive
        assert dest.read_text() == "# my customized wrapper\n"

    def test_other_templates_get_no_wrappers_key(self, tmp_path, capsys):
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "scripts", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert "wrappers" not in payload
        assert not (tmp_path / "scripts" / "paas-status.sh").exists()


class TestIbmcTemplateManifest:
    """The ibmc template declares the provisioning contract (design spec §3)."""

    def _load(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        with as_file(template_path("ibmc")) as p:
            shutil.copyfile(p, ops / "project-ops.yaml")
        return load_manifest(tmp_path)

    def test_environments_and_approval(self, tmp_path):
        m = self._load(tmp_path)
        assert not m.environments["lab"].protected
        assert m.environments["prod"].protected

    def test_install_os_task_and_secrets(self, tmp_path):
        m = self._load(tmp_path)
        task = m.tasks["install-os"]
        assert task.command == "scripts/ibmc-install-os.sh"
        assert task.timeout == 120
        assert "IBMC_LAB_USER" in m.secrets
        assert "IBMC_LAB_PASS" in m.secrets
        assert "IBMC_PROD_USER" in m.secrets
        assert "IBMC_PROD_PASS" in m.secrets

    def test_bmc_service_channels_and_facts(self, tmp_path):
        m = self._load(tmp_path)
        bmc = m.services["bmc"]
        assert bmc.health is not None and bmc.health.type == "command"
        assert bmc.health.command == "scripts/ibmc-status.sh"
        assert bmc.logs is not None and bmc.logs.command == "scripts/ibmc-status.sh"
        assert m.diagnose.facts[0].name == "bmc-system"
        assert m.project.version_command == "scripts/ibmc-status.sh --version"

    def test_status_wrapper_trusted_in_read_mode(self, tmp_path):
        from compoundops.executor.factory import build_trusted_commands
        assert "scripts/ibmc-status.sh" in build_trusted_commands(self._load(tmp_path))


class TestIbmcScaffold:
    def test_scaffolds_two_executable_wrappers(self, tmp_path, capsys):
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "ibmc", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["wrappers"]["created"]) == 2
        assert payload["wrappers"]["skipped"] == []
        for name in ("ibmc-status", "ibmc-install-os"):
            p = tmp_path / "scripts" / f"{name}.sh"
            assert p.is_file()
            assert p.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash")
            assert os.stat(p).st_mode & 0o111  # executable bit

    def test_skip_existing_wrapper_never_overwrites(self, tmp_path, capsys):
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "ibmc-status.sh").write_text("# mine", encoding="utf-8")
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "ibmc", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["wrappers"]["created"]) == 1
        assert any("ibmc-status.sh" in s for s in payload["wrappers"]["skipped"])
        assert (scripts / "ibmc-status.sh").read_text(encoding="utf-8") == "# mine"


class TestMysqlTemplateManifest:
    """The mysql template declares the instance-ops contract (design spec §3)."""

    def _load(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        with as_file(template_path("mysql")) as p:
            shutil.copyfile(p, ops / "project-ops.yaml")
        return load_manifest(tmp_path)

    def test_environments_and_approval(self, tmp_path):
        m = self._load(tmp_path)
        assert not m.environments["lab"].protected
        assert m.environments["prod"].protected

    def test_backup_task_and_secrets(self, tmp_path):
        m = self._load(tmp_path)
        task = m.tasks["backup"]
        assert task.command == "scripts/mysql-backup.sh"
        assert task.timeout == 3600
        for s in ("MYSQL_LAB_USER", "MYSQL_LAB_PASSWORD",
                  "MYSQL_PROD_USER", "MYSQL_PROD_PASSWORD"):
            assert s in m.secrets

    def test_db_service_channels_and_facts(self, tmp_path):
        m = self._load(tmp_path)
        db = m.services["mysql"]
        assert db.health is not None and db.health.type == "command"
        assert db.health.command == "scripts/mysql-status.sh"
        assert db.logs is not None and db.logs.command == "scripts/mysql-status.sh"
        assert m.diagnose.facts[0].name == "mysql-status"
        assert m.project.version_command == "scripts/mysql-status.sh --version"

    def test_status_wrapper_trusted_in_read_mode(self, tmp_path):
        from compoundops.executor.factory import build_trusted_commands
        assert "scripts/mysql-status.sh" in build_trusted_commands(self._load(tmp_path))


class TestPostgresTemplateManifest:
    """The postgres template mirrors mysql with pg names (design spec §3)."""

    def _load(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        with as_file(template_path("postgres")) as p:
            shutil.copyfile(p, ops / "project-ops.yaml")
        return load_manifest(tmp_path)

    def test_environments_and_approval(self, tmp_path):
        m = self._load(tmp_path)
        assert not m.environments["lab"].protected
        assert m.environments["prod"].protected

    def test_backup_task_and_secrets(self, tmp_path):
        m = self._load(tmp_path)
        task = m.tasks["backup"]
        assert task.command == "scripts/postgres-backup.sh"
        assert task.timeout == 3600
        for s in ("POSTGRES_LAB_USER", "POSTGRES_LAB_PASSWORD",
                  "POSTGRES_PROD_USER", "POSTGRES_PROD_PASSWORD"):
            assert s in m.secrets

    def test_db_service_channels_and_facts(self, tmp_path):
        m = self._load(tmp_path)
        db = m.services["postgres"]
        assert db.health is not None and db.health.type == "command"
        assert db.health.command == "scripts/postgres-status.sh"
        assert db.logs is not None and db.logs.command == "scripts/postgres-status.sh"
        assert m.diagnose.facts[0].name == "postgres-status"
        assert m.project.version_command == "scripts/postgres-status.sh --version"

    def test_status_wrapper_trusted_in_read_mode(self, tmp_path):
        from compoundops.executor.factory import build_trusted_commands
        assert "scripts/postgres-status.sh" in build_trusted_commands(self._load(tmp_path))


class TestDbTemplateScaffold:
    def test_mysql_scaffolds_two_executable_wrappers(self, tmp_path, capsys):
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "mysql", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["wrappers"]["created"]) == 2
        assert payload["wrappers"]["skipped"] == []
        for name in ("mysql-status", "mysql-backup"):
            p = tmp_path / "scripts" / f"{name}.sh"
            assert p.is_file()
            assert p.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash")
            assert os.stat(p).st_mode & 0o111  # executable bit

    def test_postgres_scaffolds_two_executable_wrappers(self, tmp_path, capsys):
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "postgres", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["wrappers"]["created"]) == 2
        assert payload["wrappers"]["skipped"] == []
        for name in ("postgres-status", "postgres-backup"):
            p = tmp_path / "scripts" / f"{name}.sh"
            assert p.is_file()
            assert p.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash")
            assert os.stat(p).st_mode & 0o111  # executable bit

    def test_skip_existing_wrapper_never_overwrites(self, tmp_path, capsys):
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "mysql-status.sh").write_text("# mine", encoding="utf-8")
        rc = main(["init", "--project-dir", str(tmp_path),
                   "--template", "mysql", "--json"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert len(payload["wrappers"]["created"]) == 1
        assert any("mysql-status.sh" in s for s in payload["wrappers"]["skipped"])
        assert (scripts / "mysql-status.sh").read_text(encoding="utf-8") == "# mine"


class TestAiServiceTemplateManifest:
    """The ai-service template declares the AI ops contract (design spec §3)."""

    def _load(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        with as_file(template_path("ai-service")) as p:
            shutil.copyfile(p, ops / "project-ops.yaml")
        return load_manifest(tmp_path)

    def test_environments(self, tmp_path):
        m = self._load(tmp_path)
        assert m.environments["dev"].type == "local"
        test_env = m.environments["test"]
        assert test_env.type == "ssh"
        assert test_env.env["LD_LIBRARY_PATH"] == "/usr/lib64"

    def test_service_channels(self, tmp_path):
        m = self._load(tmp_path)
        web = m.services["web"]
        assert web.health.type == "command"
        assert web.health.command.startswith("curl -fsS")
        assert web.logs is not None and web.logs.command.startswith("docker logs")
        for name, needle in (("extract", "gpu-host:8005/version"),
                             ("vector-db", "gpu-host:18080/health")):
            health = m.services[name].health
            assert health.type == "command" and needle in health.command

    def test_version_command_task_and_disk(self, tmp_path):
        m = self._load(tmp_path)
        assert m.project.version_command.startswith("docker inspect")
        task = m.tasks["build-index"]
        assert task.verify == "health"
        assert task.timeout == 3600
        assert m.resources.disk[0].path == "/data"
        assert m.resources.disk[0].warn_percent == 85

    def test_facts_names_and_commands(self, tmp_path):
        m = self._load(tmp_path)
        by_name = {f.name: f.command for f in m.diagnose.facts}
        assert set(by_name) == {"containers", "web-container-state", "gpu"}
        assert by_name["containers"] == "docker ps -a"
        assert by_name["gpu"] == "nvidia-smi"

    def test_every_fact_command_is_read_classified(self, tmp_path):
        # 把 reid 注释里的约定升格为守护:模板 facts 开箱即过 READ 白名单
        from compoundops.executor.classify import classify_readonly
        m = self._load(tmp_path)
        for fact in m.diagnose.facts:
            ok, reason = classify_readonly(fact.command)
            assert ok, f"fact {fact.name!r} not READ-safe: {reason}"
