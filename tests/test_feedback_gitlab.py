"""GitLab client: request construction, parsing, error classification."""

import urllib.request

import pytest

from compoundops.feedback.gitlab import FeedbackAPIError, GitLabClient


def make_client(status=200, payload=None):
    calls = []

    def fake_transport(method, url, headers, body):
        calls.append({"method": method, "url": url,
                      "headers": dict(headers), "body": body})
        return status, payload

    client = GitLabClient("https://git.example/", "tok", "grp/repo",
                          transport=fake_transport)
    return client, calls


class TestSearch:
    def test_filters_to_exact_title_and_encodes_path(self):
        client, calls = make_client(payload=[
            {"iid": 1, "title": "deploy fails on timeout", "web_url": "u1"},
            {"iid": 2, "title": "deploy fails on timeout (longer)", "web_url": "u2"},
        ])
        hits = client.search_open_issues("deploy fails on timeout")
        assert [h["iid"] for h in hits] == [1]
        call = calls[0]
        assert call["method"] == "GET"
        assert call["url"].startswith(
            "https://git.example/api/v4/projects/grp%2Frepo/issues?")
        assert "search=deploy+fails+on+timeout" in call["url"]
        assert "in=title" in call["url"] and "state=opened" in call["url"]
        assert call["headers"]["PRIVATE-TOKEN"] == "tok"
        assert call["body"] is None


class TestCreateAndComment:
    def test_create_issue_posts_json_with_joined_labels(self):
        client, calls = make_client(status=201,
                                    payload={"iid": 7, "web_url": "u7"})
        out = client.create_issue("t", "b", ["agent-feedback", "bug"])
        assert out == {"iid": 7, "web_url": "u7"}
        call = calls[0]
        assert call["method"] == "POST"
        assert call["url"] == (
            "https://git.example/api/v4/projects/grp%2Frepo/issues")
        assert call["headers"]["Content-Type"] == "application/json"
        assert call["body"] == {"title": "t", "description": "b",
                                "labels": "agent-feedback,bug"}

    def test_add_comment_posts_to_notes(self):
        client, calls = make_client(status=201, payload={"body": "x"})
        client.add_comment(7, "+1")
        assert calls[0]["url"].endswith("/issues/7/notes")
        assert calls[0]["body"] == {"body": "+1"}


class TestErrors:
    @pytest.mark.parametrize("status,kind", [
        (401, "auth"), (403, "auth"), (404, "not_found"),
        (400, "bad_request"), (500, "server"), (418, "unknown"),
    ])
    def test_status_kinds(self, status, kind):
        client, _ = make_client(status=status, payload={"message": "boom"})
        with pytest.raises(FeedbackAPIError) as exc:
            client.create_issue("t", "b", [])
        assert exc.value.kind == kind
        assert exc.value.status == status
        assert exc.value.message == "boom"

    def test_dict_message_stringified(self):
        client, _ = make_client(status=400,
                                payload={"message": {"labels": ["nope"]}})
        with pytest.raises(FeedbackAPIError) as exc:
            client.create_issue("t", "b", ["x"])
        assert "nope" in exc.value.message

    def test_urllib_transport_wraps_urlerror(self, monkeypatch):
        from compoundops.feedback import gitlab as gl

        def boom(req, timeout=None):
            raise urllib.request.URLError("no route to host")

        monkeypatch.setattr(urllib.request, "urlopen", boom)
        with pytest.raises(FeedbackAPIError) as exc:
            gl._urllib_transport("GET", "https://x", {}, None)
        assert exc.value.kind == "network"

    def test_read_phase_failure_is_network(self, monkeypatch):
        import http.client
        from compoundops.feedback import gitlab as gl

        class BrokenRead:
            status = 200

            def read(self):
                raise http.client.IncompleteRead(b"partial")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(urllib.request, "urlopen",
                            lambda req, timeout=None: BrokenRead())
        with pytest.raises(FeedbackAPIError) as exc:
            gl._urllib_transport("GET", "https://x", {}, None)
        assert exc.value.kind == "network"

    def test_non_json_2xx_is_network(self, monkeypatch):
        from compoundops.feedback import gitlab as gl

        class HtmlResp:
            status = 200

            def read(self):
                return "<html>流量认证</html>".encode("gbk")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        monkeypatch.setattr(urllib.request, "urlopen",
                            lambda req, timeout=None: HtmlResp())
        with pytest.raises(FeedbackAPIError) as exc:
            gl._urllib_transport("GET", "https://x", {}, None)
        assert exc.value.kind == "network"
