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


def test_dsh_bundle_ships_the_shared_skill_without_install_hooks():
    package = json.loads((REPO / "package.json").read_text(encoding="utf-8"))
    assert package["name"] == "compound-ops"
    assert package["version"] == compoundops.__version__
    assert package["engines"]["dsh"] == ">=0.2.2-rc.5"
    assert not package.get("private")
    assert not {"scripts", "dependencies", "exports"} & package.keys()
    for lock in ("package-lock.json", "npm-shrinkwrap.json", "bun.lock", "bun.lockb",
                 "pnpm-lock.yaml", "yarn.lock"):
        assert not (REPO / lock).exists()
    patch = REPO / package["dsh"]["bundle"]["patch"]
    [layer] = yaml.safe_load(patch.read_text(encoding="utf-8"))
    [row] = layer["insert"]
    assert row["name"] == "compound-ops/.dsh-plugin/index.mjs"
    assert (REPO / ".dsh-plugin/index.mjs").is_file()
    for lang in ("en", "zh"):
        meta = json.loads((REPO / f"locale/{lang}.json").read_text(encoding="utf-8"))["meta"]
        assert meta["title"] and meta["description"]


def test_dsh_catalog_keeps_both_exclusions():
    skill = REPO / "skills/compound-ops/SKILL.md"
    description = yaml.safe_load(skill.read_text(encoding="utf-8").split("---", 2)[1])["description"]
    assert len(description) <= 500
    assert "NOT for writing application code" in description
    assert "NOT for ad-hoc SSH" in description


def test_dsh_install_examples_pin_this_release():
    for doc in ("README.md", "docs/quickstart.md", "docs/quickstart-zh.md"):
        text = (REPO / doc).read_text(encoding="utf-8")
        assert ("dsh plugin --profile web add github:kufeng76/compound-ops#v"
                + compoundops.__version__) in text
