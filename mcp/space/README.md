---
title: maniva environment data (MCP)
emoji: 🌦️
colorFrom: green
colorTo: blue
sdk: gradio
sdk_version: 6.32.0
python_version: "3.12"
app_file: app.py
pinned: false
short_description: Weather, elevation and soil for points, as an MCP server
---

# maniva environment data, as an MCP server

Daily weather, surface elevation and soil properties for points such as farms and trial sites, served over the Model Context Protocol. The server reads the data stores, so an AI assistant whose own network blocks them can still answer.

Add the endpoint as a connector in your assistant:

```
https://<owner>-<space>.hf.space/mcp
```

The code, the sources and what to cite are in [AgrDataSci/environment-data](https://github.com/AgrDataSci/environment-data). This space holds `mcp/server.py`, `scripts/` and `skills/` of that repository, with `app.py`, `requirements.txt` and this file from its `mcp/space/`.

It uses no GPU. It runs on ZeroGPU hardware, where `app.py` marks one unused function as using the GPU so that the space starts; CPU hardware works too.

Settings, as variables and secrets of the space: `CDSAPI_KEY` turns on the AgERA5 variables, `MCP_PATH` moves the endpoint to a path of your choice, and `MAX_POINTS`, `MAX_VALUES` and `MAX_POINT_DAYS` bound what one call may ask for. `MAX_READS` (2) is how many store reads run at once; raise it only on a host with more memory. A table too large for a message is saved on the space for 30 minutes and linked from the answer.
