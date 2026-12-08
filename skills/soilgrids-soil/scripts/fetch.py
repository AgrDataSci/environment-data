# /// script
# requires-python = ">=3.12"
# dependencies = ["rasterio", "numpy", "pandas", "pyarrow", "xarray", "zarr>=3", "fsspec", "aiohttp", "dask"]
# ///
"""SoilGrids 2.0 soil properties for points, as 1 km means or at 250 m. One row per point, one column per property and depth.

    uv run fetch.py points.csv soil.parquet [--props clay,sand,soc] [--depths 0-5cm,5-15cm]
    uv run fetch.py points.csv soil-q05.parquet --res 250 --stat Q0.05

points.csv needs columns id, lat, lon. Writes CSV if out ends in .csv, else parquet. Values are in conventional units (see SKILL.md).
1 km, the default, reads the lon/lat Zarr copy of ISRIC's 1 km means, the store the environment-data MCP server reads.
250 m reads ISRIC's own files, with prediction intervals."""

import argparse
from concurrent.futures import ThreadPoolExecutor

import aiohttp
import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from rasterio.env import Env
from rasterio.warp import transform

# ISRIC's 1 km means regridded to a 1/120° lon/lat grid, in conventional units; pinned to one commit
STORE = "https://huggingface.co/datasets/CGIAR-CDH/soilgrids-v2-1km/resolve/4e1f8cf7094f35daf62d2b527a5eb4ad3bdf769b/soilgrids-v2-1km.zarr"
STORE_PROPS = ["clay", "sand", "silt", "soc", "nitrogen", "phh2o", "cec", "bdod", "cfvo", "wv0010", "wv0033", "wv1500"]
STORE_DEPTHS = {"0-5cm": 2.5, "5-15cm": 10.0, "15-30cm": 22.5, "30-60cm": 45.0, "60-100cm": 80.0}  # the store's depth is the layer's midpoint
VRT = "/vsicurl/https://files.isric.org/soilgrids/latest/data/{p}/{p}_{d}_{s}.vrt"  # 250 m
# 250 m: stored integers / factor = conventional unit
FACTOR = {"bdod": 100, "cec": 10, "cfvo": 10, "clay": 10, "sand": 10, "silt": 10,
          "nitrogen": 100, "phh2o": 10, "soc": 10, "ocd": 10, "ocs": 10}
DEPTHS = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]
STATS = ["mean", "Q0.05", "Q0.5", "Q0.95"]
DEFAULT_PROPS = "clay,sand,silt,soc,nitrogen,phh2o,cec,bdod,cfvo"
DEFAULT_DEPTHS = "0-5cm,5-15cm,15-30cm"
GDAL = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2)
HOSTS = ["huggingface.co"]  # what a firewall must allow for 1 km, plus the download host it redirects to (scripts/check.py names it)
HOSTS_250 = ["files.isric.org"]
THREADS = 32  # reads wait on the network, not the CPU


def open_store() -> xr.Dataset:
    return xr.open_zarr(STORE, consolidated=True, chunks={}, storage_options={"client_kwargs": {"trust_env": True}})


def read_1km(points: pd.DataFrame, props: list[str], depths: list[str]) -> dict[str, np.ndarray]:
    """The store cell each point falls in, one array per property and depth."""
    ds = open_store()
    idx = {}
    for col in ("lat", "lon"):  # -1 when off the grid or blank; it reads the last cell, then is masked
        half = abs(float(ds[col][1] - ds[col][0])) / 2 + 1e-5  # slack: the store rounds its coordinates, and a point on a cell edge must not fall off the grid
        idx[col] = xr.DataArray(ds.indexes[col].get_indexer(points[col], method="nearest", tolerance=half), dims="pt")
    sub = ds[props].sel(depth=[STORE_DEPTHS[d] for d in depths]).isel(idx).compute(num_workers=THREADS)
    on_grid = ((idx["lat"] >= 0) & (idx["lon"] >= 0)).values
    return {f"{p}_{d.replace('-', '_')}": np.where(on_grid, sub[p].sel(depth=STORE_DEPTHS[d]).values, np.nan).astype("float32") for p in props for d in depths}


