---
name: climate-hazards
description: Compute climate indices with climatrends (dry and wet spells, heavy rain, hot days, frost, warm and cold spells, growing degree-days, crop heat stress, ETo, late frost) from daily weather per point, season or growth stage. Use after fetching daily weather, when the user asks for hazards or indices.
---

# Climate indices from daily weather

Turns the daily output of `chirps-rainfall`, `chirts-temperature` and `agera5-climate` (or any daily table) into one row of indices per point, for a season or a growth stage. The indices are those of [climatrends](https://github.com/AgrDataSci/climatrends), the R package used across maniva and in tricot analyses. climatrends is the reference. `scripts/indices.py` computes the indices with [pyclimatrends](https://github.com/AgrDataSci/pyclimatrends), the Python port of climatrends 1.3.0, and checks itself against the climatrends reference values on every run. `scripts/indices.R` runs climatrends itself, for people who work in R.

## Which index

| Need | `--index` | Columns returned |
|---|---|---|
| Dry and wet spells, heavy rain, rain totals | `rainfall` | MLDS, MLWS, R10mm, R20mm, Rx1day, Rx5day, R95p, R99p, Rtotal, SDII |
| Hot days, warm nights, frost runs, warm and cold spells | `temperature` | maxDT, minDT, maxNT, minNT, DTR, SU, TR, CFD, WSDI, CSDI, T10p, T90p |
| Heat accumulation, days to reach a heat sum | `gdd` | gdd, and gdd_ndays with `--degree-days` |
| Heat stress around a stage such as flowering | `crop_sensitive` | hts_mean, hts_max, hse, hse_ms, cdi_mean, cdi_max, lethal, one column per threshold |
| Crop water demand | `eto` | ETo (Blaney-Criddle, mm per day) |
| Frost after warming has started | `late_frost` | one row per event, run on its own |

Each index is defined in [references/indices.md](references/indices.md). Several differ from literature indices of the same name. R95p and R99p take the percentile of the window itself, dry days included, and CFD is a run length, not a count. Give the definition, not the name alone, when you report a value.

## Run

Run `scripts/indices.py` with `uv run`. Do not try R first. Most agents have no R, and the Python script gives the same values. Resolve the script relative to this skill's directory. Example from the skill directory:

```sh
uv run scripts/indices.py weather.parquet indices.csv --index rainfall,temperature
uv run scripts/indices.py weather.parquet flowering.csv --index crop_sensitive --from 45 --to 65
uv run scripts/indices.py weather.parquet gdd.csv --index gdd --tbase 8 --equation b --degree-days 900
uv run scripts/indices.py weather.parquet frost.csv --index late_frost
```

On its first run uv fetches Python, pandas and a pinned commit of pyclimatrends, which needs `pypi.org`, `files.pythonhosted.org`, `github.com` and git. Before computing, the script runs every case in [references/](references) and compares it with the climatrends values. It prints `reference check passed` with the pyclimatrends version, or stops without writing anything if one value differs. Never report indices from a run that stopped there.

The input has `id`, `date` and the variables. Columns are found by name, rain from `precip_mm` or `precip`, Tmax from `tmax_c` or `tmax`, Tmin from `tmin_c` or `tmin`, and latitude for ETo from `cell_lat` or `lat`. For rainfall and temperature indices together, join the `chirps-rainfall` and `chirts-temperature` outputs on `id` and `date` into one file first. Output is parquet, or CSV when its name ends in `.csv`, with one row per point and the columns `id`, `first_date`, `last_date`, `n_days`, `complete`, then the indices.

## If the script cannot run

The environment-data connector fetches weather but does not compute indices. Where the script cannot run, for example in ChatGPT, whose sandbox has no internet to fetch pyclimatrends, tell the user so plainly. Give them the daily weather file, if you have it, and the exact command to run on their own computer, then stop. Never compute the indices with code of your own or from general knowledge of the index names. An index pyclimatrends lacks goes into climatrends first, then into pyclimatrends.

## Windows

The whole series of each point is the window unless you narrow it.

- **A season or stage per point.** Fetch the weather with `--date-col planting_date --days N`, then pass `--from` and `--to` in days since planting (both inclusive). A stage such as flowering is then the same crop-age slice for every point, whatever its planting date. Run once per stage.
- **One calendar period.** `--start` and `--end` (ISO dates) for all points.

Indices are computed only on a complete window: every day from `--from` to `--to` (or `--start` to `--end`) present with values. A point whose rows stop short of the window, or with a missing day or value, gets NA, `complete = FALSE`, and its ID on stderr; report those IDs. Never fill a gap to get an index: a missing day is not a dry day.

## Parameters are the user's

Base temperature, heat-sum target, thresholds, stage limits, season length and Kc depend on the crop and the question. The defaults (`--tbase 10`, `--equation default`, the crop_sensitive thresholds in [references/indices.md](references/indices.md), `--kc 1`, `--tbase 4 --tfrost -2` for late frost) are climatrends defaults, not recommendations for a crop. Ask for the values when the user has not given them, and state every value used. Thresholds take comma-separated lists, `--hts-mean`, `--hts-max`, `--hse`, `--cdi-mean`, `--cdi-max`, `--lethal`. Equation `c` needs `--tbase-max`.

## In R

For people who work in R, or to check a result against climatrends itself. Agents use it only when the user asks for R. It takes the same options and writes the same output as the Python script.

```sh
Rscript scripts/indices.R weather.parquet indices.csv --index rainfall,temperature
```

It needs R with climatrends 1.3.0 or newer and nanoparquet. Some results changed in climatrends 1.3.0, so the script refuses older versions. If a package is missing, the script names it and the install command. Ask the user before installing. The R script is the source of truth. The reference values come from climatrends, and both scripts are tested against them.

## Caveats to keep with the results

- The indices describe the gridded weather the series came from, with the same caveats as the source (grid cell, not a station).
- Percentile-based indices (R95p, R99p, WSDI, CSDI, T10p, T90p) are relative to each window. They compare points within one window length, not across windows of different lengths, and they do not measure departures from a long-term climate.
- Thresholds are in °C and mm per day, the units of the weather skills. Convert other inputs before running.

## Deliver

Return the output path, the source and dates of the daily weather, the window (days since planting, or dates), each index with its definition, every parameter value used, the pyclimatrends version from the `reference check passed` line (or the climatrends version when run in R), and the IDs not computed.

## Cite

Cite climatrends and the version used (pyclimatrends ports climatrends 1.3.0), and the daily weather source as its skill says.

- de Sousa K, van Etten J, Neby M, Solberg SØ (2023). Climate variability indices for ecological and crop models in R: the climatrends package. Journal of Open Source Software 8(85), 4405. https://doi.org/10.21105/joss.04405
- climatrends software, all versions: https://doi.org/10.5281/zenodo.3923785
