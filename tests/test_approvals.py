"""Approval chain: plan digest + per-checkout ledger +
TTY-gated human approval; the agent cannot pass a protected-apply gate
silently."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from compoundops.run.approvals import (
    ApprovalLedger, ledger_path, plan_digest, verify_for_apply,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _entry(digest="d1", env="prod", task="deploy", actor="alice",
           minutes_left=30, consumed=False):
    return {
        "digest": digest, "env": env, "task": task, "actor": actor,
        "at": _now().isoformat(timespec="seconds"),
        "expires_at": (_now() + timedelta(minutes=minutes_left))
        .isoformat(timespec="seconds"),
        "consumed": consumed, "via": "tty",
    }


class TestPlanDigest:
    def test_stable_and_component_sensitive(self):
        a = plan_digest("proj", "prod", "deploy", "sh deploy.sh")
        assert a == plan_digest("proj", "prod", "deploy", "sh deploy.sh")
        assert a != plan_digest("proj", "prod", "deploy", "sh deploy2.sh")
        assert a != plan_digest("proj", "test", "deploy", "sh deploy.sh")
        assert a != plan_digest("other", "prod", "deploy", "sh deploy.sh")
        assert len(a) == 16


class TestLedger:
    def test_append_and_find_valid(self, tmp_path):
        ledger = ApprovalLedger(tmp_path / ".ops" / "approvals" / "ledger.jsonl")
        ledger.append(_entry())
        hits = ledger.find_valid("d1", "prod", "deploy", now=_now())
        assert [e["actor"] for e in hits] == ["alice"]

    def test_expired_and_consumed_skipped(self, tmp_path):
        ledger = ApprovalLedger(tmp_path / ".ops" / "approvals" / "ledger.jsonl")
        ledger.append(_entry(minutes_left=-1))
        ledger.append(_entry(digest="d2", consumed=True))
        ledger.append(_entry(digest="d3"))
        hits = ledger.find_valid("d1", "prod", "deploy", now=_now())
        hits += ledger.find_valid("d2", "prod", "deploy", now=_now())
        assert hits == []
        assert ledger.find_valid("d3", "prod", "deploy", now=_now())

    def test_env_task_digest_must_match(self, tmp_path):
        ledger = ApprovalLedger(tmp_path / ".ops" / "approvals" / "ledger.jsonl")
        ledger.append(_entry())
        assert ledger.find_valid("d1", "test", "deploy", now=_now()) == []
        assert ledger.find_valid("d1", "prod", "rollback", now=_now()) == []

    def test_consume_marks_entries(self, tmp_path):
        path = tmp_path / ".ops" / "approvals" / "ledger.jsonl"
        ledger = ApprovalLedger(path)
        ledger.append(_entry())
        hits = ledger.find_valid("d1", "prod", "deploy", now=_now())
        ledger.consume(hits)
        assert ledger.find_valid("d1", "prod", "deploy", now=_now()) == []
        rows = [json.loads(l) for l in path.read_text().splitlines()]
        assert rows[0]["consumed"] is True  # append-only audit kept


class TestVerifyForApply:
    def test_single_person_ok(self, tmp_path):
        path = tmp_path / ".ops" / "approvals" / "ledger.jsonl"
        ApprovalLedger(path).append(_entry())
        ok, msg, entries = verify_for_apply(
            path, digest="d1", env="prod", task="deploy", now=_now())
        assert ok and entries[0]["actor"] == "alice"
        assert "alice" not in msg  # msg used for failure text only

    def test_missing_entry_blocks_with_human_command(self, tmp_path):
        path = tmp_path / ".ops" / "approvals" / "ledger.jsonl"
        ok, msg, entries = verify_for_apply(
            path, digest="d1", env="prod", task="deploy", now=_now())
        assert not ok and entries == []
        assert "compoundops approve --env prod --task deploy --digest d1" in msg

    def test_two_person_needs_distinct_actors(self, tmp_path):
        path = tmp_path / ".ops" / "approvals" / "ledger.jsonl"
        ledger = ApprovalLedger(path)
        ledger.append(_entry(actor="alice"))
        ledger.append(_entry(actor="alice"))  # same actor twice: not enough
        ok, msg, _ = verify_for_apply(
            path, digest="d1", env="prod", task="deploy", now=_now(),
            two_person=True)
        assert not ok and "distinct" in msg
        ledger.append(_entry(actor="bob"))
        ok, msg, entries = verify_for_apply(
            path, digest="d1", env="prod", task="deploy", now=_now(),
            two_person=True)
        assert ok and len(entries) == 2


class TestApproveCommand:
    """TTY-gated: the confirmation must be typed by a human at a terminal —
    the agent's non-interactive stdin can never satisfy it."""

    def _run(self, tmp_path, monkeypatch, isatty, typed):
        import io
        import compoundops.cli.main as cli

        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(
            typed.encode())) if typed else io.TextIOWrapper(io.BytesIO()))
        monkeypatch.setattr("sys.stdin.isatty", lambda: isatty)
        return cli.main(["approve", "--env", "prod", "--task", "deploy",
                         "--digest", "abcdef0123456789",
                         "--project-dir", str(tmp_path)])

    def test_non_tty_refused(self, tmp_path, monkeypatch):
        code = self._run(tmp_path, monkeypatch, isatty=False, typed="d1")
        assert code == 2
        assert not ledger_path(tmp_path).exists()

    def test_tty_wrong_confirmation_refused(self, tmp_path, monkeypatch,
                                            capsys):
        monkeypatch.setenv("COMPOUNDOPS_ACTOR", "reviewer")
        code = self._run(tmp_path, monkeypatch, isatty=True, typed="nope")
        assert code == 1
        assert not ledger_path(tmp_path).exists()

    def test_tty_correct_tail_writes_ledger(self, tmp_path, monkeypatch):
        monkeypatch.setenv("COMPOUNDOPS_ACTOR", "reviewer")
        code = self._run(tmp_path, monkeypatch, isatty=True,
                          typed="6789")
        assert code == 0
        # digest "d1": tail is "d1" — typed confirmation must be the tail
        rows = [json.loads(l) for l in
                ledger_path(tmp_path).read_text().splitlines()]
        assert rows[0]["digest"] == "abcdef0123456789"
        assert rows[0]["env"] == "prod"
        assert rows[0]["task"] == "deploy" and rows[0]["consumed"] is False
        assert rows[0]["via"] == "tty"


