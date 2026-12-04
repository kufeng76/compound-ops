"""GitHub client: request construction, dedup filtering, error classification."""

import pytest

from compoundops import __version__
from compoundops.feedback.github import GitHubClient
from compoundops.feedback.transport import FeedbackAPIError

REPO = "grp/repo"
API = "https://api.github.com/repos/grp/repo"


def make_client(status=200, payload=None):
    calls = []

    def fake_transport(method, url, headers, body):
        calls.append({"method": method, "url": url,
                      "headers": dict(headers), "body": body})
        return status, payload

    return GitHubClient(REPO, "tok", transport=fake_transport), calls


class TestSearch:
    def test_lists_open_issues_and_filters_to_exact_title(self):
        client, calls = make_client(payload=[
            {"number": 1, "title": "deploy fails on timeout", "html_url": "u1"},
            {"number": 2, "title": "deploy fails on timeout (longer)", "html_url": "u2"},
            # same title, but a pull request — never a dedup target
            {"number": 3, "title": "deploy fails on timeout", "html_url": "pr",
             "pull_request": {"url": "x"}},
        ])
        hits = client.search_open_issues("deploy fails on timeout")
        assert hits == [{"iid": 1, "web_url": "u1",
                         "title": "deploy fails on timeout"}]
        call = calls[0]
        assert call["method"] == "GET"
        assert call["url"] == (
            f"{API}/issues?state=open&per_page=100&sort=created&direction=desc")
        assert call["headers"]["Authorization"] == "Bearer tok"
        assert call["headers"]["Accept"] == "application/vnd.github+json"
        assert call["headers"]["User-Agent"] == f"compoundops/{__version__}"
        assert call["body"] is None

    def test_non_list_payload_means_no_hits(self):
        client, _ = make_client(payload={"message": "odd"})
        assert client.search_open_issues("t") == []


class TestCreateAndComment:
    def test_create_issue_posts_json_with_list_labels(self):
        client, calls = make_client(status=201,
                                    payload={"number": 7, "html_url": "u7"})
        out = client.create_issue("t", "b", ["agent-feedback", "bug"])
        assert out == {"iid": 7, "web_url": "u7"}
        call = calls[0]
        assert call["method"] == "POST"
        assert call["url"] == f"{API}/issues"
        assert call["headers"]["Content-Type"] == "application/json"
        assert call["body"] == {"title": "t", "body": "b",
                                "labels": ["agent-feedback", "bug"]}

    def test_add_comment_posts_to_issue_comments(self):
        client, calls = make_client(status=201, payload={"body": "x"})
        client.add_comment(7, "+1")
        assert calls[0]["url"] == f"{API}/issues/7/comments"
        assert calls[0]["body"] == {"body": "+1"}


class TestErrors:
    @pytest.mark.parametrize("status,payload,kind", [
        (401, {"message": "Bad credentials"}, "auth"),
        (403, {"message": "Resource not accessible by integration"}, "forbidden"),
        (403, {"message": "API rate limit exceeded for 1.2.3.4"}, "rate_limited"),
        (404, {"message": "Not Found"}, "not_found"),
        (422, {"message": "Validation Failed",
               "errors": [{"resource": "Issue", "field": "labels",
                           "code": "invalid"}]}, "bad_request"),
        (429, {"message": "You have exceeded a secondary rate limit"}, "rate_limited"),
        (500, {"message": "boom"}, "server"),
        (418, {"message": "teapot"}, "unknown"),
    ])
    def test_status_kinds(self, status, payload, kind):
        client, _ = make_client(status=status, payload=payload)
        with pytest.raises(FeedbackAPIError) as exc:
            client.create_issue("t", "b", [])
        assert exc.value.kind == kind
        assert exc.value.status == status

    def test_validation_error_message_includes_details(self):
        client, _ = make_client(status=422, payload={
            "message": "Validation Failed",
            "errors": [{"resource": "Issue", "field": "labels",
                        "code": "invalid"}]})
        with pytest.raises(FeedbackAPIError) as exc:
            client.create_issue("t", "b", ["x"])
        assert "labels" in exc.value.message

    def test_non_dict_payload_falls_back_to_http_status(self):
        client, _ = make_client(status=502, payload="<html>bad gateway</html>")
        with pytest.raises(FeedbackAPIError) as exc:
            client.create_issue("t", "b", [])
        assert exc.value.message == "HTTP 502"


class TestRepoShape:
    @pytest.mark.parametrize("repo", ["", "owner", "a/b/c", "/repo", "owner/"])
    def test_malformed_repo_rejected(self, repo):
        with pytest.raises(ValueError):
            GitHubClient(repo, "tok")
