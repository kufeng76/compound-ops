"""Feedback service: compose/redact, dedup, labels retry, outbox fallback."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from compoundops.feedback.config import DEFAULT_GITHUB_REPO, FeedbackConfig
from compoundops.feedback.gitlab import GitLabClient
from compoundops.feedback.github import GitHubClient
from compoundops.feedback.service import (
    FeedbackResult, make_client, submit_feedback,
)
from compoundops.feedback.transport import FeedbackAPIError

NOW = datetime(2026, 10, 14, 12, 0, 0, tzinfo=timezone.utc)
TITLE = "deploy plan lacks digest"
BODY = "steps show no image digest"
# the default provider is GitHub; these tests inject a fake client, so the
# service logic is exercised tracker-neutrally
GITLAB = dict(provider="gitlab", gitlab_url="https://gitlab.example.com",
              project_path="team/compound-ops")


class FakeClient:
    def __init__(self, search_hits=None, create_results=None):
        self.search_hits = search_hits or []
        self.create_results = list(create_results
                                   or [{"iid": 7, "web_url": "https://git.example/i/7"}])
        self.calls = []

    def search_open_issues(self, title):
        self.calls.append(("search", title))
        return self.search_hits

    def create_issue(self, title, body, labels):
        self.calls.append(("create", title, body, labels))
        result = self.create_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def add_comment(self, iid, body):
        self.calls.append(("comment", iid, body))


def run(client, home, *, config=None, title=TITLE, body=BODY, kind="bug",
        command=None, run_id=None, project_dir=None):
    return submit_feedback(
        title=title, body=body, kind=kind, command=command, run_id=run_id,
        project_dir=project_dir or home, home=home,
        config=config or FeedbackConfig(token="tok"),
        client=client, now=NOW,
    )


def test_creates_issue_with_footer_and_labels(tmp_path):
    client = FakeClient()
    result = run(client, tmp_path, command="compoundops deploy --env test",
                 run_id="run-20261014-1")
    assert result.result == "created"
    assert result.iid == 7
    assert result.url == "https://git.example/i/7"
    kind, title, body, labels = client.calls[1]
    assert kind == "create"
    assert labels == ["agent-feedback", "bug"]
    assert "compoundops" in body            # version footer
    assert "deploy --env test" in body      # command line
    assert "run-20261014-1" in body         # run reference
    assert BODY in body                     # user content kept


def test_duplicate_title_becomes_comment(tmp_path):
    client = FakeClient(search_hits=[
        {"iid": 3, "title": TITLE, "web_url": "u3"}])
    result = run(client, tmp_path)
    assert result.result == "commented"
    assert result.iid == 3 and result.url == "u3"
    assert [c[0] for c in client.calls] == ["search", "comment"]
    assert client.calls[1][1] == 3
    assert "+1 seen again (automated)" in client.calls[1][2]
    assert BODY in client.calls[1][2]


def test_bad_request_retries_without_labels(tmp_path):
    client = FakeClient(create_results=[
        FeedbackAPIError("bad_request", 400, "labels invalid"),
        {"iid": 9, "web_url": "u9"},
    ])
    result = run(client, tmp_path)
    assert result.result == "created" and result.iid == 9
    assert client.calls[1][3] == ["agent-feedback", "bug"]
    assert client.calls[2][3] == []


def test_no_token_saves_draft(tmp_path):
    home = tmp_path / "home"
    result = run(FakeClient(), home, config=FeedbackConfig(token=None))
    assert result.result == "saved_locally"
    assert "token" in result.reason
    draft = Path(result.draft_path)
    assert draft.is_file()
    text = draft.read_text(encoding="utf-8")
    assert f"title: {TITLE}" in text
    assert "kind: bug" in text
    assert BODY in text
    assert "20261014-120000" in draft.name


def test_gitlab_token_without_target_saves_draft(tmp_path):
    """GitLab half-configured (token but no gitlab_url/project_path) must
    not raise: a relative URL would otherwise escape as a urllib ValueError."""
    client = FakeClient()
    result = run(client, tmp_path,
                 config=FeedbackConfig(provider="gitlab", token="tok"))
    assert result.result == "saved_locally"
    assert "gitlab_url" in result.reason
    assert "project_path" in result.reason
    assert client.calls == []          # no request attempted
    assert Path(result.draft_path).is_file()


def test_auth_error_reason_and_draft(tmp_path):
    client = FakeClient(create_results=[
        FeedbackAPIError("auth", 401, "bad credentials")])
    result = run(client, tmp_path)
    assert result.result == "saved_locally"
    assert "token invalid or expired" in result.reason
    assert Path(result.draft_path).is_file()


def test_network_error_reason(tmp_path):
    client = FakeClient(create_results=[
        FeedbackAPIError("network", None, "no route")])
    result = run(client, tmp_path)
    assert result.result == "saved_locally"
    assert "network" in result.reason


def test_manifest_secret_values_redacted(tmp_project, monkeypatch):
    monkeypatch.setenv("MYSQL_PASSWORD", "s3cr3t-value")
    home = tmp_project / "feedback-home"
    client = FakeClient()
    submit_feedback(title=f"leak {TITLE} s3cr3t-value",
                    body="body mentions s3cr3t-value",
                    project_dir=tmp_project, home=home,
                    config=FeedbackConfig(token="tok"), client=client, now=NOW)
    assert "s3cr3t-value" not in client.calls[0][1]   # title
    assert "s3cr3t-value" not in client.calls[1][2]   # body
    assert "***REDACTED***" in client.calls[1][2]


def test_gitlab_pat_shape_redacted(tmp_path):
    client = FakeClient()
    submit_feedback(title="t", body="token was glpat-AbCdEfGh1234567890",
                    project_dir=tmp_path, home=tmp_path / "home",
                    config=FeedbackConfig(token="tok"), client=client, now=NOW)
    assert "glpat-AbCdEfGh1234567890" not in client.calls[1][2]
    assert "***REDACTED***" in client.calls[1][2]


def test_comment_path_redacts_secrets(tmp_project, monkeypatch):
    monkeypatch.setenv("MYSQL_PASSWORD", "s3cr3t-value")
    home = tmp_project / "feedback-home"
    client = FakeClient(search_hits=[
        {"iid": 3, "title": TITLE, "web_url": "u3"}])
    submit_feedback(title=TITLE, body=f"body mentions s3cr3t-value",
                    project_dir=tmp_project, home=home,
                    config=FeedbackConfig(token="tok"), client=client, now=NOW)
    comment = client.calls[1][2]
    assert "s3cr3t-value" not in comment


def test_draft_header_redacts_command(tmp_project, monkeypatch):
    monkeypatch.setenv("MYSQL_PASSWORD", "s3cr3t-value")
    home = tmp_project / "home"
    result = submit_feedback(title="t", body="b",
                             command="deploy --password s3cr3t-value",
                             project_dir=tmp_project, home=home,
                             config=FeedbackConfig(token=None), client=FakeClient(),
                             now=NOW)
    text = Path(result.draft_path).read_text(encoding="utf-8")
    assert "s3cr3t-value" not in text


def test_outbox_failure_raises_oserror(tmp_path):
    blocker = tmp_path / "home"
    blocker.write_text("not a dir", encoding="utf-8")
    with pytest.raises(OSError):
        run(FakeClient(), blocker, config=FeedbackConfig(token=None))


def test_draft_filename_collision_counter(tmp_path):
    home = tmp_path / "home"
    for _ in range(2):
        result = run(FakeClient(), home, config=FeedbackConfig(token=None))
    assert Path(result.draft_path).name.endswith("-2.md")


def test_auth_error_reason_mentions_token_config(tmp_path):
    client = FakeClient(create_results=[
        FeedbackAPIError("auth", 401, None)])
    result = run(client, tmp_path)
    assert result.result == "saved_locally"
    assert result.reason == ("401 — token invalid or expired; check "
                             "$COMPOUNDOPS_GITHUB_TOKEN or `token:` in "
                             "feedback.yaml")


class TestMakeClient:
    def test_github_by_default(self):
        client = make_client(FeedbackConfig(token="tok"))
        assert isinstance(client, GitHubClient)
        assert client.repo == DEFAULT_GITHUB_REPO

    def test_gitlab_when_configured(self):
        client = make_client(FeedbackConfig(token="tok", **GITLAB))
        assert isinstance(client, GitLabClient)
        assert client.base_url == "https://gitlab.example.com"
        assert client.project_path == "team/compound-ops"


class TestReasons:
    def test_forbidden_explains_fine_grained_scope(self, tmp_path):
        client = FakeClient(create_results=[
            FeedbackAPIError("forbidden", 403, "Resource not accessible")])
        result = run(client, tmp_path)
        assert "Issues: Read and write" in result.reason

    def test_rate_limited(self, tmp_path):
        client = FakeClient(create_results=[
            FeedbackAPIError("rate_limited", 429, "secondary rate limit")])
        assert "rate limited" in run(client, tmp_path).reason

    def test_gitlab_not_found_names_gitlab_keys(self, tmp_path):
        client = FakeClient(create_results=[
            FeedbackAPIError("not_found", 404, "Project Not Found")])
        result = run(client, tmp_path, config=FeedbackConfig(token="tok", **GITLAB))
        assert "project_path/gitlab_url" in result.reason

    def test_github_not_found_names_repo_key(self, tmp_path):
        client = FakeClient(create_results=[
            FeedbackAPIError("not_found", 404, "Not Found")])
        assert "github_repo" in run(client, tmp_path).reason


def test_submit_degrades_to_outbox_offline(tmp_path, monkeypatch):
    """No client injected: the service goes through make_client, and a
    network failure degrades to a draft instead of raising."""
    calls = []

    def offline(method, url, headers, body):
        calls.append(url)
        raise FeedbackAPIError("network", None, "offline in test")

    monkeypatch.setattr(
        "compoundops.feedback.service.make_client",
        lambda config: GitHubClient(config.github_repo, config.token,
                                    transport=offline))
    result = submit_feedback(title=TITLE, body=BODY, home=tmp_path,
                             project_dir=tmp_path, now=NOW,
                             config=FeedbackConfig(token="usertok"))
    assert result.result == "saved_locally"
    assert result.reason == "network error (offline in test)"
    assert calls[0].startswith(
        "https://api.github.com/repos/kufeng76/compound-ops/issues?")
    assert Path(result.draft_path).is_file()


@pytest.mark.parametrize("token", [
    "ghp_" + "A1b2C3d4" * 5,             # classic personal access token
    "github_pat_" + "A1b2C3d4E5f6" * 7,  # fine-grained personal access token
    "gho_" + "A1b2C3d4" * 5,             # OAuth token
])
def test_github_token_shapes_redacted(tmp_path, token):
    client = FakeClient()
    submit_feedback(title="t", body=f"oops pasted {token}",
                    project_dir=tmp_path, home=tmp_path / "home",
                    config=FeedbackConfig(token="tok"), client=client, now=NOW)
    assert token not in client.calls[1][2]
    assert "***REDACTED***" in client.calls[1][2]


def test_glptt_shape_redacted(tmp_path):
    client = FakeClient()
    submit_feedback(title="t", body="token was glptt-AbCdEfGh1234567890",
                    project_dir=tmp_path, home=tmp_path / "home",
                    config=FeedbackConfig(token="tok"), client=client, now=NOW)
    assert "glptt-AbCdEfGh1234567890" not in client.calls[1][2]
    assert "***REDACTED***" in client.calls[1][2]
