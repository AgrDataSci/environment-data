---
name: soilgrids-soil
description: Fetch SoilGrids 2.0 soil properties at standard depths for land points, as 1 km averages or at 250 m with prediction intervals. Use for soil covariates such as texture, carbon, pH or bulk density; no API key needed.
---

# SoilGrids 2.0 soil properties for points

SoilGrids is ISRIC's global map of soil properties, predicted at 250 m from about 240,000 soil profiles with machine learning. Each property comes at six depths with a mean and a 90% prediction interval. ISRIC also publishes 1 km averages of the mean. By default the script reads those 1 km means from a lon/lat Zarr copy on Hugging Face, the same store as the environment-data MCP server; `--res 250` reads ISRIC's own 250 m files. No key, nothing to download first.

## Run

Prepare a CSV with a unique, non-empty `id` per point and WGS84 decimal-degree `lat`, `lon` (longitude −180 to 180). Preserve identifiers, including leading zeros. Convert known missing-value sentinels to blank coordinates; do not guess corrections or move sites to obtain data. The script retains missing coordinates as NaN and rejects invalid ranges.

Resolve `scripts/fetch.py` relative to this skill's directory, not the user's working directory. Use absolute paths for the script, input and output when working elsewhere. Example from the skill directory:

```sh
uv run scripts/fetch.py points.csv soil.parquet
uv run scripts/fetch.py points.csv soil-250m.parquet --res 250
uv run scripts/fetch.py points.csv soil-q05.parquet --res 250 --props clay,soc,phh2o --stat Q0.05
```

