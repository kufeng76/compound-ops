"""pyproject version and package __version__ must stay in sync."""
import re
from pathlib import Path

import pytest

import compoundops

REPO = Path(__file__).resolve().parents[1]


def test_version_sync():
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version = "(.+)"$', pyproject, flags=re.M)
    assert m, "pyproject version line missing"
    assert m.group(1) == compoundops.__version__


def test_cli_version_flag(capsys):
    from compoundops.cli.main import main

    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert compoundops.__version__ in capsys.readouterr().out
