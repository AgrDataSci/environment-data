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
zenodo = read(".zenodo.json")
assert zenodo["version"] == citation, "the version differs between .zenodo.json and CITATION.cff"
licence = re.search(r"^license: (.+)$", (ROOT / "CITATION.cff").read_text(), re.MULTILINE)[1]
assert zenodo["license"] == licence == claude["license"], "the licence differs between .zenodo.json, CITATION.cff and the plugin"
assert claude["description"] == openai["description"], "the plugin manifests describe the plugin differently"
servers = [read(path)["mcpServers"]["environment-data"]["url"] for path in (".mcp.json", "mcp.json")]
assert servers[0] == servers[1], "the MCP files point to different servers"
# Users copy the connector address from the docs, so every address there must be the one in mcp.json.
docs = ["README.md", "AGENTS.md", "SKILL.md", "mcp/README.md", *(str(p.relative_to(ROOT)) for p in ROOT.glob("skills/*/SKILL.md"))]
for doc in docs:
    for found in re.findall(r"https://[\w.-]+\.run\.app/mcp", (ROOT / doc).read_text()):
        assert found == servers[0], f"{doc} gives the connector address {found}, not the one in mcp.json"
for doc in ("README.md", "AGENTS.md", "mcp/README.md"):
    assert servers[0] in (ROOT / doc).read_text(), f"{doc} does not give the connector address"
print("plugin files agree")
