"""Tests for manifest loading and schema validation."""

from pathlib import Path

import pytest

from compoundops.manifest.loader import ManifestError, load_manifest
from conftest import VALID_MANIFEST


def write_manifest(tmp_path: Path, text: str) -> Path:
    ops = tmp_path / ".ops"
    ops.mkdir(exist_ok=True)
    path = ops / "project-ops.yaml"
    path.write_text(text)
    return tmp_path


class TestLoadValid:
    def test_loads_all_sections(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.project.name == "demo-app"
        assert set(m.environments) == {"dev", "test", "prod"}
        assert set(m.services) == {"api", "vector-search", "frontend"}
        assert [d.name for d in m.dependencies] == ["mysql", "redis"]
        assert m.test is not None and m.test.command == "./scripts/test.sh"
        assert m.deploy.command == "./scripts/deploy.sh"
        assert m.rollback.command == "./scripts/rollback.sh"

    def test_environment_types(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.environments["dev"].type == "local"
        assert m.environments["test"].type == "ssh"
        assert m.environments["test"].host == "test-host"
        assert m.environments["test"].user == "deploy"

    def test_health_specs_parsed(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.services["api"].health.type == "http"
        assert m.services["api"].health.url == "http://localhost:8000/health"
        assert m.services["vector-search"].health.type == "process"
        assert m.services["vector-search"].health.pattern == "vector_search"

    def test_service_host_role_resolves(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.services["vector-search"].host == "compute"
        assert m.environments["prod"].hosts["compute"].host == "compute-prod"

    def test_action_timeout_default_and_override(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.test.timeout == 600  # explicit
        assert m.deploy.timeout == 300  # default
        assert m.rollback.timeout == 300

    def test_extra_policy_fields(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        assert m.read_only_commands == ["bin/status.sh"]
        assert m.secrets == ["MYSQL_PASSWORD"]

    def test_template_manifest_is_valid(self):
        repo_root = Path(__file__).resolve().parents[1]
        m = load_manifest_data(repo_root / "templates" / "project-ops.yaml")
        assert m.project.name


def load_manifest_data(path: Path):
    """Load a manifest file directly (templates are not inside .ops/)."""
    from compoundops.manifest.loader import load_manifest_file

    return load_manifest_file(path)


class TestProtected:
    def test_prod_defaults_to_protected(self, tmp_project: Path):
        m = load_manifest(tmp_project)
        # prod is explicitly protected: true in the fixture
        assert m.environments["prod"].protected is True

    def test_prod_name_implies_protected_without_flag(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    protected: true\n", "")
        write_manifest(tmp_path, text)
        m = load_manifest(tmp_path)
        assert m.environments["prod"].protected is True
        assert m.environments["test"].protected is False
        assert m.environments["dev"].protected is False


class TestValidationErrors:
    def test_missing_manifest(self, tmp_path: Path):
        with pytest.raises(ManifestError, match="project-ops.yaml"):
            load_manifest(tmp_path)

    def test_rejects_unknown_environment_type(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: local", "    type: kubernetes")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="dev.type"):
            load_manifest(tmp_path)

    def test_rejects_unknown_top_level_field(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\nnonsense_field: true\n")
        with pytest.raises(ManifestError, match="nonsense_field"):
            load_manifest(tmp_path)

    def test_http_health_requires_url(self, tmp_path: Path):
        text = VALID_MANIFEST.replace(
            "      type: http\n      url: http://localhost:8000/health", "      type: http"
        )
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="api.*health.*url"):
            load_manifest(tmp_path)

    def test_process_health_requires_pattern(self, tmp_path: Path):
        text = VALID_MANIFEST.replace(
            "      type: process\n      pattern: vector_search", "      type: process"
        )
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="vector-search.*health.*pattern"):
            load_manifest(tmp_path)

    def test_unknown_host_role_named_in_error(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    host: compute", "    host: gpu-node")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="vector-search.*gpu-node"):
            load_manifest(tmp_path)

    def test_all_errors_collected_not_first_only(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: local", "    type: kubernetes")
        text = text.replace("nonsense", "nonsense") + "\nnonsense_field: true\n"
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError) as excinfo:
            load_manifest(tmp_path)
        msg = str(excinfo.value)
        assert "dev.type" in msg and "nonsense_field" in msg

    def test_missing_project_name(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("  name: demo-app\n", "")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="project.name"):
            load_manifest(tmp_path)

    def test_yaml_syntax_error_reported(self, tmp_path: Path):
        write_manifest(tmp_path, "project: [unclosed\n")
        with pytest.raises(ManifestError, match="parse"):
            load_manifest(tmp_path)


EXT_MANIFEST = """\
project:
  name: ext-demo
environments:
  dev:
    type: local
services:
  api:
    type: process
    logs:
      command: docker logs --tail 50 api
  worker:
    type: process
    logs:
      paths: [logs/worker.log]
resources:
  disk:
    - path: /data1
      warn_percent: 90
    - path: /home
diagnose:
  facts:
    - name: containers
      command: docker ps -a
"""


def _load_with(tmp_path, body: str):
    ops = tmp_path / ".ops"
    ops.mkdir(exist_ok=True)
    (ops / "project-ops.yaml").write_text(body)
    return load_manifest(tmp_path)


class TestResourcesSchema:
    def test_disk_rules_parsed_with_default_threshold(self, tmp_path):
        m = _load_with(tmp_path, EXT_MANIFEST)
        assert m.resources is not None
        assert m.resources.disk[0].path == "/data1"
        assert m.resources.disk[0].warn_percent == 90
        assert m.resources.disk[1].path == "/home"
        assert m.resources.disk[1].warn_percent == 85

    def test_disk_entry_requires_path(self, tmp_path):
        with pytest.raises(ManifestError, match="path"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - warn_percent: 90\n")

    def test_disk_warn_percent_must_be_int(self, tmp_path):
        with pytest.raises(ManifestError, match="warn_percent"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - path: /data1\n"
                       "      warn_percent: high\n")


class TestLogsCommandSchema:
    def test_command_channel_parsed(self, tmp_path):
        m = _load_with(tmp_path, EXT_MANIFEST)
        assert m.services["api"].logs.command == "docker logs --tail 50 api"
        assert m.services["api"].logs.paths == []
        assert m.services["worker"].logs.paths == ["logs/worker.log"]
        assert m.services["worker"].logs.command is None

    def test_paths_and_command_mutually_exclusive(self, tmp_path):
        with pytest.raises(ManifestError, match="mutually exclusive"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "services:\n  api:\n    type: process\n    logs:\n"
                       "      paths: [a.log]\n      command: docker logs api\n")

    def test_logs_requires_a_channel(self, tmp_path):
        with pytest.raises(ManifestError, match="either"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "services:\n  api:\n    type: process\n    logs: {}\n")

    def test_blank_log_path_rejected(self, tmp_path):
        with pytest.raises(ManifestError, match="non-empty"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "services:\n  api:\n    type: process\n    logs:\n"
                       "      paths: ['', 'a.log']\n")


class TestDiagnoseFactsSchema:
    def test_facts_parsed(self, tmp_path):
        m = _load_with(tmp_path, EXT_MANIFEST)
        assert m.diagnose is not None
        assert m.diagnose.facts[0].name == "containers"
        assert m.diagnose.facts[0].command == "docker ps -a"

    def test_fact_requires_name_and_command(self, tmp_path):
        with pytest.raises(ManifestError, match="name.*command|command.*name"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "diagnose:\n  facts:\n    - name: only-name\n")


V4_MANIFEST = """\
project:
  name: v4-demo
  version_command: git describe --always
environments:
  dev:
    type: local
    env:
      LD_LIBRARY_PATH: /usr/lib64
    hosts:
      target:
        host: 127.0.0.1
        env:
          LD_LIBRARY_PATH: /opt/custom
services: {}
tasks:
  build-index:
    command: sh scripts/build-index.sh
    timeout: 3600
    verify: health
  backfill:
    command: sh scripts/backfill.sh
"""


class TestTasksSchema:
    def test_tasks_parsed(self, tmp_path):
        m = _load_with(tmp_path, V4_MANIFEST)
        assert m.tasks["build-index"].command == "sh scripts/build-index.sh"
        assert m.tasks["build-index"].timeout == 3600
        assert m.tasks["build-index"].verify == "health"
        assert m.tasks["backfill"].timeout == 300
        assert m.tasks["backfill"].verify is None

    def test_task_command_required(self, tmp_path):
        with pytest.raises(ManifestError, match="command"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "tasks:\n  build:\n    timeout: 60\n")

    def test_task_verify_must_be_health(self, tmp_path):
        with pytest.raises(ManifestError, match="verify"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "tasks:\n  build: {command: x, verify: everything}\n")

    def test_task_name_cannot_shadow_subcommands(self, tmp_path):
        with pytest.raises(ManifestError, match="reserved"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "tasks:\n  deploy: {command: x}\n")


class TestVersionCommandSchema:
    def test_version_command_parsed(self, tmp_path):
        assert _load_with(tmp_path, V4_MANIFEST).project.version_command == \
            "git describe --always"

    def test_version_command_must_be_nonempty(self, tmp_path):
        with pytest.raises(ManifestError, match="version_command"):
            _load_with(tmp_path,
                       "project: {name: x, version_command: ' '}\n"
                       "environments: {dev: {type: local}}\n")


class TestEnvDeclarationsSchema:
    def test_env_and_host_env_parsed(self, tmp_path):
        m = _load_with(tmp_path, V4_MANIFEST)
        dev = m.environments["dev"]
        assert dev.env == {"LD_LIBRARY_PATH": "/usr/lib64"}
        assert dev.hosts["target"].env == {"LD_LIBRARY_PATH": "/opt/custom"}

    def test_env_values_must_be_strings(self, tmp_path):
        with pytest.raises(ManifestError, match="env"):
            _load_with(tmp_path,
                       "project: {name: x}\nenvironments:\n  dev:\n"
                       "    type: local\n    env: {PORT: 8080}\n")


class TestTaskNameAndTimeoutHardening:
    """task names reach evidence filenames; timeouts must be
    validated as manifest errors, never ValueError crashes."""

    def test_task_name_with_path_separator_rejected(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  ../evil: {command: x}\n")
        with pytest.raises(ManifestError, match="invalid task name"):
            load_manifest(tmp_path)

    def test_task_name_with_slash_rejected(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  a/b: {command: x}\n")
        with pytest.raises(ManifestError, match="invalid task name"):
            load_manifest(tmp_path)

    def test_task_name_with_space_rejected(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  build index: {command: x}\n")
        with pytest.raises(ManifestError, match="invalid task name"):
            load_manifest(tmp_path)

    def test_task_name_leading_dot_rejected(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  .hidden: {command: x}\n")
        with pytest.raises(ManifestError, match="invalid task name"):
            load_manifest(tmp_path)

    def test_reasonable_task_name_accepted(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  build-index_v2.1: {command: x}\n")
        m = load_manifest(tmp_path)
        assert "build-index_v2.1" in m.tasks

    def test_task_timeout_non_integer_is_manifest_error(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + '\ntasks:\n  build: {command: x, timeout: "600s"}\n')
        with pytest.raises(ManifestError, match=r"tasks\.build\.timeout.*positive integer"):
            load_manifest(tmp_path)

    def test_task_timeout_zero_rejected(self, tmp_path: Path):
        write_manifest(tmp_path, VALID_MANIFEST + "\ntasks:\n  build: {command: x, timeout: 0}\n")
        with pytest.raises(ManifestError, match=r"tasks\.build\.timeout"):
            load_manifest(tmp_path)

    def test_action_timeout_non_integer_is_manifest_error(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("timeout: 600", "timeout: six")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match=r"test\.timeout.*positive integer"):
            load_manifest(tmp_path)

    def test_action_timeout_negative_rejected(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("timeout: 600", "timeout: -5")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match=r"test\.timeout"):
            load_manifest(tmp_path)


class TestSshHardeningFields:
    """bastion/connect_timeout/retries/multiplex at env and host
    level, with validation and role-over-env resolution done later in the
    factory."""

    ENV_KNOBS = (
        "    bastion: jump@bastion.corp\n"
        "    connect_timeout: 20\n"
        "    retries: 1\n"
        "    multiplex: false\n"
    )

    def test_env_level_fields_parsed(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: ssh\n", "    type: ssh\n" + self.ENV_KNOBS)
        write_manifest(tmp_path, text)
        m = load_manifest(tmp_path)
        env = m.environments["test"]
        assert env.bastion == "jump@bastion.corp"
        assert env.connect_timeout == 20
        assert env.retries == 1
        assert env.multiplex is False

    def test_host_role_overrides_parsed(self, tmp_path: Path):
        text = VALID_MANIFEST.replace(
            "      compute:\n        host: compute-prod\n",
            "      compute:\n        host: compute-prod\n"
            "        bastion: gpu-jump\n        retries: 2\n")
        write_manifest(tmp_path, text)
        m = load_manifest(tmp_path)
        role = m.environments["prod"].hosts["compute"]
        assert role.bastion == "gpu-jump" and role.retries == 2

    def test_bad_retries_rejected(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: ssh\n", "    type: ssh\n    retries: 9\n")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="test.retries"):
            load_manifest(tmp_path)

    def test_non_int_retries_is_manifest_error(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: ssh\n", '    type: ssh\n    retries: "once"\n')
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="test.retries.*must be an integer"):
            load_manifest(tmp_path)

    def test_bad_connect_timeout_rejected(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: ssh\n", "    type: ssh\n    connect_timeout: 0\n")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="test.connect_timeout"):
            load_manifest(tmp_path)

    def test_bad_multiplex_rejected(self, tmp_path: Path):
        text = VALID_MANIFEST.replace("    type: ssh\n", "    type: ssh\n    multiplex: 'yes'\n")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="test.multiplex"):
            load_manifest(tmp_path)


class TestPasswordEnv:
    def _load(self, tmp_path: Path, env_body: str, secrets: str = "[]"):
        root = write_manifest(tmp_path, f"""\
project:
  name: demo-app
environments:
  test:
{env_body}
secrets: {secrets}
""")
        return load_manifest(root)

    def test_env_level_parsed_when_listed_in_secrets(self, tmp_path):
        m = self._load(tmp_path, """\
    type: ssh
    host: srv1
    password_env: EDGE_SSH_PW
""", secrets="[EDGE_SSH_PW]")
        assert m.environments["test"].password_env == "EDGE_SSH_PW"

    def test_host_role_level_parsed(self, tmp_path):
        m = self._load(tmp_path, """\
    type: ssh
    host: srv1
    hosts:
      web:
        host: web1
        password_env: WEB_PW
""", secrets="[WEB_PW]")
        assert m.environments["test"].hosts["web"].password_env == "WEB_PW"

    def test_rejected_on_local_environment(self, tmp_path):
        with pytest.raises(ManifestError) as excinfo:
            self._load(tmp_path, """\
    type: local
    password_env: EDGE_SSH_PW
""", secrets="[EDGE_SSH_PW]")
        assert "only valid for type: ssh" in str(excinfo.value)

    def test_rejected_when_not_a_valid_var_name(self, tmp_path):
        with pytest.raises(ManifestError) as excinfo:
            self._load(tmp_path, """\
    type: ssh
    host: srv1
    password_env: "9bad name"
""", secrets="[]")
        assert "must be a valid environment variable name" in str(excinfo.value)

    def test_rejected_when_missing_from_secrets(self, tmp_path):
        with pytest.raises(ManifestError) as excinfo:
            self._load(tmp_path, """\
    type: ssh
    host: srv1
    password_env: EDGE_SSH_PW
""", secrets="[OTHER]")
        assert ("'EDGE_SSH_PW' must also be listed under top-level secrets"
                in str(excinfo.value))

    def test_host_role_missing_from_secrets_rejected_too(self, tmp_path):
        with pytest.raises(ManifestError) as excinfo:
            self._load(tmp_path, """\
    type: ssh
    host: srv1
    hosts:
      web:
        host: web1
        password_env: WEB_PW
""", secrets="[EDGE_SSH_PW]")
        assert "hosts.web.password_env" in str(excinfo.value)


SCOPED_MANIFEST = """\
project:
  name: scoped

environments:
  cluster-a:
    type: ssh
    host: host-a
    hosts:
      web: {host: web-1}
      extract: {host: extract-1}
  site-b:
    type: ssh
    host: site-b-center
    hosts:
      ingest: {host: site-b-ingest}
  lab:
    type: local

services:
  web:
    type: process
    host: web
    health: {type: process, pattern: nginx}
  extract:
    type: process
    host: extract
    health: {type: process, pattern: extractor}
  ingest:
    type: process
    host: ingest
    health: {type: process, pattern: ingester}
  shared-api:
    type: process
    environments: [cluster-a, site-b]
    health: {type: port, port: 8000}

dependencies: []
test: {command: ./t.sh}
deploy: {command: ./d.sh}
rollback: {command: ./r.sh}
"""


class TestServiceEnvironmentScoping:
    def test_environments_field_accepted(self, tmp_path):
        write_manifest(tmp_path, SCOPED_MANIFEST)
        m = load_manifest(tmp_path)
        assert m.services["shared-api"].environments == ["cluster-a", "site-b"]
        assert m.services["web"].environments is None  # absent = all envs

    def test_unknown_environment_name_rejected(self, tmp_path):
        text = SCOPED_MANIFEST.replace(
            "environments: [cluster-a, site-b]", "environments: [cluster-a, nope]")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="shared-api.*nope"):
            load_manifest(tmp_path)

    def test_environments_must_be_nonempty_list_of_names(self, tmp_path):
        text = SCOPED_MANIFEST.replace(
            "environments: [cluster-a, site-b]", "environments: []")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="shared-api.environments"):
            load_manifest(tmp_path)
        text = SCOPED_MANIFEST.replace(
            "environments: [cluster-a, site-b]", "environments: cluster-a")
        write_manifest(tmp_path, text)
        with pytest.raises(ManifestError, match="shared-api.environments"):
            load_manifest(tmp_path)

    def test_service_scope_reasons(self, tmp_path):
        from compoundops.models.manifest import service_scope
        write_manifest(tmp_path, SCOPED_MANIFEST)
        m = load_manifest(tmp_path)
        assert service_scope(m.services["web"], m.environments["site-b"]) == (
            "host role 'web' not present in environment 'site-b'")
        assert service_scope(m.services["shared-api"],
                             m.environments["lab"]) == (
            "not scoped to environment 'lab'")
        assert service_scope(m.services["web"], m.environments["cluster-a"]) is None
        assert service_scope(m.services["shared-api"],
                             m.environments["site-b"]) is None
        # env without a hosts table: legacy fallback, still in scope
        assert service_scope(m.services["web"], m.environments["lab"]) is None
