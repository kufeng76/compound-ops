"""Central safety baseline: $COMPOUNDOPS_SAFETY_BASELINE
distributes an org-wide policy — read allowances and unconditional deny
globs. Projects can tighten, never loosen: the deny check precedes all
mode logic and no manifest field reaches it."""

from pathlib import Path

import pytest


def _baseline(tmp_path, body):
    path = tmp_path / "baseline.yaml"
    path.write_text(body)
    return path


class TestBaselineModule:
    def test_off_without_env(self, tmp_path, monkeypatch):
        from compoundops.safety.baseline import load_baseline
        monkeypatch.delenv("COMPOUNDOPS_SAFETY_BASELINE", raising=False)
        assert load_baseline() is None

    def test_loads_and_parses(self, tmp_path, monkeypatch):
        from compoundops.safety.baseline import load_baseline
        path = _baseline(tmp_path, (
            "version: \"2026-10-22-01\"\n"
            "read_only_extra:\n"
            "  - kubectl get pods\n"
            "deny:\n"
            "  - 'mkfs*'\n"
            "  - 'shutdown*'\n"))
        monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", str(path))
        b = load_baseline()
        assert b.version == "2026-10-22-01"
        assert b.read_only_extra == ["kubectl get pods"]
        assert b.deny == ["mkfs*", "shutdown*"]

    def test_broken_file_raises_loud(self, tmp_path, monkeypatch):
        from compoundops.safety.baseline import SafetyBaselineError, load_baseline
        monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE",
                           str(tmp_path / "missing.yaml"))
        with pytest.raises(SafetyBaselineError):
            load_baseline()
        path = _baseline(tmp_path, "version: 1\ndeny: [oops, {a: b}]")
        monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", str(path))
        with pytest.raises(SafetyBaselineError):
            load_baseline()


class TestDenyEnforcement:
    def _guarded(self, mode, deny=("mkfs*",), extra=None, trusted=None):
        from compoundops.executor.fake import FakeExecutor
        from compoundops.executor.guarded import GuardedExecutor
        from compoundops.safety.policy import SafetyMode
        return GuardedExecutor(
            FakeExecutor(), SafetyMode(mode),
            extra_allowed=extra, trusted_commands=trusted,
            deny_patterns=list(deny))

    def test_denied_in_apply_mode_too(self):
        result = self._guarded("apply").run("mkfs.ext4 /dev/sda")
        assert result.status.value == "error"
        assert "org safety baseline" in result.stderr
        assert "mkfs*" in result.stderr

    def test_denied_in_read_mode(self):
        result = self._guarded("read", deny=("shutdown*",)).run(
            "shutdown -h now")
        assert result.status.value == "error"
        assert "org safety baseline" in result.stderr

    def test_manifest_cannot_waive_deny(self):
        # even when the exact command is read-trusted at BOTH levels
        result = self._guarded(
            "apply", deny=["company-status-cli"],
            trusted={"company-status-cli"}).run("company-status-cli")
        assert result.status.value == "error"

    def test_glob_matches_full_command_line(self):
        g = self._guarded("apply", deny=("dd *of=/dev/*",))
        assert g.run("dd if=img.raw of=/dev/sda").status.value == "error"
        assert g.run("dd if=img.raw of=/data/x").status.value == "successful"

    def test_no_deny_patterns_behavior_unchanged(self):
        result = self._guarded("apply", deny=()).run("echo hi")
        assert result.status.value == "successful"


class TestFactoryAndRecorder:
    def test_factory_applies_baseline(self, tmp_path, monkeypatch):
        from compoundops.executor.factory import (
            make_run_executor, make_role_run_executors,
        )
        from compoundops.manifest.loader import load_manifest
        from compoundops.run.recorder import RunRecorder
        from compoundops.safety.policy import SafetyMode
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text(
            "project: {name: p}\nenvironments: {dev: {type: local}}\n"
            "services: {}\nread_only_commands: [bin/status.sh]\n")
        path = _baseline(tmp_path, (
            "version: v-test\nread_only_extra: [kubectl get pods]\n"
            "deny: ['halt*']\n"))
        monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", str(path))
        manifest = load_manifest(tmp_path)
        rec = RunRecorder.create(root=tmp_path, project="p",
                                 environment="dev", task="health",
                                 mode="read")
        ex = make_run_executor(manifest, "dev", SafetyMode.read, rec)
        # local env really executes; what we assert is the GATE outcome:
        # baseline read allowance passes READ (no READ-mode block), deny hits
        probes = ex.run("kubectl get pods")
        assert "READ-mode" not in probes.stderr
        denied = ex.run("halt now")
        assert denied.status.value == "error"
        assert "org safety baseline" in denied.stderr
        # baseline deny reaches role executors too
        ex_map = make_role_run_executors(manifest, "dev", SafetyMode.read,
                                         rec)
        assert ex_map[None].run("halt now").status.value == "error"

    def test_run_yaml_records_baseline_version(self, tmp_path, monkeypatch):
        import yaml as _yaml
        from compoundops.run.recorder import RunRecorder
        path = _baseline(tmp_path, "version: v-9\ndeny: []\n")
        monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", str(path))
        rec = RunRecorder.create(root=tmp_path, project="p",
                                 environment="dev", task="health",
                                 mode="read")
        data = _yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        assert data["safety_baseline"] == "v-9"

    def test_no_baseline_no_field(self, tmp_path, monkeypatch):
        import yaml as _yaml
        from compoundops.run.recorder import RunRecorder
        monkeypatch.delenv("COMPOUNDOPS_SAFETY_BASELINE", raising=False)
        rec = RunRecorder.create(root=tmp_path, project="p",
                                 environment="dev", task="health",
                                 mode="read")
        data = _yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        assert "safety_baseline" not in data or data["safety_baseline"] is None
