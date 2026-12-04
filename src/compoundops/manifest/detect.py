"""Deterministic project-kind detection for `compoundops init --detect`."""

from __future__ import annotations

from pathlib import Path

COMPOSE_FILES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
SCRIPT_MARKERS = ("test.sh", "deploy.sh")
APP_MARKERS = ("nginx.conf", "package.json", "pyproject.toml", "go.mod", "Cargo.toml")


def detect_template(project_dir: Path) -> str:
    """Suggest a scaffold template from on-disk signals (a hint, not a verdict)."""
    for name in COMPOSE_FILES:
        if (project_dir / name).is_file():
            return "compose"
    scripts = project_dir / "scripts"
    if scripts.is_dir() and any((scripts / m).is_file() for m in SCRIPT_MARKERS):
        return "scripts"
    if any((project_dir / m).is_file() for m in APP_MARKERS):
        return "web-service"
    return "default"
