"""Demo C in a disposable file-only project. No caller-supplied commands or paths."""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading

import yaml

_SERVICES = ("api", "frontend", "vector-search")
_CHECK = "test -f state/cann-env"
_DEPLOY = """set -eu
echo deploy >> logs/deploy.log
: > state/api
: > state/frontend
if ! test -f state/cann-env; then
    echo 'libascendcl.so not found' >> logs/vector-search.log
    exit 1
fi
: > state/vector-search
"""


def _fixture(root: Path) -> None:
    if any(root.iterdir()):
        raise RuntimeError("expected an empty demo directory")
    for name in (".ops", "logs", "state", "home", "bin"):
        (root / name).mkdir()
    # Only expose these tools to LocalExecutor. Git, host fact probes and any
    # caller-supplied launchers are unavailable on this private PATH.
    (root / "bin/sh").symlink_to("/bin/sh")
    (root / "bin/tail").symlink_to("/usr/bin/tail")
    (root / "deploy.sh").write_text(_DEPLOY, encoding="utf-8")
    (root / "logs/deploy.log").touch()
    services = {name: {"type": "process", "health": {
        "type": "command", "command": f"test -f state/{name}"}} for name in _SERVICES}
    services["vector-search"]["logs"] = {"paths": ["logs/vector-search.log"]}
    manifest = {
        "project": {"name": "image-search"},
        "environments": {"test": {"type": "local"}, "dev": {"type": "local"}},
        "services": services,
        # The simulated test machine has no host disk probe.
        "resources": {"disk": [{"path": ".", "environments": ["dev"]}]},
        "deploy": {"command": "sh deploy.sh"},
    }
    (root / ".ops/project-ops.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")


def _cli(root: Path, *args: str) -> tuple[int, dict]:
    # Use the already selected package and dependency, including in a source
    # checkout. No site startup, PYTHONPATH, user site or cwd imports.
    bootstrap = ("import sys; sys.path[:0] = sys.argv[1:3]; "
                 "from compoundops.cli.main import main; sys.exit(main(sys.argv[3:]))")
    env = {"HOME": str(root / "home"), "PATH": "bin", "TMPDIR": str(root),
           "COMPOUNDOPS_HOME": str(root / "home/.compoundops")}
    # Ambient project configuration stays out. An explicit policy still binds.
    policy = os.environ.get("COMPOUNDOPS_SAFETY_BASELINE", "").strip()
    if policy:
        env["COMPOUNDOPS_SAFETY_BASELINE"] = str(Path(policy).absolute())
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", bootstrap,
         str(Path(__file__).resolve().parents[1]), str(Path(yaml.__file__).resolve().parents[1]),
         *args, "--json"],
        cwd=root, env=env,
        capture_output=True, encoding="utf-8", timeout=30, stdin=subprocess.DEVNULL)
    return proc.returncode, json.loads(proc.stdout)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _deploy(root: Path, expected_exit: int, expected_calls: int) -> dict:
    log = root / "logs/deploy.log"
    before = len(log.read_bytes().splitlines())
    code, result = _cli(root, "deploy", "--env", "test", "--mode", "apply")
    after = len(log.read_bytes().splitlines())
    print(f"  deploy exit={code}  script calls {before} -> {after} (delta={after-before})")
    _require(code == expected_exit and after - before == expected_calls,
             "unexpected deploy outcome or script count")
    data = result["data"]
    if code == 0:
        health = data["health"]
        ready = {s["name"] for s in health["services"] if s["status"] == "READY"
                 and any(c["status"] == "PASS" and c["command"] == f"test -f state/{s['name']}"
                         for c in s["checks"])}
        _require(data["deploy"]["executed"] and health["overall"] == "READY"
                 and ready == set(_SERVICES), "incomplete post-deploy verification")
        print(f"  verified {health['overall']} ({len(ready)} services)")
    return result


