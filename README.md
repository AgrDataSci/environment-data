<!-- badges: start -->
[![ProjStatus](https://www.repostatus.org/badges/latest/wip.svg)](https://www.repostatus.org/#wip)
[![Lifecycle](https://img.shields.io/badge/lifecycle-experimental-orange.svg)](https://lifecycle.r-lib.org/articles/stages.html#experimental)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
<!-- badges: end -->

<a href="https://github.com/AgrDataSci/maniva"><img src="docs/maniva-logo.svg" alt="Part of maniva" height="64" align="right"></a>

# Environment data for on-farm trials and breeding

> Brayden Youngberg, Kauê de Sousa

Daily weather, elevation and soil properties for points such as farms, trial sites and survey households, as agent skills and the code behind them. District lookups and climate hazards are planned. Built for breeders and the Climate Action team who need to know what a site or season is like, with tricot trials or on their own.

This is the environment layer of [maniva](https://github.com/AgrDataSci/maniva), the AgrDataSci open commons of evidence, protocols, data and analysis for agricultural research. It is built from [template-repo-data-analysis](https://github.com/AgrDataSci/template-repo-data-analysis) and works on its own.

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

One folder per skill under `skills/`. Each has a `SKILL.md` an agent reads and a `scripts/fetch.py` it runs. Every script takes points as a CSV with `id`, `lat`, `lon` and writes parquet (or CSV if the output name ends in `.csv`), one row per point and day for weather and one row per point for elevation and soil, so weather outputs join on `id` and `date`, and elevation/soil outputs join on `id`. An agent builds that CSV from whatever form the user's points come in. Each script's `fetch()` function also works inside a Python pipeline, and each `SKILL.md` documents the source well enough to write your own reader, e.g. in R.

| Skill | What it does | Status |
|---|---|---|
| `chirps-rainfall` | Daily rainfall for points from CHIRPS v3 | ready |
| `chirts-temperature` | Daily Tmax and Tmin for points from CHIRTS-ERA5 | ready |
| `agera5-climate` | Daily weather for points from AgERA5 | ready |
| `elevation` | Elevation for points from the Copernicus 90 m DEM | ready |
| `soilgrids-soil` | Soil properties at standard depths for points from SoilGrids 2.0 | ready |
| `admin-boundaries` | District and province for points, or points in a named area, from GAUL 2025 | planned |
| `climate-hazards` | Dry spells, hot days, heavy rain and other hazards from any daily series, per growth stage or season | planned |
| `future-climate` | How those hazards shift under CMIP6 scenarios, from CCKP | planned |

---

## Install

Scripts need only [`uv`](https://docs.astral.sh/uv/getting-started/installation/), which fetches Python and the packages on first run.

**Claude Code.** Symlink or copy the skill folders into `~/.claude/skills/` for every project, or into a project's `.claude/skills/` for that project alone.

```sh
git clone https://github.com/AgrDataSci/environment-data.git
mkdir -p ~/.claude/skills
ln -s "$PWD"/environment-data/skills/* ~/.claude/skills/
```

**Codex and Gemini CLI.** Same, into `~/.agents/skills/` or `~/.gemini/skills/`.

**Without an agent.** Run any script directly, e.g. `uv run skills/chirps-rainfall/scripts/fetch.py points.csv rain.parquet --start 2020-01-01`. When each point has its own date, such as a planting date, fetch a window per point: `--date-col planting_date --days 100`.

**R users.** Run the scripts as above, then read the parquet outputs in R with `nanoparquet::read_parquet()`, a small package with no dependencies, or `arrow::read_parquet()` if you already use arrow.

---

## Prebuilt tables

For the tricot trial sites of [tricot-data](https://github.com/AgrDataSci/tricot-data), elevation, soil and daily weather from 30 days before planting to 210 days after are already fetched and published here, so an AI assistant in a sandbox that reaches GitHub but not the data stores can still use them:

| Table | One row per | Holds |
|---|---|---|
| [`tricot-static.parquet`](https://github.com/AgrDataSci/environment-data/releases/download/prebuilt/tricot-static.parquet) | site | `trial_id`, `site_id`, `point_id`, coordinates, planting date, weather window, elevation and soil |
| [`tricot-weather.parquet`](https://github.com/AgrDataSci/environment-data/releases/download/prebuilt/tricot-weather.parquet) | `point_id` and date | rainfall, Tmax, Tmin and the AgERA5 variables |
| [`tricot.json`](https://github.com/AgrDataSci/environment-data/releases/download/prebuilt/tricot.json) | | when it was built, and the days each store held |

Sites with the same coordinates share a `point_id`; join the two tables on it and keep the dates within each site's window. [SKILL.md](SKILL.md#prebuilt-tables) has the code and the caveats. They are files of the rolling [`prebuilt` release](https://github.com/AgrDataSci/environment-data/releases/tag/prebuilt).

The [`prebuilt` workflow](.github/workflows/prebuilt.yml) rebuilds them with [`scripts/prebuild.py`](scripts/prebuild.py) when run by hand from the Actions tab, reading only new sites and newly published days. To publish another set of points, add a file like [`prebuilt/tricot.toml`](prebuilt/tricot.toml) naming its points table and columns.

## MCP server

For an AI assistant whose network blocks the data stores, [`mcp/`](mcp) holds a server that reads the stores for it, over the [Model Context Protocol](https://modelcontextprotocol.io). It is optional: the skills do not need it, and nothing starts it unless you do. See [`mcp/README.md`](mcp/README.md).

## Network

The scripts read remote stores and `uv` installs their packages on first run. Sandboxed agents, such as a cloud chat session, and some institutional networks block those hosts. `python3 scripts/check.py` lists what is blocked, using the standard library only. The hosts are in [SKILL.md](SKILL.md#network), with what an agent does when they are out of reach.

## Tests

```sh
uv run tests/test_fetch.py   # offline, synthetic stores
uv run tests/test_prebuild.py  # offline, the prebuilt tables on the same stores
uv run tests/test_mcp.py     # offline, the MCP server on the same stores
python3 tests/smoke.py       # two points from every live store
```

The offline tests run on every pull request. The live test runs on pull requests that change `skills/` or `tests/`, and every Monday to catch a store that moved.

---

## Cite

Cite with [CITATION.cff](CITATION.cff).

## License

Code is released under the [MIT License](LICENSE), with rights held by the International Plant Genetic Resources Institute (Bioversity International). Documentation and protocols are CC BY 4.0. Third-party data keep their original licences.
