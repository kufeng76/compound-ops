"""The quickstarts' runnable commands must work — doc-rot guard.

Extracts ```bash fenced blocks from docs/quickstart.md and
docs/quickstart-zh.md (the two must stay in step) and executes the
runnable ones (blocks that install, clone, touch the user's real skill setup,
or carry a `# skip-in-doc-test` marker are skipped) inside a scratch copy of
the repo's example project.

The scratch is hermetic: on a fresh clone the example's `state/` and
`logs/` do not exist (gitignored), and provision alone leaves the
services NOT running — the quickstart's health sample needs them up.
Before the doc script we therefore bootstrap: reset + provision + one
CLI deploy (like demos/run-demo-a.sh). No fault injection — the
quickstart shows no verify sample.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import doc_test_env

REPO = Path(__file__).resolve().parents[1]
DOCS = ["quickstart.md", "quickstart-zh.md"]
SKIP_MARKERS = ("pip install", "git+", "clone", "skill-install", "# skip-in-doc-test")


def runnable_blocks(doc: str) -> list[str]:
    text = (REPO / "docs" / doc).read_text(encoding="utf-8")
    blocks = re.findall(r"```bash\n(.*?)```", text, flags=re.S)
    kept = [b for b in blocks if not any(m in b for m in SKIP_MARKERS)]
    assert kept, "no runnable blocks found — doc/test convention drifted"
    return kept


@pytest.mark.parametrize("doc", DOCS)
def test_quickstart_commands_run_clean(tmp_path, doc):
    work = tmp_path / doc.removesuffix(".md")
    shutil.copytree(REPO / "examples" / "image-search", work / "examples" / "image-search")
    # strip local run history / experiences / simulated state so the demo
    # behaves as on a fresh clone (state/ and logs/ are gitignored)
    for stale in ("runs", "knowledge"):
        shutil.rmtree(work / "examples" / "image-search" / ".ops" / stale, ignore_errors=True)
    for stale in ("state", "logs"):
        shutil.rmtree(work / "examples" / "image-search" / stale, ignore_errors=True)

    env = doc_test_env(REPO, tmp_path)
    # bootstrap the deployed state the quickstart's health sample assumes;
    # run as its own subprocess so the doc script's leading
    # `cd examples/image-search` (from cwd=work) still works
    bootstrap = "\n".join([
        "set -e",
        "cd examples/image-search",
        "sh scripts/reset.sh",
        "sh scripts/provision.sh",
        "$COMPOUNDOPS deploy --env test --mode apply",
    ])
    boot = subprocess.run(["/bin/sh", "-c", bootstrap], cwd=work, env=env,
                          capture_output=True, text=True, timeout=300)
    assert boot.returncode == 0, (
        f"bootstrap failed\nstdout:\n{boot.stdout}\nstderr:\n{boot.stderr}")

    script = "set -e\n" + "\n".join(runnable_blocks(doc))
    result = subprocess.run(["/bin/sh", "-c", script], cwd=work, env=env,
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, (
        f"{doc}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}")
