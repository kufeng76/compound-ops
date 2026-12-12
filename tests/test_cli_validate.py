"""validate: standalone manifest validation (the agent's edit→validate loop)."""
from compoundops.cli.main import main


def test_validate_ok(tmp_project, capsys):
    assert main(["validate", "--project-dir", str(tmp_project)]) == 0
    assert "OK" in capsys.readouterr().out


def test_validate_reports_issues(tmp_project, capsys):
    (tmp_project / ".ops" / "project-ops.yaml").write_text(
        "project:\n  name: x\nenvironments:\n  dev:\n    type: bogus\n")
    assert main(["validate", "--project-dir", str(tmp_project)]) == 3
    err = capsys.readouterr().err
    assert "environments.dev.type" in err


def test_validate_missing_manifest(tmp_path, capsys):
    assert main(["validate", "--project-dir", str(tmp_path)]) == 3
    assert "init" in capsys.readouterr().err


def test_validate_json(tmp_project, capsys):
    import json
    assert main(["validate", "--project-dir", str(tmp_project), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True and payload["command"] == "validate"


class TestValidateAdvisories:
    def _manifest(self, tmp_path, body):
        ops = tmp_path / ".ops"
        ops.mkdir(exist_ok=True)
        (ops / "project-ops.yaml").write_text(body)

    def test_unset_secret_is_advisory_not_error(self, tmp_path, monkeypatch, capsys):
        import json
        monkeypatch.delenv("COMPOUNDOPS_TEST_SECRET", raising=False)
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "secrets: [COMPOUNDOPS_TEST_SECRET]\n")
        assert main(["validate", "--project-dir", str(tmp_path), "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert any("COMPOUNDOPS_TEST_SECRET" in a for a in payload["advisories"])

    def test_set_secret_is_silent(self, tmp_path, monkeypatch, capsys):
        import json
        monkeypatch.setenv("COMPOUNDOPS_TEST_SECRET", "v")
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "secrets: [COMPOUNDOPS_TEST_SECRET]\n")
        assert main(["validate", "--project-dir", str(tmp_path), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["advisories"] == []

    def test_impossible_threshold_is_advisory(self, tmp_path, capsys):
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - path: /data1\n      warn_percent: 101\n")
        assert main(["validate", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "warning:" in out and "warn_percent" in out

    def test_threshold_of_zero_is_advisory(self, tmp_path, capsys):
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - path: /data1\n      warn_percent: 0\n")
        assert main(["validate", "--project-dir", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "warning:" in out and "warn_percent 0 is <= 0 and always triggers" in out

    def test_negative_threshold_is_advisory(self, tmp_path, capsys):
        import json
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - path: /data1\n      warn_percent: -5\n")
        assert main(["validate", "--project-dir", str(tmp_path), "--json"]) == 0
        advisories = json.loads(capsys.readouterr().out)["advisories"]
        assert advisories == [
            "resources.disk[/data1].warn_percent -5 is <= 0 and always triggers"]

    def test_threshold_at_100_is_not_advisory(self, tmp_path, capsys):
        import json
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n"
                       "resources:\n  disk:\n    - path: /data1\n      warn_percent: 100\n")
        assert main(["validate", "--project-dir", str(tmp_path), "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["advisories"] == []

    def test_human_output_still_prints_ok(self, tmp_path, capsys):
        self._manifest(tmp_path,
                       "project: {name: x}\nenvironments: {dev: {type: local}}\n")
        assert main(["validate", "--project-dir", str(tmp_path)]) == 0
        assert "OK" in capsys.readouterr().out
