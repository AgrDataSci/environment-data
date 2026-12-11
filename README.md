<!-- badges: start -->
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25092615.svg)](https://doi.org/10.5281/zenodo.25092615)
[![ProjStatus](https://www.repostatus.org/badges/latest/wip.svg)](https://www.repostatus.org/#wip)
[![Lifecycle](https://img.shields.io/badge/lifecycle-experimental-orange.svg)](https://lifecycle.r-lib.org/articles/stages.html#experimental)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
<!-- badges: end -->

<a href="https://github.com/AgrDataSci/maniva"><img src="docs/maniva-logo.svg" alt="Part of maniva" height="64" align="right"></a>

# Environmental data access for research. AI-ready tools for weather, soil and elevation

> Brayden Youngberg, Kauê de Sousa

Daily weather, elevation and soil properties for points such as farms, trial sites and survey households, as agent skills and the code behind them. Climate indices from climatrends turn the daily weather into dry spells, heat stress, degree-days and more, per season or growth stage. District lookups and future climate are planned. Built for breeders and the Climate Action team who need to know what a site or season is like, with tricot trials or on their own.

This is the environment layer of [maniva](https://github.com/AgrDataSci/maniva), the AgrDataSci open commons for agricultural research. It is built from [template-repo-data-analysis](https://github.com/AgrDataSci/template-repo-data-analysis) and works on its own.

---

## What you need

The skills run small Python scripts that read public data stores. Where your AI assistant runs decides whether it can run them.

| Where you use it | What to add | Why |
|---|---|---|
| Claude, ChatGPT or another assistant in a browser or phone app | The environment-data connector, [below](#connect-the-hosted-server) | The app runs code in a sandbox that blocks the data stores. Without the connector it can only give you a command to run elsewhere |
| Claude Code, Codex or another agent on your own computer | The plugin, or the skills alone ([Install](#install)) | The scripts run on your machine and read the stores directly. The connector is a backup |
| No AI assistant | [`uv`](https://docs.astral.sh/uv/getting-started/installation/) | You run the scripts yourself ([Install](#install)) |

In a chat app, add the skills as well if the app takes them. The connector fetches the data and the skills tell the assistant how to read and report it.

### Connect the hosted server

The address is

```
https://environment-data-mcp-120094384910.us-west1.run.app/mcp
```

It needs no account or key.

- **Claude**, on Free, Pro and Max plans. Open Customize > Connectors, choose Add custom connector, paste the address and click Add. Free plans allow one custom connector. On Team and Enterprise plans an Owner adds it once under Organization settings > Connectors, then each member connects it from their own list ([Anthropic's guide](https://support.claude.com/en/articles/11175166)).
- **ChatGPT.** Turn on developer mode under Settings > Apps > Advanced settings, then create an app with the address. On Business, Enterprise and Edu workspaces an admin enables developer mode first. Which plans have it changes, so check [OpenAI's guide](https://help.openai.com/en/articles/12584461).
- **Claude Code.** `/plugin install` adds it for you ([Install](#install)), or run `claude mcp add --transport http environment-data <address>`.

Switch the connector on in the chat where you ask for data. The server receives the ids and coordinates of your points and keeps none of them ([PRIVACY.md](PRIVACY.md)). Use plain ids, and displaced coordinates where locations are sensitive.

---

## Sources

| Source | What | Resolution | Access |
|---|---|---|---|
| CHIRPS v3 | Daily rainfall, 1981 onward; latest date depends on store, 60°S to 60°N | 0.05° | public, no key |
| CHIRTS-ERA5 | Daily Tmax and Tmin, 1981 onward; latest date depends on store, 60°S to 70°N | 0.05° | public, no key |
| AgERA5 | Daily temperature, rainfall, radiation, humidity, wind, reference ET, 1979 onward; latest date depends on store | 0.1° | free Copernicus CDS key |
| Copernicus DEM | Elevation | 90 m | public, no key |
| SoilGrids 2.0 | Soil texture, carbon, nitrogen, pH, CEC, bulk density at six depths | 250 m, or 1 km mean | public, no key |

Each source keeps its own licence and terms of use.

---

## Skills

One folder per skill under `skills/`. Each has a `SKILL.md` an agent reads and a `scripts/fetch.py` it runs, except `climate-hazards`, whose `scripts/indices.R` runs climatrends on the daily outputs. Every fetch script takes points as a CSV with `id`, `lat`, `lon` and writes parquet (or CSV if the output name ends in `.csv`), one row per point and day for weather and one row per point for elevation and soil, so weather outputs join on `id` and `date`, and elevation/soil outputs join on `id`. An agent builds that CSV from whatever form the user's points come in. Each script's `fetch()` function also works inside a Python pipeline, and each `SKILL.md` documents the source well enough to write your own reader, e.g. in R.

| Skill | What it does | Status |
|---|---|---|
| `chirps-rainfall` | Daily rainfall for points from CHIRPS v3 | ready |
| `chirts-temperature` | Daily Tmax and Tmin for points from CHIRTS-ERA5 | ready |
| `agera5-climate` | Daily weather for points from AgERA5 | ready |
| `elevation` | Elevation for points from the Copernicus 90 m DEM | ready |
| `soilgrids-soil` | Soil properties at standard depths for points from SoilGrids 2.0 | ready |
| `admin-boundaries` | District and province for points, or points in a named area, from GAUL 2025 | planned |
| `climate-hazards` | Dry spells, hot days, heavy rain, degree-days, heat stress and other climatrends indices from any daily series, per growth stage or season | ready |
| `future-climate` | How those hazards shift under CMIP6 scenarios, from CCKP | planned |

---

## Install

Scripts need only [`uv`](https://docs.astral.sh/uv/getting-started/installation/) (or `pip install uv`), which fetches Python and the packages on first run.

**As a plugin.** The repository is a plugin for Claude, ChatGPT and Codex. It bundles the skills and the hosted MCP server, which agents use when a script cannot run.

- Claude Code: `/plugin marketplace add AgrDataSci/environment-data`, then `/plugin install environment-data@agrdatasci`.
- Codex reads `plugin.json` and `mcp.json`. In ChatGPT, add the connector as in [Connect the hosted server](#connect-the-hosted-server).

**Skills alone.** Link or copy the folders in `skills/` into `~/.claude/skills/`, `~/.agents/skills/` or `~/.gemini/skills/`, or zip one skill folder to upload it to a chat app. Add the MCP server as a connector separately ([how](#connect-the-hosted-server)).

**Without an agent.** Run any script directly, e.g. `uv run skills/chirps-rainfall/scripts/fetch.py points.csv rain.parquet --start 2020-01-01`. When each point has its own date, such as a planting date, fetch a window per point: `--date-col planting_date --days 100`.

**climate-hazards.** Needs R with [climatrends](https://github.com/AgrDataSci/climatrends) 1.3.0 or newer and nanoparquet. Run `Rscript skills/climate-hazards/scripts/indices.R weather.parquet indices.csv --index rainfall,temperature` on the fetched weather. Where R cannot run, use [pyclimatrends](https://github.com/AgrDataSci/pyclimatrends), the Python port of climatrends, which reads these outputs with `from_environment_data()`. The `references/` folder defines every index and holds the reference values a Python run must match before it reports.

**R users.** Run the scripts as above, then read the parquet outputs in R with `nanoparquet::read_parquet()`, a small package with no dependencies, or `arrow::read_parquet()` if you already use arrow.

---

## MCP server

For an AI assistant whose network blocks the data stores, [`mcp/`](mcp) holds a server that reads the stores for it, over the [Model Context Protocol](https://modelcontextprotocol.io). In a chat app it is what makes the skills work. On your own computer it is a backup, and agents use it only when the scripts cannot run. We host one copy ([connect it](#connect-the-hosted-server)), and you can run your own. See [`mcp/README.md`](mcp/README.md), and [PRIVACY.md](PRIVACY.md) for what the hosted server receives and keeps.

## Network

The scripts read remote stores and `uv` installs their packages on first run. Sandboxed agents, such as a cloud chat session, and some institutional networks block those hosts. `python3 scripts/check.py` lists what is blocked, using the standard library only. The hosts are in [SKILL.md](SKILL.md#network), with what an agent does when they are out of reach.

## Tests

```sh
uv run tests/test_fetch.py   # offline, synthetic stores
uv run tests/test_mcp.py     # offline, the MCP server on the same stores
python3 tests/test_plugin.py  # the plugin manifests agree
python3 tests/smoke.py       # two points from every live store
Rscript tests/test_indices.R # climate-hazards against climatrends reference values
```

The offline tests run on every pull request. The live test runs on pull requests that change `skills/` or `tests/`, and every Monday to catch a store that moved.

---

## Cite

Youngberg B, de Sousa K. 2026. Environmental data access for research. AI-ready tools for weather, soil and elevation. Zenodo. https://doi.org/10.5281/zenodo.25092615

The DOI is the concept DOI and always resolves to the latest version. To cite one version exactly, use its own DOI on Zenodo. Version 0.1.0 is https://doi.org/10.5281/zenodo.25092616. [CITATION.cff](CITATION.cff) holds the full metadata. Cite each data source named in a skill for any value you use.

## License

Code is released under the [MIT License](LICENSE), with rights held by the International Plant Genetic Resources Institute (Bioversity International). Documentation and protocols are CC BY 4.0. Third-party data keep their original licences.
