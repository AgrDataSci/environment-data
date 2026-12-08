"""The plugin's files for Claude and for OpenAI (ChatGPT, Codex) must agree. Each app reads only its own, so one left
behind when the version or the server's address changes would go unnoticed.

    python3 tests/test_plugin.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def read(path: str) -> dict:
    return json.loads((ROOT / path).read_text())


claude, openai = read(".claude-plugin/plugin.json"), read("plugin.json")
citation = re.search(r'^version: "(.+)"$', (ROOT / "CITATION.cff").read_text(), re.MULTILINE)[1]
assert claude["version"] == openai["version"] == citation, "the version differs between the plugin manifests and CITATION.cff"
assert claude["description"] == openai["description"], "the plugin manifests describe the plugin differently"
servers = [read(path)["mcpServers"]["environment-data"]["url"] for path in (".mcp.json", "mcp.json")]
assert servers[0] == servers[1], "the MCP files point to different servers"
print("plugin files agree")
