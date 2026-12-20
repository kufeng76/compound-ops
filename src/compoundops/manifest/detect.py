"""Deterministic project-kind detection for `compoundops init --detect`."""

from __future__ import annotations

from pathlib import Path

COMPOSE_FILES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
SCRIPT_MARKERS = ("test.sh", "deploy.sh")
APP_MARKERS = ("nginx.conf", "package.json", "pyproject.toml", "go.mod", "Cargo.toml")


def detect_template(project_dir: Path) -> str:
    """Suggest a scaffold template from on-disk signals (a hint, not a verdict)."""
    return detect_with_reason(project_dir)[0]


def detect_with_reason(project_dir: Path) -> tuple[str, str]:
    """Keep the order and report the first matching filename. Never parse it."""
    for template, markers in (
        ("compose", COMPOSE_FILES),
        ("scripts", tuple(f"scripts/{m}" for m in SCRIPT_MARKERS)),
        ("web-service", APP_MARKERS),
    ):
        for marker in markers:
            if (project_dir / marker).is_file():
                return template, f"found {marker}"
    return "default", "no matching project markers"
