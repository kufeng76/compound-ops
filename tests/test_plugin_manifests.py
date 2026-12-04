"""The repository is also a Claude Code plugin marketplace.

`.claude-plugin/` at the repo root makes the repo installable as a plugin
(`/plugin marketplace add kufeng76/compound-ops`, then
`/plugin install compound-ops@compound-ops`). These tests keep the two
manifests coherent with what the CLI ships; `claude plugin validate --strict`
in CI checks the schema itself.
"""
import json
from pathlib import Path

import yaml

import compoundops

REPO = Path(__file__).resolve().parents[1]
PLUGIN_DIR = REPO / ".claude-plugin"


def load(name: str) -> dict:
    return json.loads((PLUGIN_DIR / name).read_text(encoding="utf-8"))


def test_plugin_name_matches_the_skill_and_the_cli_version():
    plugin = load("plugin.json")
    assert plugin["name"] == "compound-ops"
    assert plugin["version"] == compoundops.__version__


def test_marketplace_lists_the_root_plugin_under_the_same_name():
    market = load("marketplace.json")
    plugin = load("plugin.json")
    assert market["name"] == "compound-ops"
    assert market["owner"]["name"]
    entries = [p for p in market["plugins"] if p["name"] == plugin["name"]]
    assert len(entries) == 1
    assert entries[0]["source"] == "./"


def test_plugin_skill_directory_holds_the_skill_frontmatter_name():
    plugin = load("plugin.json")
    skill = REPO / "skills" / plugin["name"] / "SKILL.md"
    assert skill.is_file()
    _, frontmatter, _ = skill.read_text(encoding="utf-8").split("---", 2)
    assert yaml.safe_load(frontmatter)["name"] == plugin["name"]
