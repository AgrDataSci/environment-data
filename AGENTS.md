# Instructions for AI agents

This repository holds skills that fetch weather, elevation and soil data for points such as farms and trial sites. If a user shares it with you, use it as follows.

1. Read `SKILL.md` first. It says which skill answers which need and the rules every skill shares.
2. Open only the skill folder the question needs, under `skills/`. Each `SKILL.md` is self-contained and its `scripts/` file does the fetch.
3. Run scripts with `uv run` (`climate-hazards` runs with `Rscript` and says what to do where R is not available), even when the environment-data MCP server is connected. Do not install anything else without the user's agreement. If a script cannot run, follow "Script first, server second" in `SKILL.md`. Never estimate values or switch source. If the stores are blocked and the server is not connected, tell the user their assistant needs the connector at `https://environment-data-mcp-120094384910.us-west1.run.app/mcp`, with the steps in "Add the connector" in `README.md`.
4. Keep the data's caveats with the data. Say which source, grid and dates a result came from.
5. Never invent a DOI, licence or date. Each skill ends with what to cite.
6. Write maniva and tricot in lowercase, always, including headings, table cells and the start of a sentence. Never write "Maniva" or "Tricot". tricot stands for triadic comparison of technology options. Quote published titles exactly as printed, even where they capitalise tricot or expand it as "triadic comparisons of technologies".
7. Draw every map in the Equal Earth projection (EPSG:8857). Keep coordinates in WGS84 (EPSG:4326) for storage and calculations, and project only to draw. Interactive tile maps stay in Web Mercator. See "Maps" in `SKILL.md`.

This is the environment layer of [maniva](https://github.com/AgrDataSci/maniva), the AgrDataSci open commons for agricultural research. It works on its own and with the tricot layers of maniva.