class TestWorkflowGate:
    """deploy/rollback/run protected applies consume a ledger approval bound
    to the plan digest."""

    DIGEST_ARGS = ("demo-app", "prod", "deploy", "./scripts/deploy.sh")

    def _seed(self, root, *, digest, actors=("alice",), minutes_left=30):
        from compoundops.run.approvals import ApprovalLedger
        ledger = ApprovalLedger(ledger_path(root))
        for actor in actors:
            ledger.append(_entry(digest=digest, env="prod", task="deploy",
                                 actor=actor, minutes_left=minutes_left))

    def test_plan_mode_shows_digest(self, tmp_project):
        from compoundops.workflow.deploy import run as run_deploy
        from test_workflows import make_ctx
        from compoundops.safety.policy import SafetyMode
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.plan,
                       env_name="prod")
        result = run_deploy(ctx)
        assert f"approval digest: {plan_digest(*self.DIGEST_ARGS)}" \
            in result.human_text()

    def test_protected_apply_without_ledger_blocked_with_command(
            self, tmp_project):
        from compoundops.workflow.deploy import run as run_deploy
        from test_workflows import make_ctx
        from compoundops.safety.policy import SafetyMode
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply,
                       env_name="prod", approve=True)
        result = run_deploy(ctx)
        assert result.exit_code == 2
        d = plan_digest(*self.DIGEST_ARGS)
        assert f"compoundops approve --env prod --task deploy --digest {d}" \
            in result.human_text()

    def test_ledger_entry_unlocks_records_and_consumes(self, tmp_project):
        import yaml as _yaml
        from compoundops.workflow.deploy import run as run_deploy
        from test_workflows import make_ctx
        from compoundops.safety.policy import SafetyMode
        d = plan_digest(*self.DIGEST_ARGS)
        self._seed(tmp_project, digest=d)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply,
                       env_name="prod", approve=True)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        data = _yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert data["approvals"][0]["actor"] == "alice"
        assert data["approvals"][0]["digest"] == d
        # single use: a second identical apply is blocked again
        ctx2 = make_ctx(tmp_project, "deploy", SafetyMode.apply,
                        env_name="prod", approve=True)
        result2 = run_deploy(ctx2)
        assert result2.exit_code == 2

    def test_two_person_needs_two_actors(self, tmp_project):
        import conftest
        from compoundops.manifest.loader import load_manifest
        from compoundops.safety.policy import SafetyMode
        from compoundops.workflow.deploy import run as run_deploy
        from test_workflows import make_ctx
        ops = tmp_project / ".ops"
        (ops / "project-ops.yaml").write_text(
            conftest.VALID_MANIFEST.replace(
                "    type: ssh\n    host: prod-host",
                "    type: ssh\n    host: prod-host\n"
                "    two_person_approval: true"))
        d = plan_digest(*self.DIGEST_ARGS)
        self._seed(tmp_project, digest=d, actors=("alice",))
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply,
                       env_name="prod", approve=True)
        assert run_deploy(ctx).exit_code == 2  # one person is not enough
        self._seed(tmp_project, digest=d, actors=("bob",))
        ctx2 = make_ctx(tmp_project, "deploy", SafetyMode.apply,
                        env_name="prod", approve=True)
        assert run_deploy(ctx2).exit_code == 0

    def test_rollback_and_run_gates_give_command_too(self, tmp_project):
        from compoundops.safety.policy import SafetyMode
        from compoundops.workflow.rollback import run as run_rollback
        from compoundops.workflow.run_task import run as run_task
        from test_workflows import make_ctx
        rb = make_ctx(tmp_project, "rollback", SafetyMode.apply,
                      env_name="prod", approve=True)
        result = run_rollback(rb)
        assert result.exit_code == 2
        assert "compoundops approve --env prod --task rollback" \
            in result.human_text()
        ops = tmp_project / ".ops"
        (ops / "project-ops.yaml").write_text(
            (ops / "project-ops.yaml").read_text()
            + "\ntasks:\n  migrate: {command: sh scripts/migrate.sh}\n")
        rt = make_ctx(tmp_project, "migrate", SafetyMode.apply,
                      env_name="prod", approve=True)
        result_t = run_task(rt)
        assert result_t.exit_code == 2
        assert "compoundops approve --env prod --task migrate" \
            in result_t.human_text()


