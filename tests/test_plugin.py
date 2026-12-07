# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest"]
# ///
"""The plugin manifests for Claude and OpenAI (ChatGPT, Codex) describe the same plugin. Each app reads only its
own, so this catches one left behind when the version or the server's address changes.

    uv run tests/test_plugin.py
"""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def read(path: str) -> dict:
    return json.loads((ROOT / path).read_text())


def test_the_manifests_agree():
    claude, openai = read(".claude-plugin/plugin.json"), read("plugin.json")
    assert claude["name"] == openai["name"] == "environment-data"
    assert claude["version"] == openai["version"]
    assert claude["description"] == openai["description"]
    marketplace = read(".claude-plugin/marketplace.json")["plugins"]
    assert [p["name"] for p in marketplace] == [claude["name"]]


def test_every_app_points_at_the_same_server():
    claude = read(".mcp.json")["mcpServers"]["environment-data"]
    openai = read("mcp.json")["mcpServers"]["environment-data"]
    # each app names the streamable HTTP transport its own way
    assert (claude["type"], openai["type"]) == ("http", "streamable-http")
    assert claude["url"] == openai["url"] and claude["url"].endswith("/mcp")


def test_each_skill_is_named_after_its_folder():
    for skill in (ROOT / "skills").iterdir():
        assert re.search(r"^name: (\S+)$", (skill / "SKILL.md").read_text(), re.M)[1] == skill.name


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
