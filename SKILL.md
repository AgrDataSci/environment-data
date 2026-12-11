---
name: environment-data
description: Select environment-data skills for daily weather, surface elevation or soil properties at farms, trial sites or other coordinates, and for climate indices computed from that weather. Use to choose sources or combine point-based outputs.
---

# Environment data for points

Daily weather, surface elevation and soil properties for sets of points, as one skill per source, and climate indices computed from the daily weather. Every fetch skill takes points as `id`, `lat`, `lon` and returns a table with one row per point and day (one row per point for elevation and soil), so weather outputs join on `id` and `date`, and static outputs join on `id`. Boundaries and future climate are planned; do not try to invoke them as bundled skills.

## Names

Write maniva and tricot in lowercase, always. That holds in headings, table cells, lists and at the start of a sentence, so never write "Maniva" or "Tricot". tricot stands for triadic comparison of technology options. Quote published titles exactly as printed, even where they capitalise tricot or expand it as "triadic comparisons of technologies".

## Which skill

| Need | Skill | Source | Status |
|---|---|---|---|
| Daily rainfall | [chirps-rainfall](skills/chirps-rainfall/SKILL.md) | CHIRPS v3, 0.05°, 1981 onward; check store end date | ready |
| Daily Tmax and Tmin | [chirts-temperature](skills/chirts-temperature/SKILL.md) | CHIRTS-ERA5, 0.05°, 1981 onward; check store end date | ready |
| Radiation, humidity, wind, ET | [agera5-climate](skills/agera5-climate/SKILL.md) | AgERA5, 0.1°, needs a free CDS key | ready |
| Elevation | [elevation](skills/elevation/SKILL.md) | Copernicus 90 m DEM | ready |
| Soil texture, carbon, nitrogen, pH, CEC, bulk density | [soilgrids-soil](skills/soilgrids-soil/SKILL.md) | SoilGrids 2.0, 1 km mean or 250 m with intervals, standard depths | ready |
| District and province | `admin-boundaries` | GAUL 2025 | planned |
| Dry spells, hot days, heavy rain, GDD, heat stress per season or stage | [climate-hazards](skills/climate-hazards/SKILL.md) | climatrends indices on any daily series | ready |
| How those hazards shift to 2099 | `future-climate` | World Bank CCKP, CMIP6 | planned |

## Script first, server second

1. **The skill's script, by default.** Use it whenever it runs, even with the MCP server connected: it does more and writes a file you load directly. Run it (`scripts/fetch.py` in the skill's folder; weather needs a period, see "Dates"; name the output `.csv` for CSV), import its `fetch()` into a Python pipeline, or read the store yourself from the skill's "If you need to read ... yourself" section.
2. **The environment-data MCP server, as fallback.** Tools `daily_weather`, `elevation`, `soil`, `sources`, `source_notes`, `check_network`, shown with a prefix that depends on the name the user gave the connector, such as `mcp__environment-data__` or `Environmental_data`. Recognise the server by these tool names. Same stores, its own network.

Switch to the server, per source, only when the script cannot run: no code execution, `uv` or packages cannot install, the store's host is blocked, the run hits memory or time limits, or (AgERA5) there is no CDS key here. Do not switch for a bad request (coordinates, IDs, dates outside a store); fix it with the user. One failed run is enough to decide.

With the server, call `source_notes` before reporting and say the values came through it. Its soil is the 1 km means only.

