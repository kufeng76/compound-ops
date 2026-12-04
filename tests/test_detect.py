"""detect: deterministic project-kind → template suggestion."""
from compoundops.manifest.detect import detect_template


def test_compose_project(tmp_path):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    assert detect_template(tmp_path) == "compose"


def test_compose_yaml_variant(tmp_path):
    (tmp_path / "compose.yaml").write_text("services: {}\n")
    assert detect_template(tmp_path) == "compose"


def test_scripts_project(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "test.sh").write_text("#!/bin/sh\n")
    assert detect_template(tmp_path) == "scripts"


def test_web_service_project(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    assert detect_template(tmp_path) == "web-service"


def test_unknown_defaults_to_generic(tmp_path):
    assert detect_template(tmp_path) == "default"


def test_init_detect_end_to_end(tmp_path, capsys):
    import json

    from compoundops.cli.main import main
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "deploy.sh").write_text("#!/bin/sh\n")
    assert main(["init", "--project-dir", str(tmp_path), "--detect", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["template"] == "scripts"
