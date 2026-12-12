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

**AI assistants.** Read [`AGENTS.md`](AGENTS.md), then [`SKILL.md`](SKILL.md).

## What you need

You ask your AI assistant in your own words, for example "get the daily rainfall for these 20 farms during the 2024 season", and it fetches the data for you. You do not need to write or read any code. The [glossary](https://github.com/AgrDataSci/maniva/blob/main/GLOSSARY.md) explains words such as connector and skill.

Most assistants cannot reach this data on their own. You give them access once by adding a **connector**, a small add-on that lets the assistant fetch data from outside. It takes two minutes and one web address.

| If you use | Do this once |
|---|---|
| Claude or ChatGPT, on the website or the phone app | [Add the connector](#add-the-connector). Without it the assistant cannot get the data |
| An assistant installed on your computer for programming, such as Claude Code or Codex | [Install the plugin](#install). If you are not sure what this means, you are in the first row |
| No AI assistant | Run the scripts in Python ([Install](#install)) |

We test environment-data with Claude and ChatGPT. Gemini and Copilot give weaker answers for now, and others such as DeepSeek are untested. If you try one, [tell us how it went](https://forms.gle/F8mA6QaVcJfpzkLAA).

One thing does not work in ChatGPT yet. Climate indices such as dry spells, heat stress and degree-days need a small program that ChatGPT cannot download. ChatGPT can still fetch the daily weather, and Claude can compute the indices.

### Add the connector

Copy this address.

```
https://environment-data-mcp-120094384910.us-west1.run.app/mcp
```

**In Claude**

1. Open Customize, then Connectors.
2. Click Add custom connector.
3. Give it a name, such as environment-data, paste the address and click Add.

The free plan allows one custom connector. If your organisation pays for Claude (Team or Enterprise plans), ask your Claude administrator to add the address once for everyone. You then find it in your own Connectors list and click Connect. [Anthropic's guide](https://support.claude.com/en/articles/11175166) shows each screen.

**In ChatGPT**

1. Open Settings, then Apps, then Advanced settings, and turn on Developer mode.
2. Click Create app and paste the address.

Not every ChatGPT plan has developer mode, and in an organisation an administrator may have to turn it on first. [OpenAI's guide](https://help.openai.com/en/articles/12584461) says which plans have it.

**Check that it works**

Start a new chat, check the connector is switched on in that chat, and ask "What is the elevation at latitude 43.61, longitude 3.88?" A working connector answers with a number in metres and says it comes from the Copernicus DEM.

**About your data.** The connector sees the coordinates you ask about and does not keep them ([PRIVACY.md](PRIVACY.md)). Use plain ids such as 1, 2, 3 rather than farmers' names.

**For programmers.** Code that the assistant writes runs in a closed space with no route to the data, which is why chat apps need the connector. On your own computer the scripts read the data directly and the connector is a backup. In Claude Code, `/plugin install` adds it ([Install](#install)), or run `claude mcp add --transport http environment-data <address>`.

---

---

*The rest of this page is for people who work with the files and code directly.*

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

One folder per skill under `skills/`. Each has a `SKILL.md` an agent reads and a `scripts/fetch.py` it runs, except `climate-hazards`, whose `scripts/indices.py` computes climatrends indices on the daily outputs with pyclimatrends. Every fetch script takes points as a CSV with `id`, `lat`, `lon` and writes parquet (or CSV if the output name ends in `.csv`), one row per point and day for weather and one row per point for elevation and soil, so weather outputs join on `id` and `date`, and elevation/soil outputs join on `id`. An agent builds that CSV from whatever form the user's points come in. Each script's `fetch()` function also works inside a Python pipeline, and each `SKILL.md` documents the source well enough to write your own reader, e.g. in R.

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
- Codex reads `plugin.json` and `mcp.json`. In ChatGPT, add the connector as in [Add the connector](#add-the-connector).

**Skills alone.** Link or copy the folders in `skills/` into `~/.claude/skills/`, `~/.agents/skills/` or `~/.gemini/skills/`, or zip one skill folder to upload it to a chat app. Add the MCP server as a connector separately ([how](#add-the-connector)).

**Without an agent.** Run any script directly, e.g. `uv run skills/chirps-rainfall/scripts/fetch.py points.csv rain.parquet --start 2020-01-01`. When each point has its own date, such as a planting date, fetch a window per point: `--date-col planting_date --days 100`.

**climate-hazards.** Run `uv run skills/climate-hazards/scripts/indices.py weather.parquet indices.csv --index rainfall,temperature` on the fetched weather. It uses [pyclimatrends](https://github.com/AgrDataSci/pyclimatrends), the Python port of [climatrends](https://github.com/AgrDataSci/climatrends), and checks itself against the climatrends reference values in `references/` before it writes anything. In R, `Rscript skills/climate-hazards/scripts/indices.R` takes the same options and needs climatrends 1.3.0 or newer and nanoparquet. The connector does not compute indices, so in ChatGPT, whose sandbox has no internet, climate-hazards cannot run yet.

**R users.** Run the scripts as above, then read the parquet outputs in R with `nanoparquet::read_parquet()`, a small package with no dependencies, or `arrow::read_parquet()` if you already use arrow.

---

## MCP server

For an AI assistant whose network blocks the data stores, [`mcp/`](mcp) holds a server that reads the stores for it, over the [Model Context Protocol](https://modelcontextprotocol.io). In a chat app it is what makes the skills work. On your own computer it is a backup, and agents use it only when the scripts cannot run. We host one copy ([connect it](#add-the-connector)), and you can run your own. See [`mcp/README.md`](mcp/README.md), and [PRIVACY.md](PRIVACY.md) for what the hosted server receives and keeps.

## Network

The scripts read remote stores and `uv` installs their packages on first run. Sandboxed agents, such as a cloud chat session, and some institutional networks block those hosts. `python3 scripts/check.py` lists what is blocked, using the standard library only. The hosts are in [SKILL.md](SKILL.md#network), with what an agent does when they are out of reach.

## Tests

```sh
uv run tests/test_fetch.py   # offline, synthetic stores
uv run tests/test_mcp.py     # offline, the MCP server on the same stores
python3 tests/test_plugin.py  # the plugin manifests agree
python3 tests/smoke.py       # two points from every live store
uv run tests/test_indices.py  # climate-hazards in Python against climatrends reference values
Rscript tests/test_indices.R # the same checks in R
```

The offline tests run on every pull request. The live test runs on pull requests that change `skills/` or `tests/`, and every Monday to catch a store that moved.

---

## Cite

Youngberg B, de Sousa K. 2026. Environmental data access for research. AI-ready tools for weather, soil and elevation. Zenodo. https://doi.org/10.5281/zenodo.25092615

The DOI is the concept DOI and always resolves to the latest version. To cite one version exactly, use its own DOI on Zenodo. Version 0.1.0 is https://doi.org/10.5281/zenodo.25092616. [CITATION.cff](CITATION.cff) holds the full metadata. Cite each data source named in a skill for any value you use.

## License

Code is released under the [MIT License](LICENSE), with rights held by the International Plant Genetic Resources Institute (Bioversity International). Documentation and protocols are CC BY 4.0. Third-party data keep their original licences.