With no server either, never estimate values. Give the user the exact command and three options: add the hosted server as a connector at `https://environment-data-mcp-120094384910.us-west1.run.app/mcp` ([steps](https://github.com/AgrDataSci/environment-data#add-the-connector)), allow the blocked hosts, or run the command on their own machine. Chat apps in a browser or phone (Claude, ChatGPT) run code in a sandbox that blocks the stores, so there the connector is what makes these skills work. Say that plainly rather than as one option among three.

## Points

Users give points in any form: a table with other column names, Excel, tricot data, or coordinates typed in chat. Build the `id`, `lat`, `lon` table yourself, using an existing identifier as `id` or the row number if there is none. Tell the user which columns you used. Use WGS84 decimal degrees with `lat` within −90 to 90 and `lon` within −180 to 180. Preserve IDs as strings and require unique, non-empty IDs for unambiguous joins. Investigate suspected swapped coordinates; never guess a correction or shift points to obtain values. Convert known missing-coordinate sentinels to blanks. Leave rows with missing coordinates in; the scripts return them as NaN.

For a tricot-data trial file, take `site_data[]`: `site_id` → `id`, `latitude` → `lat`, `longitude` → `lon`, and keep `planting_date` for a window per site (`--date-col planting_date`). Some sites have null coordinates or planting dates; keep them as blanks. Other trial tables follow the same pattern: one row per plot or block, its identifier as `id`, its coordinates and its planting date. tricot site coordinates are displaced up to 1.5 km for privacy (`metadata.location_privacy`), and some are filled from the mean of their district (`coordinate_source`, `coordinate_uncertainty_m`). That is fine for 5 to 10 km weather grids. For elevation (90 m) and soil (250 m), values describe the published point, not the farm; say so when you report them.

## Dates

The weather skills take a period in one of two ways. Use the same one for every source you combine.

- **One period for all points.** `--start 2020-01-01 --end 2020-12-31`. Use it for a season, a year or a climatology.
- **A window per point.** `--date-col planting_date --days 100` fetches each point from its own date (day 0) to 100 days later, 101 rows per point, with a `day` column counting from 0. Use it whenever points have their own dates, such as planting dates per plot or survey dates per household. Points planted weeks or years apart then cost only their own windows, not the whole span between the first and the last.

Keep the date column in the points file under its own name and pass that name to `--date-col`. Dates are ISO (`YYYY-MM-DD`). A point with a blank date gets no rows and the script lists it; report those IDs. A window that runs past the store's last day fails rather than being shortened. Ask the user for the number of days if they did not give one; the crop's season length is theirs to state.

## Network

The scripts read remote stores, and `uv` installs their packages on first run, so they need these hosts. Sandboxed agents and institutional networks often block them.

| Need | Hosts |
|---|---|
| Packages, first run of any script | `pypi.org`, `files.pythonhosted.org` |
| `chirps-rainfall` | `dynamical-ucsb-chc-chirps.s3.us-west-2.amazonaws.com`, or else `data.chc.ucsb.edu` |
| `chirts-temperature` | `huggingface.co` and the download host it redirects to, which `scripts/check.py` names, or else `data.chc.ucsb.edu` |
| `agera5-climate` | `arco.datastores.ecmwf.int` |
| `elevation` | `copernicus-dem-90m.s3.amazonaws.com` |
| `soilgrids-soil` | `huggingface.co` and the download host it redirects to, which `scripts/check.py` names; `files.isric.org` at 250 m |
| `climate-hazards` | `pypi.org`, `files.pythonhosted.org` and `github.com` (pyclimatrends) on first run; in R, `cloud.r-project.org` to install climatrends and nanoparquet |

When their store is blocked, the CHIRPS and CHIRTS scripts stop and estimate how long `data.chc.ucsb.edu` (same data, 20 to 60 s per point-year) would take. Prefer the MCP server; without it, rerun with `--chc`, asking the user first if the estimate is over 10 minutes. `python3 scripts/check.py [skill ...]` tests them with the standard library only, so it runs where nothing can be installed. When a script cannot read its store, its error names the host and points here.

When a host is blocked, run `scripts/check.py` once, report what it prints, then follow "Script first, server second". Do not try other tools, mirrors or sources.

## Rules

1. Open the one skill the question needs. Each is self-contained. Pass the same points and dates between skills.
2. To run a script, use `uv run`, `climate-hazards` included. It needs only `uv`, which fetches Python and the packages on first run. If `uv` is missing, ask before installing it: `pip install uv` where Python and pip are available, otherwise, or if pip refuses because the Python is externally managed, the one-line install from https://docs.astral.sh/uv/getting-started/installation/.
3. Return the output path, source/store, grid, units, actual dates (or soil depths/statistic), retrieval date and relevant caveats. Values are gridded estimates for a cell, not station readings for a point.
4. Report points and variables with missing values, including partial date gaps. Missing coordinates, coverage limits and source masks are different from network or authentication failures; do not label every failure as water or fill gaps silently. For a network failure follow "Network"; for any other reason the script cannot run, "Script first, server second".
5. Return daily data when a calling skill asked for it. Start hazard analysis only when the user asked for it.
6. Never invent a DOI, licence or date. Each skill ends with what to cite.

## Maps

Draw every map in the Equal Earth projection (EPSG:8857), the equal-area world map the UN General Assembly endorsed in September 2026 and the standard across maniva. Inputs and outputs stay in WGS84 (EPSG:4326); project only to draw. In Python, `gdf.to_crs("EPSG:8857")`; in R with ggplot2, `coord_sf(crs = sf::st_crs("EPSG:8857"), default_crs = sf::st_crs(4326))`. Interactive tile maps (leaflet, folium) stay in Web Mercator, which tile services require; say so in the caption.

## R users

The fetch skills are Python. Run the script, then read the parquet output in R with `nanoparquet::read_parquet()` (small, no dependencies) or `arrow::read_parquet()`. `climate-hazards` runs in Python with pyclimatrends, the Python port of climatrends, checked against climatrends reference values on every run. Its `scripts/indices.R` runs climatrends itself, with the same options.