Needs only `uv` ([install](https://docs.astral.sh/uv/getting-started/installation/), or `pip install uv`); it fetches Python and the packages on first run. Output is one row per point and one column per property and depth, e.g. `id`, `clay_0_5cm`, `soc_15_30cm`. The default is 9 properties at the three topsoil depths (0–30 cm). The script prints any point with no data.

1 km suits most points, and especially those whose location is uncertain by more than a few hundred metres, such as tricot sites, which are displaced up to 1.5 km for privacy. Use `--res 250` for prediction intervals (`--stat`), `ocd`, `ocs` or the 100–200 cm layer, or when locations are exact; expect 20 to 30 s for 1,000 points and 27 layers, as each layer costs a 6 MB index download plus one small read per strip the points touch.

The script needs `pypi.org` and `files.pythonhosted.org` on first run, and for the data `huggingface.co` and the download host it redirects to (`scripts/check.py` in the repository names it), or `files.isric.org` at 250 m. If it reports a host it cannot reach, the network is blocked, not the data missing: say so, name the host, and follow "If the script cannot run" below. Do not switch source or estimate values.

## Properties and units

Values are converted from SoilGrids' stored integers to the units below.

| Name | Property | Unit |
|---|---|---|
| `clay`, `sand`, `silt` | Texture fractions of the fine earth | % |
| `soc` | Soil organic carbon | g/kg |
| `nitrogen` | Total nitrogen | g/kg |
| `phh2o` | pH in water | pH |
| `cec` | Cation exchange capacity at pH 7 | cmol(c)/kg |
| `bdod` | Bulk density of the fine earth | kg/dm³ |
| `cfvo` | Coarse fragments | vol % |
| `wv0010`, `wv0033`, `wv1500` | Water content at 10, 33 and 1500 kPa, 1 km only | vol % |
| `ocd` | Organic carbon density, 250 m only | kg/m³ |
| `ocs` | Organic carbon stock, 0–30 cm, 250 m only | kg/m² |

Depths are `0-5cm`, `5-15cm`, `15-30cm`, `30-60cm`, `60-100cm`, and at 250 m also `100-200cm`. `ocs` always produces a single `ocs_0_30cm` column, regardless of `--depths`. With `--res 250`, `--stat` is `mean` (default), `Q0.5` (median), or `Q0.05` and `Q0.95` for the bounds of the 90% prediction interval.

## Regional reads at 1 km

For area summaries or map clips, such as a district mean, read the 1 km Zarr copy the script uses directly. It holds the ISRIC 1 km means on a 1/120° WGS84 grid, so `sel` with slices works directly. Values come out in the units below. It needs `huggingface.co` and the download host it redirects to.

```python
# /// script
# dependencies = ["xarray", "zarr", "fsspec", "aiohttp", "requests", "dask"]
# ///
import xarray as xr
URL = "https://huggingface.co/datasets/CGIAR-CDH/soilgrids-v2-1km/resolve/4e1f8cf7094f35daf62d2b527a5eb4ad3bdf769b/soilgrids-v2-1km.zarr"
ds = xr.open_zarr(URL, consolidated=True, storage_options={"client_kwargs": {"trust_env": True}})
clay = ds.clay.sel(lat=slice(1, -1), lon=slice(34, 36), depth=slice(0, 30))  # lat runs north to south
clay.mean(["lat", "lon"])
```

- `depth` holds layer midpoints in cm (2.5, 10, 22.5, 45, 80); `depth_bnds` gives the layer edges.
- It has `clay`, `sand`, `silt`, `soc`, `nitrogen`, `phh2o`, `cec`, `bdod`, `cfvo` and water content at 10, 33 and 1500 kPa (`wv0010`, `wv0033`, `wv1500`, in vol %). There is no `ocd`, no `ocs` and no 100–200 cm layer. It holds means only.
- It was reprojected from ISRIC's grid by nearest neighbour, so about a third of cells hold the value of an adjacent ISRIC cell. Area means are unaffected; for a point, that is a neighbour within about 1 km.
- The URL is pinned to one commit. If it stops resolving, use `--res 250` or the ISRIC files below. Do not switch to `main` unpinned.

## If the script cannot run

Use the script whenever it runs. Only if it cannot (no code execution, packages cannot install, a blocked host, memory or time limits) and the environment-data MCP server is connected, call its `soil` tool with the same points and dates, then `source_notes`, and say the values came through the server. It gives the 1 km means only: no 250 m, no prediction intervals. Otherwise never estimate values: give the user the exact command, and suggest adding the hosted server as a connector at `https://environment-data-mcp-120094384910.us-west1.run.app/mcp` ([steps](https://github.com/AgrDataSci/environment-data#connect-the-hosted-server)), allowing the host, or running it on their own machine.

## If you need to read the files yourself

```
https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_{depth}_{stat}.vrt
```

- Each VRT indexes GeoTIFF tiles. ISRIC also provides overview files ([layer documentation](https://docs.isric.org/globaldata/soilgrids/SoilGrids_faqs_01.html)); this helper samples points, while regional reads need a separate strategy.
- The projection is Interrupted Goode Homolosine, not lon/lat. Reproject the points before sampling.
- Values are scaled integers. Divide by 100 for `bdod` and `nitrogen` and by 10 for the rest. Nodata is -32768.
- Tile grids differ between layers, so open each layer's own VRT.
- Set `GDAL_DISABLE_READDIR_ON_OPEN=EMPTY_DIR`, otherwise GDAL lists a directory on every tile open.
- From R, `terra::rast("/vsicurl/<url>")` and `extract` work the same way.

## Caveats

- These are model predictions for a 250 m or 1 km cell, not measurements at the farm. Local differences from management, erosion or fertiliser are not in them. Say so when reporting values.
- Prediction intervals are wide, often wider than the differences between nearby farms. When the decision depends on the value, report the interval as well (`--stat Q0.05` and `Q0.95`).
- Urban areas, water, permanent ice and bare rock are masked, so points in towns come back NaN. Report them. Do not fill them in.
- Topsoil predictions (0–30 cm) are better supported than deep layers, which rest on fewer profiles.

## Deliver

Return the output path, properties, depths, units, statistic, resolution, source and retrieval date, plus missing-value counts. Save mean, lower-bound and upper-bound runs to separate files: their column names are identical and do not encode the statistic. If merging them, suffix columns with the statistic.

## Cite

Poggio L et al. (2021). SoilGrids 2.0: producing soil information for the globe with quantified spatial uncertainty. SOIL 7, 217–240. https://doi.org/10.5194/soil-7-217-2021. Data: ISRIC – World Soil Information, CC BY 4.0, https://files.isric.org/soilgrids/latest/