def test_two_person_consumes_the_two_distinct_approvals(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    for actor in ("alice", "alice", "bob"):
        ledger.append(_entry(actor=actor))
    args = dict(digest="d1", env="prod", task="deploy", now=_now(), two_person=True)
    ok, _, selected = verify_for_apply(ledger.path, **args)
    assert ok and [row["actor"] for row in selected] == ["alice", "bob"]
    ledger.consume(selected)
    ledger.append(_entry(actor="alice"))
    assert not verify_for_apply(ledger.path, **args)[0]


@pytest.mark.parametrize("change", [{"actor": " "}, {"actor": None}, {"via": "demo"},
                                   {"at": "bad"}, {"consumed": None}])
def test_malformed_ledger_entry_is_not_an_approval(tmp_path, change):
    path = ledger_path(tmp_path)
    ApprovalLedger(path).append({**_entry(), **change})
    assert not verify_for_apply(path, digest="d1", env="prod", task="deploy", now=_now())[0]


@pytest.mark.parametrize("bad_actor", ["unknown", " alice "])
def test_unidentified_or_whitespace_variant_is_not_a_second_approver(tmp_path, bad_actor):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    for actor in ("alice", bad_actor):
        ledger.append(_entry(actor=actor))
    ok, _, _ = verify_for_apply(ledger.path, digest="d1", env="prod", task="deploy",
                                now=_now(), two_person=True)
    assert not ok


def test_malformed_row_cannot_break_consumption_of_valid_approval(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    ledger.append(_entry(actor=[]))
    ledger.append(_entry())
    args = dict(digest="d1", env="prod", task="deploy", now=_now())
    ok, _, entries = verify_for_apply(ledger.path, **args)
    assert ok
    ledger.consume(entries)
    assert not verify_for_apply(ledger.path, **args)[0]


def test_approval_cannot_exceed_interactive_ttl_limit(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    ledger.append(_entry(minutes_left=1441))
    assert not verify_for_apply(ledger.path, digest="d1", env="prod", task="deploy", now=_now())[0]


@pytest.mark.parametrize("actor", ["unknown", " UNKNOWN "])
def test_anonymous_actor_cannot_authorize_even_single_review(tmp_path, actor):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    ledger.append(_entry(actor=actor))
    assert not verify_for_apply(ledger.path, digest="d1", env="prod", task="deploy", now=_now())[0]


def test_approval_uses_windows_username_when_user_absent(tmp_path, monkeypatch):
    monkeypatch.delenv("USER", raising=False)
    monkeypatch.delenv("COMPOUNDOPS_ACTOR", raising=False)
    monkeypatch.setenv("USERNAME", "operator")
    assert TestApproveCommand()._run(tmp_path, monkeypatch, True, "6789") == 0
    assert json.loads(ledger_path(tmp_path).read_text())["actor"] == "operator"


def test_approval_refuses_missing_identity(tmp_path, monkeypatch):
    for key in ("USER", "USERNAME", "COMPOUNDOPS_ACTOR"):
        monkeypatch.delenv(key, raising=False)
    assert TestApproveCommand()._run(tmp_path, monkeypatch, True, "6789") == 2
    assert not ledger_path(tmp_path).exists()


@pytest.mark.parametrize("failure", ["consumed", "removed", "unwritable"])
def test_approval_must_be_consumed_before_execution(tmp_project, monkeypatch, failure):
    from compoundops.executor.fake import FakeExecutor
    from compoundops.safety.policy import SafetyMode
    from compoundops.workflow.deploy import run
    from test_workflows import make_ctx

    path = ledger_path(tmp_project)
    row = _entry(digest=plan_digest(*TestWorkflowGate.DIGEST_ARGS))
    ledger = ApprovalLedger(path)
    ledger.append(row)
    original = ApprovalLedger.consume

    def changed(self, entries):
        if failure == "consumed":
            path.write_text(json.dumps({**row, "consumed": True}) + "\n")
        elif failure == "removed":
            path.unlink()
        else:
            raise PermissionError("test write refused")
        return original(self, entries)

    monkeypatch.setattr(ApprovalLedger, "consume", changed)
    executor = FakeExecutor()
    ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=executor,
                   env_name="prod", approve=True)
    assert run(ctx).exit_code == 2
    assert not any("deploy.sh" in call.command for call in executor.calls)
    assert not (ctx.recorder.run_dir.parent / "run.lock").exists()


def test_two_person_stale_second_record_preserves_first(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    one, two = _entry(), _entry(actor="bob")
    ledger.append(one)
    before = ledger.path.read_bytes()
    assert ledger.consume([one, two]) is False
    assert ledger.path.read_bytes() == before


def test_ledger_consumption_preserves_file_on_replace_error(tmp_path, monkeypatch):
    import os
    ledger = ApprovalLedger(ledger_path(tmp_path))
    entry = _entry()
    ledger.append(entry)
    before = ledger.path.read_bytes()

    def fail(*args):
        raise OSError("disk error")
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        ledger.consume([entry])
    assert ledger.path.read_bytes() == before


def test_an_approval_cannot_be_consumed_twice(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    entry = _entry()
    ledger.append(entry)
    assert ledger.consume([entry]) is True
    assert ledger.consume([entry]) is False


def test_ledger_writes_do_not_overlap(tmp_path):
    from compoundops.run.recorder import RunLockBlocked, exclusive_guard
    ledger = ApprovalLedger(ledger_path(tmp_path))
    entry = _entry()
    ledger.append(entry)
    before = ledger.path.read_bytes()
    with exclusive_guard(ledger.path.parent / ".ledger.guard"):
        with pytest.raises(RunLockBlocked):
            ledger.append(_entry(actor="bob"))
        with pytest.raises(RunLockBlocked):
            ledger.consume([entry])
    assert ledger.path.read_bytes() == before
    assert ledger.consume([entry])


def test_approval_rejects_truncated_digest(tmp_path, monkeypatch):
    import io
    from compoundops.cli.main import main
    monkeypatch.setattr("sys.stdin", io.StringIO("6789\n"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    assert main(["approve", "--env", "prod", "--task", "deploy",
                 "--digest", "6789", "--project-dir", str(tmp_path)]) == 3
    assert not ledger_path(tmp_path).exists()


def test_consumption_retains_unrelated_audit_lines(tmp_path):
    ledger = ApprovalLedger(ledger_path(tmp_path))
    entry = _entry()
    ledger.append(entry)
    with ledger.path.open("a", encoding="utf-8") as stream:
        stream.write("damaged record\n")
    assert ledger.consume([entry])
    assert "damaged record" in ledger.path.read_text()