def layer(prop: str, depth: str, stat: str, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    v = np.full(len(lat), np.nan, dtype="float32")
    ok = np.isfinite(lat) & np.isfinite(lon)  # blank coordinates stay NaN
    if not ok.any():
        return v
    # GDAL's block and /vsicurl caches already stop points sharing a strip from refetching it
    with Env(**GDAL), rasterio.open(VRT.format(p=prop, d=depth, s=stat)) as r:
        xs, ys = transform("EPSG:4326", r.crs, lon[ok], lat[ok])
        v[ok] = [s[0] for s in r.sample(zip(xs, ys))]
        return np.where(v == r.nodata, np.nan, v) / FACTOR[prop]


def validate_points(points: pd.DataFrame) -> pd.DataFrame:
    """Unique ids so outputs join cleanly; WGS84 ranges catch swapped or projected coordinates."""
    if missing := {"id", "lat", "lon"} - set(points.columns):
        raise ValueError(f"points need columns id, lat, lon; missing {sorted(missing)}")
    points = points.reset_index(drop=True)
    points = points.assign(lat=pd.to_numeric(points.lat), lon=pd.to_numeric(points.lon))
    if points.id.isna().any() or points.id.duplicated().any():
        raise ValueError("points need unique, non-empty ids")
    for col, limit in (("lat", 90), ("lon", 180)):
        if len(bad := points.id[points[col].abs() > limit]):
            raise ValueError(f"{col} outside ±{limit} for ids {bad.tolist()}")
    return points


def read_250(points: pd.DataFrame, props: list[str], depths: list[str], stat: str) -> dict[str, np.ndarray]:
    # ocs (carbon stock) exists only for 0-30cm
    jobs = list(dict.fromkeys((p, "0-30cm" if p == "ocs" else d) for p in props for d in depths))
    lat, lon = points.lat.to_numpy(float), points.lon.to_numpy(float)
    with ThreadPoolExecutor(min(THREADS, len(jobs))) as ex:  # each layer opens its own 6 MB VRT; network-bound
        cols = ex.map(lambda j: layer(*j, stat, lat, lon), jobs)
        return {f"{p}_{d.replace('-', '_')}": c for (p, d), c in zip(jobs, cols)}


def fetch(points: pd.DataFrame, props: list[str], depths: list[str], stat: str = "mean", res: int = 1000) -> pd.DataFrame:
    """1 km means from the Zarr copy (res 1000), or ISRIC's 250 m files with any statistic (res 250)."""
    points = validate_points(points)
    if res not in (1000, 250):
        raise ValueError("res is 1000 or 250")
    known_props, known_depths, known_stats = (STORE_PROPS, list(STORE_DEPTHS), ["mean"]) if res == 1000 else (list(FACTOR), DEPTHS, STATS)
    if bad := (set(props) - set(known_props)) | (set(depths) - set(known_depths)) | ({stat} - set(known_stats)):
        raise ValueError(f"unknown at {res} m: {sorted(bad)}; properties {', '.join(known_props)}; depths {', '.join(known_depths)}; "
                         f"stats {', '.join(known_stats)}" + ("; 250 m has ocd, ocs, 100-200cm and prediction intervals" if res == 1000 else ""))
    hosts = HOSTS if res == 1000 else HOSTS_250
    try:
        out = read_1km(points, props, depths) if res == 1000 else read_250(points, props, depths, stat)
    except (OSError, aiohttp.ClientError) as exc:  # a block, or a 404 if the store moved; check.py tells which
        raise ConnectionError(f"could not read {', '.join(hosts)} ({exc}). If the network blocks it, run scripts/check.py, then see 'If the script cannot run' in this skill's SKILL.md") from None
    return pd.DataFrame({"id": points.id.values, **out})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("points"), p.add_argument("out")
    p.add_argument("--props", default=DEFAULT_PROPS, help="comma-separated; see SKILL.md for what each resolution holds")
    p.add_argument("--depths", default=DEFAULT_DEPTHS, help=f"comma-separated from {', '.join(DEPTHS)} (100-200cm at 250 m only)")
    p.add_argument("--stat", default="mean", choices=STATS, help="anything but the mean needs --res 250")
    p.add_argument("--res", type=int, default=1000, choices=[1000, 250], help="1000 (default): 1 km means; 250: 250 m, with prediction intervals")
    a = p.parse_args()
    out = fetch(pd.read_csv(a.points, dtype={"id": str}), a.props.split(","), a.depths.split(","), a.stat, a.res)
    out.to_csv(a.out, index=False) if a.out.endswith(".csv") else out.to_parquet(a.out, index=False, compression="zstd")
    empty = out.drop(columns="id").isna().all(axis=1)
    print(f"{len(out)} points, {out.shape[1] - 1} layers ({a.stat}, {a.res} m) -> {a.out}")
    if empty.any():
        ids = list(out.id[empty])
        print(f"{len(ids)} points with no soil data (water, urban, bare rock or off-grid): {ids[:20]}{' ...' if len(ids) > 20 else ''}")