def _simulate(root: Path) -> None:
    _fixture(root)
    runtime = root / "state/cann-env"
    print("1. Isolated simulation: deploy without the CANN runtime")
    first = _deploy(root, 1, 1)
    _require(first["data"]["deploy"] == {"executed": True, "exit_code": 1},
             "missing initial deployment failure")
    code, diagnosis = _cli(root, "diagnose", "--env", "test", "--symptom",
                           "vector-search failed to start")
    services = {s["name"]: s for s in diagnosis["data"]["services"]}
    states = [services[name]["status"] for name in _SERVICES]
    log = services["vector-search"]["logs"][0]
    _require(code == 1 and states == ["READY", "READY", "FAILED"]
             and log["available"] and "libascendcl.so not found" in log["tail"],
             "missing partial start or runtime evidence")
    print("  " + " ".join(f"{name}={services[name]['status']}" for name in _SERVICES))
    print(f"  diagnose: {log['tail'].strip()}")

    print("2. Restore, verify and learn from the diagnosis")
    runtime.touch()
    _deploy(root, 0, 1)
    source = Path(diagnosis["run"]).name
    code, lesson = _cli(root, "learn", "--run", source)
    draft = lesson["data"]
    _require(code == 0 and draft["status"] == "candidate" and draft["source_run"] == source,
             "expected a candidate linked to the diagnosis")
    exp = draft["id"]
    print(f"  {exp} {draft['status']} from {source} (advisory only)")
    print("  Isolated demo only: simulated human review, no production approval")
    path = root / ".ops/knowledge/experiences" / f"{exp}.md"
    _, header, body = path.read_text(encoding="utf-8").split("---", 2)
    fields = yaml.safe_load(header)
    fields.update(root_cause="Missing CANN runtime", severity="high",
                  preflight_checks=[{"check": _CHECK, "note": "CANN runtime required"}])
    path.write_text("---\n" + yaml.safe_dump(fields, sort_keys=False) + "---" + body,
                    encoding="utf-8")
    code, review = _cli(root, "experience", "verify", exp)
    _require(code == 0 and review["data"]["status"] == "verified", "review failed")
    print(f"  {exp} {review['data']['status']} severity={fields['severity']} check={_CHECK}")

    print("3. Same missing runtime after review")
    runtime.unlink()
    blocked = _deploy(root, 2, 0)
    data = blocked["data"]
    check, = data["preflight"]
    _require(blocked["status"] == "blocked" and exp in data["blocked"]
             and check["experience"] == exp and check["check"] == _CHECK
             and check["status"] == "FAIL" and check["exit_code"] == 1,
             "expected the reviewed check to block execution")
    print(f"  {check['experience']} preflight {check['status']} -> {blocked['status']}")

    print("4. Repair and deploy again")
    runtime.touch()
    # The first repair already left three healthy markers. Require the final
    # invocation to recreate every one before the workflow probes them.
    for service in _SERVICES:
        (root / "state" / service).unlink(missing_ok=True)
    final = _deploy(root, 0, 1)
    passed, = final["data"]["preflight"]
    _require(passed["experience"] == exp and passed["check"] == _CHECK
             and passed["status"] == "PASS", "missing successful repeat check")


def _interrupt(signum, frame):
    # Unwind the temporary directory on a normal POSIX termination request.
    raise KeyboardInterrupt


def run() -> int:
    if os.name != "posix":
        print("Demo C needs POSIX sh and tail. See the PowerShell quickstart.", file=sys.stderr)
        return 3
    handle_term = (threading.current_thread() is threading.main_thread()
                   and signal.getsignal(signal.SIGTERM) == signal.SIG_DFL)
    try:
        if handle_term:
            signal.signal(signal.SIGTERM, _interrupt)
        with tempfile.TemporaryDirectory(prefix="compoundops-demo-") as directory:
            _simulate(Path(directory).resolve())
    except (KeyboardInterrupt, OSError, subprocess.SubprocessError, KeyError, IndexError,
            TypeError, ValueError, RuntimeError, yaml.YAMLError) as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print(f"Demo incomplete ({reason})", file=sys.stderr)
        return 1
    finally:
        if handle_term:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
    print("Demo C complete")
    return 0
