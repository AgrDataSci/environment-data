# MCP server

For an AI assistant whose network blocks the data stores, [`server.py`](server.py) serves the skills over the [Model Context Protocol](https://modelcontextprotocol.io): the server reads the stores and the assistant asks it. In a chat app such as Claude or ChatGPT it is what makes the skills work, because the app's sandbox blocks the stores. On your own computer the skills in [`skills/`](../skills) run without it, and agents use it only when the scripts cannot run ([SKILL.md](../SKILL.md#script-first-server-second)).

## Use the hosted copy

Most people need only this. Add the address below to your assistant as a connector. It needs no account or key. The steps for Claude, ChatGPT and Claude Code are in [Connect the hosted server](../README.md#connect-the-hosted-server).

```
https://environment-data-mcp-120094384910.us-west1.run.app/mcp
```

The rest of this page is for running your own copy.

Its tools are `elevation`, `soil` and `daily_weather` for any points, and `sources`, `source_notes` and `check_network`. Each data tool runs a skill's script as a command, as an agent would, in its own process: the server relies on nothing but the scripts' documented command lines, and returns the same values. Every answer states its source, grid, units and dates, then gives the values as CSV. Soil comes from the 1 km means only, read from the [Zarr copy on Hugging Face](../skills/soilgrids-soil/SKILL.md#regional-reads-at-1-km); for 250 m values and prediction intervals, run the skill's script.

Run these from the root of the repository. The server needs only [`uv`](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python and the packages on first run.

```sh
uv run mcp/server.py          # on this machine, over stdio
uv run mcp/server.py --http   # over HTTP, at http://127.0.0.1:8000/mcp
```

## On your machine

Add it to Claude Code, with the full path to your copy of the repository:

```sh
claude mcp add environment-data -- uv run /path/to/environment-data/mcp/server.py
```

Other clients take the same command, `uv run /path/to/environment-data/mcp/server.py`.

## Hosted

A chat assistant on the web needs a public address.

- **A container.** The [`Dockerfile`](Dockerfile) runs the server on any container host. Build it from the root of the repository, since the image holds the skills too:

  ```sh
  docker build -f mcp/Dockerfile -t environment-data-mcp . && docker run -p 7860:7860 -e PUBLIC_URL=https://my-server.example environment-data-mcp
  ```

- **A Hugging Face space of the Gradio kind.** Upload `mcp/server.py`, `scripts/` and `skills/`, keeping those paths, with the three files of [`space/`](space) at the space's root. Then add `https://<owner>-<space>.hf.space/mcp` as a connector.

## Large tables

A result is a chat message, so it holds at most 3,000 values, rows times columns: about 600 days of three variables for one point. A larger table is saved as a Parquet file and the answer says where it is, with a monthly or whole-period summary, or the first rows, in its place.

- **On your machine** the answer gives the file's path, in the temporary folder.
- **Hosted** it gives a link, `https://<server>/files/<name>.parquet`. The same link ending in `.csv` gives CSV.

A file is deleted after 30 minutes, and the oldest go first once the folder holds 500 MB. One call reads at most 200 points and 1,500,000 point-days (points times days), so a file is at most about 25 MB as Parquet. A read that large takes a few minutes, and some assistants stop waiting before then: ask for it in two or three calls if one times out.

The file holds the ids, dates and values, not the coordinates, and anyone with the link can read it for those 30 minutes. The name is random, so a link cannot be guessed. What the hosted server keeps is in [PRIVACY.md](../PRIVACY.md).

## Settings

The settings are environment variables, listed at the top of [`server.py`](server.py): the limits, the address and the CDS key for AgERA5. For a hosted server:

- **`PUBLIC_URL`** is the address users reach it at, such as `https://my-server.example`, and is what the file links start with. A Hugging Face space sets it by itself.
- **`MCP_PATH`** moves the endpoint. A hosted server answers anyone who knows its address; a path of your own keeps it to those you give it to.
- **Run one copy.** Files are saved on the server's own disk, so a second copy would not hold the files the first one linked to.

## Tests

```sh
uv run tests/test_mcp.py   # offline, the server's tools on synthetic stores
```
