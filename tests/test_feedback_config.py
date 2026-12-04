"""Feedback config: providers, file overrides, env token precedence, gh opt-in."""

import subprocess

import pytest

from compoundops.feedback.config import (
    DEFAULT_GITHUB_REPO,
    FeedbackConfig,
    FeedbackConfigError,
    config_home,
    gh_auth_token,
    load_config,
)


def test_defaults_without_file(tmp_path):
    cfg = load_config(home=tmp_path, env={})
    assert cfg == FeedbackConfig(
        gitlab_url="",
        project_path="",
        labels=["agent-feedback"],
        token=None,
    )


def test_file_overrides(tmp_path):
    (tmp_path / "feedback.yaml").write_text(
        "gitlab_url: https://gitlab.internal\n"
        "project_path: team/compound-ops\n"
        "labels: [feedback, agent]\n"
        "token: filetok\n", encoding="utf-8")
    cfg = load_config(home=tmp_path, env={})
    assert cfg.gitlab_url == "https://gitlab.internal"
    assert cfg.project_path == "team/compound-ops"
    assert cfg.labels == ["feedback", "agent"]
    assert cfg.token == "filetok"


def test_env_token_beats_file_token(tmp_path):
    # a file with only `token:` is provider-less, hence GitHub (the default)
    (tmp_path / "feedback.yaml").write_text("token: filetok\n", encoding="utf-8")
    cfg = load_config(home=tmp_path, env={"COMPOUNDOPS_GITHUB_TOKEN": "envtok"})
    assert cfg.token == "envtok"


def test_config_home_env(monkeypatch, tmp_path):
    monkeypatch.setenv("COMPOUNDOPS_HOME", str(tmp_path))
    assert config_home() == tmp_path


def test_invalid_yaml_raises(tmp_path):
    (tmp_path / "feedback.yaml").write_text("token: [unclosed\n", encoding="utf-8")
    with pytest.raises(FeedbackConfigError):
        load_config(home=tmp_path, env={})


def test_labels_scalar_wraps_to_list(tmp_path):
    (tmp_path / "feedback.yaml").write_text("labels: agent-feedback\n", encoding="utf-8")
    assert load_config(home=tmp_path, env={}).labels == ["agent-feedback"]


def test_labels_mapping_raises_config_error(tmp_path):
    (tmp_path / "feedback.yaml").write_text("labels: {a: 1}\n", encoding="utf-8")
    with pytest.raises(FeedbackConfigError):
        load_config(home=tmp_path, env={})


def test_default_provider_is_github(tmp_path):
    cfg = load_config(home=tmp_path, env={})
    assert cfg.provider == "github"
    assert cfg.github_repo == DEFAULT_GITHUB_REPO
    assert cfg.use_gh is False


def test_gitlab_target_without_provider_means_gitlab(tmp_path):
    (tmp_path / "feedback.yaml").write_text(
        "gitlab_url: https://gitlab.internal\n", encoding="utf-8")
    assert load_config(home=tmp_path, env={}).provider == "gitlab"


def test_explicit_provider_wins_over_gitlab_keys(tmp_path):
    (tmp_path / "feedback.yaml").write_text(
        "provider: github\ngitlab_url: https://gitlab.internal\n", encoding="utf-8")
    assert load_config(home=tmp_path, env={}).provider == "github"


def test_unknown_provider_is_config_error(tmp_path):
    (tmp_path / "feedback.yaml").write_text("provider: jira\n", encoding="utf-8")
    with pytest.raises(FeedbackConfigError, match="provider"):
        load_config(home=tmp_path, env={})


@pytest.mark.parametrize("repo", ["owner", "a/b/c", "owner/"])
def test_malformed_github_repo_is_config_error(tmp_path, repo):
    (tmp_path / "feedback.yaml").write_text(f"github_repo: '{repo}'\n", encoding="utf-8")
    with pytest.raises(FeedbackConfigError, match="github_repo"):
        load_config(home=tmp_path, env={})


def test_token_env_var_follows_provider(tmp_path):
    env = {"COMPOUNDOPS_GITLAB_TOKEN": "gtok", "COMPOUNDOPS_GITHUB_TOKEN": "ghtok"}
    (tmp_path / "feedback.yaml").write_text(
        "provider: gitlab\ngitlab_url: https://gitlab.internal\n"
        "project_path: g/p\n", encoding="utf-8")
    assert load_config(home=tmp_path, env=env).token == "gtok"
    (tmp_path / "feedback.yaml").write_text("provider: github\n", encoding="utf-8")
    assert load_config(home=tmp_path, env=env).token == "ghtok"


def test_github_token_env_var_without_file(tmp_path):
    cfg = load_config(home=tmp_path, env={"COMPOUNDOPS_GITHUB_TOKEN": "ghtok"})
    assert cfg.provider == "github" and cfg.token == "ghtok"


def test_use_gh_false_never_calls_gh(tmp_path, monkeypatch):
    (tmp_path / "feedback.yaml").write_text("use_gh: false\n", encoding="utf-8")
    monkeypatch.setattr("compoundops.feedback.config.gh_auth_token",
                        lambda: pytest.fail("gh must not be consulted"))
    assert load_config(home=tmp_path, env={}).token is None


def test_use_gh_true_borrows_gh_login_when_no_token(tmp_path, monkeypatch):
    (tmp_path / "feedback.yaml").write_text("use_gh: true\n", encoding="utf-8")
    monkeypatch.setattr("compoundops.feedback.config.gh_auth_token",
                        lambda: "ghtok")
    assert load_config(home=tmp_path, env={}).token == "ghtok"


def test_use_gh_does_not_override_explicit_token(tmp_path, monkeypatch):
    (tmp_path / "feedback.yaml").write_text("use_gh: true\ntoken: filetok\n",
                                            encoding="utf-8")
    monkeypatch.setattr("compoundops.feedback.config.gh_auth_token",
                        lambda: pytest.fail("explicit token wins"))
    assert load_config(home=tmp_path, env={}).token == "filetok"


def test_use_gh_ignored_for_gitlab(tmp_path, monkeypatch):
    (tmp_path / "feedback.yaml").write_text("provider: gitlab\nuse_gh: true\n",
                                            encoding="utf-8")
    monkeypatch.setattr("compoundops.feedback.config.gh_auth_token",
                        lambda: pytest.fail("gh is GitHub-only"))
    assert load_config(home=tmp_path, env={}).token is None


def test_use_gh_must_be_bool(tmp_path):
    (tmp_path / "feedback.yaml").write_text("use_gh: yes please\n", encoding="utf-8")
    with pytest.raises(FeedbackConfigError, match="use_gh"):
        load_config(home=tmp_path, env={})


class TestGhAuthToken:
    def fake_gh(self, monkeypatch, returncode=0, stdout="ghtok\n"):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, returncode, stdout=stdout,
                                               stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)
        return calls

    def test_returns_stripped_token(self, monkeypatch):
        calls = self.fake_gh(monkeypatch)
        assert gh_auth_token() == "ghtok"
        assert calls == [["gh", "auth", "token"]]

    def test_logged_out_is_none(self, monkeypatch):
        self.fake_gh(monkeypatch, returncode=1, stdout="")
        assert gh_auth_token() is None

    def test_missing_gh_binary_is_none(self, monkeypatch):
        def missing(*args, **kwargs):
            raise FileNotFoundError("gh")

        monkeypatch.setattr(subprocess, "run", missing)
        assert gh_auth_token() is None
