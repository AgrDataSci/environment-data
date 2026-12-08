---
name: climate-hazards
description: Compute climate indices with climatrends (dry and wet spells, heavy rain, hot days, frost, warm and cold spells, growing degree-days, crop heat stress, ETo, late frost) from daily weather per point, season or growth stage. Use after fetching daily weather, when the user asks for hazards or indices.
---

# Climate indices from daily weather

Turns the daily output of `chirps-rainfall`, `chirts-temperature` and `agera5-climate` (or any daily table) into one row of indices per point, for a season or a growth stage. The indices are those of [climatrends](https://github.com/AgrDataSci/climatrends), the R package used across maniva and in tricot analyses. climatrends is the reference. The script runs it in R; where R cannot run, [references/indices.md](references/indices.md) defines every index precisely enough to compute it in Python, with reference values to check against.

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

Needs R with climatrends 1.3.0 or newer and nanoparquet. Some results changed in climatrends 1.3.0, so the script refuses older versions. If a package is missing, the script names it and the install command; ask the user before installing.

Resolve `scripts/indices.R` relative to this skill's directory. Example from the skill directory:

```sh
Rscript scripts/indices.R weather.parquet indices.csv --index rainfall,temperature
Rscript scripts/indices.R weather.parquet flowering.csv --index crop_sensitive --from 45 --to 65
Rscript scripts/indices.R weather.parquet gdd.csv --index gdd --tbase 8 --equation b --degree-days 900
Rscript scripts/indices.R weather.parquet frost.csv --index late_frost
```

The input has `id`, `date` and the variables. Columns are found by name, rain from `precip_mm` or `precip`, Tmax from `tmax_c` or `tmax`, Tmin from `tmin_c` or `tmin`, and latitude for ETo from `cell_lat` or `lat`. For rainfall and temperature indices together, join the `chirps-rainfall` and `chirts-temperature` outputs on `id` and `date` into one file first. Output is parquet, or CSV when its name ends in `.csv`, with one row per point and the columns `id`, `first_date`, `last_date`, `n_days`, `complete`, then the indices.

## Windows

The whole series of each point is the window unless you narrow it.

- **A season or stage per point.** Fetch the weather with `--date-col planting_date --days N`, then pass `--from` and `--to` in days since planting (both inclusive). A stage such as flowering is then the same crop-age slice for every point, whatever its planting date. Run once per stage.
- **One calendar period.** `--start` and `--end` (ISO dates) for all points.

Indices are computed only on a complete window: every day from `--from` to `--to` (or `--start` to `--end`) present with values. A point whose rows stop short of the window, or with a missing day or value, gets NA, `complete = FALSE`, and its ID on stderr; report those IDs. Never fill a gap to get an index: a missing day is not a dry day.

## Parameters are the user's

Base temperature, heat-sum target, thresholds, stage limits, season length and Kc depend on the crop and the question. The defaults (`--tbase 10`, `--equation default`, the crop_sensitive thresholds in [references/indices.md](references/indices.md), `--kc 1`, `--tbase 4 --tfrost -2` for late frost) are climatrends defaults, not recommendations for a crop. Ask for the values when the user has not given them, and state every value used. Thresholds take comma-separated lists, `--hts-mean`, `--hts-max`, `--hse`, `--cdi-mean`, `--cdi-max`, `--lethal`. Equation `c` needs `--tbase-max`.

## Without R

Check `Rscript --version` and the climatrends version first. When R is not available here and the user cannot run the command themselves, compute in Python with [pyclimatrends](https://github.com/AgrDataSci/pyclimatrends), the port of climatrends 1.3.0 in maniva. Do not answer from general knowledge of the index names.

1. Ask the user first, as for the R packages. Then run your Python with `uv run --with "pyclimatrends[parquet] @ git+https://github.com/AgrDataSci/pyclimatrends" python your_script.py`, which fetches it, with pyarrow for the parquet files, for that run without installing it into the user's Python, and read its `docs/r-to-python.md` and `docs/compatibility.md`. `from_environment_data()` reads the parquet output of the weather skills into the inputs of `rainfall()`, `temperature()`, `GDD()`, `crop_sensitive()`, `ETo()` and `late_frost()`.
2. Run it on [references/reference_series.csv](references/reference_series.csv) for every case in [references/reference_values.csv](references/reference_values.csv) (the `args` column gives the settings), and for late frost against [references/reference_late_frost.csv](references/reference_late_frost.csv). Every value must match within 1e-6 × max(1, |value|). On the default case, pyclimatrends 1.3.0.0 matched all 120 values (7 Dec 2026).
3. Where pyclimatrends cannot reproduce a case, such as a window rule of this script that it lacks, implement that index exactly as [references/indices.md](references/indices.md) defines it, with pandas and numpy, on complete windows only, and pass the same check.
4. Only then compute the user's indices. Report that they follow climatrends 1.3.0 definitions, were computed in Python with the pyclimatrends version you installed, and passed the reference check. R stays the source of truth.
5. Keep any code you wrote for step 3 in the user's session. Do not add it to this repository or call it climatrends. A missing index belongs in climatrends first, then in pyclimatrends.

If a value does not match, the code is wrong. Fix it; never adjust the reference values or report unchecked results.

## Caveats to keep with the results

- The indices describe the gridded weather the series came from, with the same caveats as the source (grid cell, not a station).
- Percentile-based indices (R95p, R99p, WSDI, CSDI, T10p, T90p) are relative to each window. They compare points within one window length, not across windows of different lengths, and they do not measure departures from a long-term climate.
- Thresholds are in °C and mm per day, the units of the weather skills. Convert other inputs before running.

## Deliver

Return the output path, the source and dates of the daily weather, the window (days since planting, or dates), each index with its definition, every parameter value used, the climatrends version (or the Python route and its passed check), and the IDs not computed.

## Cite

Cite climatrends and the version used, and the daily weather source as its skill says.

- de Sousa K, van Etten J, Neby M, Solberg SØ (2023). Climate variability indices for ecological and crop models in R: the climatrends package. Journal of Open Source Software 8(85), 4405. https://doi.org/10.21105/joss.04405
- climatrends software, all versions: https://doi.org/10.5281/zenodo.3923785
