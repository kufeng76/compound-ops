"""The db-ops guide must stay runnable — doc-rot guard.

Mirrors test_ibmc_provision_doc.py: extracts ```bash fenced blocks from
docs/db-ops-zh.md and executes the runnable ones (blocks carrying a skip
marker are skipped) inside a scratch dir; extracts the yaml blocks marked
`# complete example` (exactly two — one per engine) and asserts each passes
manifest validation.
"""
import re
import subprocess
from pathlib import Path

from conftest import doc_test_env

from compoundops.manifest.loader import load_manifest

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "db-ops-zh.md"
SKIP_MARKERS = ("pip install", "git+", "clone", "skill-install", "# skip-in-doc-test")


def bash_blocks() -> list[str]:
    blocks = re.findall(r"```bash\n(.*?)```", DOC.read_text(encoding="utf-8"), flags=re.S)
    kept = [b for b in blocks if not any(m in b for m in SKIP_MARKERS)]
    assert kept, "no runnable blocks found — doc/test convention drifted"
    return kept


def example_manifests() -> list[str]:
    blocks = re.findall(r"```yaml\n(.*?)```", DOC.read_text(encoding="utf-8"), flags=re.S)
    examples = [b for b in blocks if b.lstrip().startswith("# complete example")]
    assert len(examples) == 2, (
        "expected exactly two '# complete example' yaml blocks (mysql + postgres)"
        " — doc/test convention drifted")
    return examples


def test_guide_commands_run_clean(tmp_path):
    work = tmp_path / "db-guide"
    work.mkdir()
    script = "set -e\n" + "\n".join(bash_blocks())
    env = doc_test_env(REPO, tmp_path)
    result = subprocess.run(["/bin/sh", "-c", script], cwd=work, env=env,
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


def test_guide_example_manifests_validate(tmp_path):
    for i, block in enumerate(example_manifests()):
        case = tmp_path / f"case{i}"
        ops = case / ".ops"
        ops.mkdir(parents=True)
        (ops / "project-ops.yaml").write_text(block, encoding="utf-8")
        load_manifest(case)  # raises if the guide's example is invalid
