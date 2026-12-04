"""CLI feedback subcommand: dispatch, output envelope, exit codes."""

import json

import pytest

from compoundops.cli.main import main
from compoundops.feedback.service import FeedbackResult


def test_missing_title_is_usage_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        main(["feedback", "--body", "x", "--project-dir", str(tmp_path)])
    assert exc.value.code == 2


def test_blank_title_rejected_without_calling_service(monkeypatch, tmp_path,
                                                      capsys):
    def must_not_run(**kwargs):
        pytest.fail("submit_feedback must not run for blank input")

    monkeypatch.setattr("compoundops.feedback.service.submit_feedback",
                        must_not_run)

    rc = main(["feedback", "--title", "  ", "--body", "x",
               "--project-dir", str(tmp_path)])
    assert rc == 2
    assert "error:" in capsys.readouterr().err


def test_created_json(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "compoundops.feedback.service.submit_feedback",
        lambda **kw: FeedbackResult("created", iid=7,
                                    url="https://git.example/i/7"))
    rc = main(["feedback", "--title", "t", "--body", "b", "--json",
               "--project-dir", str(tmp_path)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["command"] == "feedback"
    assert payload["data"]["result"] == "created"
    assert payload["data"]["iid"] == 7
    assert payload["data"]["url"] == "https://git.example/i/7"


def test_saved_locally_still_exit_zero(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        "compoundops.feedback.service.submit_feedback",
        lambda **kw: FeedbackResult("saved_locally",
                                    draft_path="/tmp/x.md",
                                    reason="no token"))
    rc = main(["feedback", "--title", "t", "--body", "b",
               "--project-dir", str(tmp_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "draft saved" in out and "/tmp/x.md" in out


def test_command_flag_reaches_service(monkeypatch, tmp_path, capsys):
    captured = {}

    def fake_submit(**kw):
        captured.update(kw)
        return FeedbackResult("created", iid=1, url="https://git.example/i/1")

    monkeypatch.setattr("compoundops.feedback.service.submit_feedback", fake_submit)
    rc = main(["feedback", "--title", "t", "--body", "b",
               "--command", "compoundops deploy --env test",
               "--run-id", "run-1", "--json", "--project-dir", str(tmp_path)])
    assert rc == 0
    assert captured["command"] == "compoundops deploy --env test"
    assert captured["run_id"] == "run-1"


def test_offline_end_to_end_saves_draft(monkeypatch, tmp_path, capsys):
    """No token configured -> real config+service+outbox path, no network."""
    home = tmp_path / "home"
    monkeypatch.setenv("COMPOUNDOPS_HOME", str(home))
    for var in ("COMPOUNDOPS_GITHUB_TOKEN", "COMPOUNDOPS_GITLAB_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    rc = main(["feedback", "--title", "real smoke", "--body", "offline run",
               "--kind", "suggestion", "--project-dir", str(tmp_path),
               "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["result"] == "saved_locally"
    assert payload["data"]["reason"].startswith(
        "no token — set $COMPOUNDOPS_GITHUB_TOKEN")
    drafts = list((home / "feedback" / "outbox").glob("*.md"))
    assert len(drafts) == 1
    assert "kind: suggestion" in drafts[0].read_text(encoding="utf-8")


def test_gitlab_token_without_target_saves_draft(monkeypatch, tmp_path, capsys):
    """GitLab provider with a token but no gitlab_url/project_path: no network."""
    home = tmp_path / "home"
    monkeypatch.setenv("COMPOUNDOPS_HOME", str(home))
    home.mkdir()
    (home / "feedback.yaml").write_text("provider: gitlab\n", encoding="utf-8")
    monkeypatch.setenv("COMPOUNDOPS_GITLAB_TOKEN", "dummy-token")
    rc = main(["feedback", "--title", "half configured", "--body", "no target",
               "--project-dir", str(tmp_path), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["data"]["result"] == "saved_locally"
    assert "gitlab_url" in payload["data"]["reason"]
    assert len(list((home / "feedback" / "outbox").glob("*.md"))) == 1


def test_github_token_env_end_to_end_files_issue(monkeypatch, tmp_path, capsys):
    """$COMPOUNDOPS_GITHUB_TOKEN alone is enough: default provider and repo."""
    from compoundops.feedback.github import GitHubClient
    home = tmp_path / "home"
    monkeypatch.setenv("COMPOUNDOPS_HOME", str(home))
    monkeypatch.setenv("COMPOUNDOPS_GITHUB_TOKEN", "dummy-token")
    sent = {}

    def fake_transport(method, url, headers, body):
        sent.update(method=method, url=url, auth=headers["Authorization"])
        return 201, {"number": 5, "html_url": "https://github.com/o/r/issues/5"}

    monkeypatch.setattr(
        "compoundops.feedback.service.make_client",
        lambda config: GitHubClient(config.github_repo, config.token,
                                    transport=fake_transport))
    rc = main(["feedback", "--title", "found a bug", "--body", "it broke",
               "--project-dir", str(tmp_path)])
    assert rc == 0
    assert sent == {"method": "POST",
                    "url": "https://api.github.com/repos/kufeng76/compound-ops/issues",
                    "auth": "Bearer dummy-token"}
    assert "issue #5 filed: https://github.com/o/r/issues/5" in capsys.readouterr().out
