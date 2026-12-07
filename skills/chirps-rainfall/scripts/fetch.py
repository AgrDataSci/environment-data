# /// script
# requires-python = ">=3.12"
# dependencies = ["xarray", "zarr>=3", "icechunk", "dask", "pandas", "pyarrow", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py"]
# ///
"""Daily CHIRPS v3 rainfall for points. One row per point and day, mm.

    uv run fetch.py points.csv out.parquet --start 2020-01-01 [--end 2025-12-31]
    uv run fetch.py points.csv out.parquet --date-col planting_date --days 100
    uv run fetch.py points.csv out.parquet --start 2020-01-01 --chc

points.csv needs columns id, lat, lon. Writes CSV if out ends in .csv, else parquet. end defaults to the latest day in the store.
With --date-col each point gets its own window, from its date (day 0) to --days later.
If the S3 store is unreachable it stops, saying how long the CHC server's yearly NetCDF files would take. --chc lets it
read them instead."""

import argparse
import os
import sys
import warnings

import aiohttp
import fsspec
import icechunk
import numpy as np
import pandas as pd
import xarray as xr
from aiohttp_retry import ExponentialRetry, RetryClient

STORE = ("dynamical-ucsb-chc-chirps", "ucsb-chc-chirps-analysis-final/v0.1.0.icechunk")
HOSTS = ["dynamical-ucsb-chc-chirps.s3.us-west-2.amazonaws.com"]  # what a firewall must allow
FALLBACK = ["data.chc.ucsb.edu"]  # or this, the producer's own server
CHC = "https://data.chc.ucsb.edu/products/CHIRPS/v3.0/daily/final/rnl/netcdf/byYear/"
NETWORK = (OSError, aiohttp.ClientError, icechunk.StorageError)
THREADS = int(os.environ.get("FETCH_THREADS", 32))  # reads wait on the network, not the CPU; fewer use less memory
CHC_SECONDS = 20  # per point-year from the CHC server, which allows a few requests a second


def open_store() -> xr.Dataset:
    storage = icechunk.s3_storage(bucket=STORE[0], prefix=STORE[1], region="us-west-2", anonymous=True)
    session = icechunk.Repository.open(storage).readonly_session("main")
    # Dask pieces the size of the store's chunks. chunks={} would take its shards instead, 3 GB each once unpacked, and
    # load a whole one for every year a point needs: slow, and more memory than a small machine has.
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "The specified chunks separate the stored chunks")  # it takes a shard for a chunk
        return xr.open_zarr(session.store, consolidated=False, chunks={"time": 365, "latitude": 60, "longitude": 60})


async def chc_client(**_):
    # data.chc.ucsb.edu answers 429 above a few requests a second; back off and retry
    retry = ExponentialRetry(attempts=10, start_timeout=0.5, statuses={429, 502, 503, 504})
    return RetryClient(client_session=aiohttp.ClientSession(trust_env=True), retry_options=retry)


def open_chc(points: pd.DataFrame, days: int | None) -> xr.Dataset:
    """The years the points need from the CHC server's yearly NetCDF files (chunked, so only the needed chunks are read).

    CHIRPS v3 final, ERA5-disaggregated ('rnl'): the product the S3 store holds. Returned in the S3 store's names and units."""
    fs = fsspec.filesystem("https", get_client=chc_client)
    day0 = pd.to_datetime(points.date)
    last = (day0.max() + pd.Timedelta(days=days)).year if days is not None else pd.Timestamp.now().year
    listed = set(fs.ls(CHC, detail=False))  # years not yet published are left out; select_daily reports the gap
    urls = [u for y in range(day0.min().year, last + 1) if (u := f"{CHC}chirps-v3.0.rnl.{y}.days_p05.nc") in listed]
    if not urls:
        raise ValueError(f"no CHIRPS files on {FALLBACK[0]} for {day0.min().year} to {last}")
    ds = xr.concat([xr.open_dataset(fs.open(u, block_size=2**20), engine="h5netcdf", chunks={}) for u in urls], "time")
    return (ds.precip / 86400).to_dataset(name="precipitation_surface")  # mm/day -> kg m-2 s-1, as on S3


def chc_offer(points: pd.DataFrame, days: int | None) -> str:
    """What reading the CHC server instead would cost, and the choices, for the message of a blocked store."""
    located = points[points.lat.notna() & points.lon.notna()]
    day0 = pd.to_datetime(located.date)
    last = day0 + pd.to_timedelta(days, "D") if days is not None else pd.Series(pd.Timestamp.now(), index=day0.index)
    point_years = int((last.dt.year - day0.dt.year + 1).sum())
    minutes = point_years * CHC_SECONDS / 60
    when = "under a minute" if minutes < 1 else f"about {minutes:.0f} minutes" if minutes < 90 else f"about {minutes / 60:.0f} hours"
    return (f"The same data is on {FALLBACK[0]}, the producer's own server, but it is slow: {when} for this request "
            f"({point_years} point-years; points close together cost less). If the environment-data MCP server is connected, use it instead. "
            f"If not, run again with --chc (chc=True in fetch) to read {FALLBACK[0]}; over 10 minutes, ask the user first. "
            "See 'If the script cannot run' in this skill's SKILL.md.")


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


def periods(points: pd.DataFrame, start, end, days) -> tuple[pd.DataFrame, int | None]:
    """Each point's day 0 in `date`, and the days after it: one period for all (start, end), or each point's own date and days."""
    if days is None:
        if start is None:
            raise ValueError("give start, or days with a date column in points")
        days = (pd.Timestamp(end) - pd.Timestamp(start)).days if end else None  # None: to the store's last day
        return points.assign(date=start), days
    if "date" not in points:
        raise ValueError("a window per point needs a date column")
    points = points[pd.to_datetime(points.date).notna()].reset_index(drop=True)  # no date, no window
    if points.empty:
        raise ValueError("no point has a date")
    return points, days


def select_daily(ds, points, days, lat, lon):
    """Nearest cell per point, from its `date` (day 0) to `days` later, or to the store's last day if days is None.

    One vectorised read, so dask fetches each chunk once and in parallel. Off-grid points stay NaN; nearest alone would snap them to the edge cell."""
    times = ds.indexes["time"].normalize()
    day0 = pd.to_datetime(points.date).dt.normalize().values
    days = (times[-1] - day0.min()).days if days is None else days
    want = day0[:, None] + np.arange(max(days, 0) + 1) * np.timedelta64(1, "D")
    ti = times.get_indexer(want.ravel()).reshape(want.shape)
    if days < 0 or (ti < 0).any():  # else the store silently returns a shorter series
        raise ValueError(f"dates must be ordered and within {times[0].date()} to {times[-1].date()}; "
                         f"not so for ids {points.id[(ti < 0).any(axis=1)].tolist()}")
    idx = {}
    for col, name in (("lat", lat), ("lon", lon)):  # -1 when off grid or missing; it reads the last cell, then is masked
        half = abs(float(ds[name][1] - ds[name][0])) / 2 + 1e-6  # slack: points on a cell edge must not round off grid
        near = ds.indexes[name].get_indexer(points[col], method="nearest", tolerance=half)
        idx[name] = xr.DataArray(near, dims="pt", coords={"pt": points.id.values})
    one = (day0 == day0[0]).all()  # one period for all: a plain slice is far cheaper than a per-point time index
    idx["time"] = slice(ti[0, 0], ti[0, -1] + 1) if one else xr.DataArray(ti, dims=("pt", "day"))
    # num_workers given to this read alone: dask.config.set is shared by every thread, so a server running several reads
    # at once would mix up their thread counts
    sub = ds.isel(idx).compute(num_workers=THREADS)
    if one:
        sub = sub.assign_coords(day=("time", np.arange(days + 1))).swap_dims(time="day").transpose("pt", "day")
    keep = (idx[lat] >= 0) & (idx[lon] >= 0)
    return sub.where(keep).assign_coords({n: sub[n].where(keep) for n in (lat, lon)})


def cli_points(p: argparse.ArgumentParser, a: argparse.Namespace) -> pd.DataFrame:
    """One period for all points (--start), or a window per point (--date-col with --days)."""
    if bool(a.start) == bool(a.date_col) or (a.date_col and (a.days is None or a.end)):
        p.error("give --start [--end] for one period, or --date-col with --days for a window per point")
    points = pd.read_csv(a.points, dtype={"id": str})
    if a.date_col and a.date_col != "date":
        if a.date_col not in points:
            p.error(f"no column {a.date_col} in {a.points}")
        points = points.drop(columns="date", errors="ignore").rename(columns={a.date_col: "date"})
    return points


def daily(ds: xr.Dataset, points: pd.DataFrame, days: int | None) -> pd.DataFrame:
    sub = select_daily(ds.precipitation_surface, points, days, "latitude", "longitude")
    df = (sub * 86400).to_dataframe(name="precip_mm").reset_index()  # kg m-2 s-1 -> mm/day
    df["date"] = df.time.dt.date
    df = df.rename(columns={"pt": "id", "latitude": "cell_lat", "longitude": "cell_lon"})
    return df[["id", "date", "day", "precip_mm", "cell_lat", "cell_lon"]].astype({"precip_mm": "float32"})


def fetch(points: pd.DataFrame, start: str | None = None, end: str | None = None, days: int | None = None, chc: bool = False) -> pd.DataFrame:
    """One period for all points (start, end), or with days a window per point from its `date` column.

    chc: if the store is blocked, read the CHC server instead, which is far slower. Without it a blocked store stops the read."""
    keep_day = days is not None
    points, days = periods(validate_points(points), start, end, days)
    try:
        out = daily(open_store(), points, days)
    except NETWORK as exc:  # a block, or a 404 if the store moved; check.py tells which
        if not chc:  # the slow server only when asked for: the MCP server, if connected, is much faster
            raise ConnectionError(f"could not read {HOSTS[0]} ({exc}). If the network blocks it, run scripts/check.py. {chc_offer(points, days)}") from None
        print(f"could not read {HOSTS[0]} ({exc}); reading {FALLBACK[0]} instead, as --chc allows", file=sys.stderr)
        try:
            out = daily(open_chc(points, days), points, days)
        except NETWORK as exc:
            raise ConnectionError(f"could not read {HOSTS[0]} or {FALLBACK[0]} ({exc}). If the network blocks them, run scripts/check.py, then see 'If the script cannot run' in this skill's SKILL.md") from None
    return out if keep_day else out.drop(columns="day")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("points"), p.add_argument("out"), p.add_argument("--start"), p.add_argument("--end")
    p.add_argument("--date-col", help="column with one date per point, such as the planting date")
    p.add_argument("--days", type=int, help="days to fetch after each point's date; 100 gives days 0 to 100")
    p.add_argument("--chc", action="store_true", help="if the S3 store is blocked, read the CHC server instead (about 20 s per point-year, so slow)")
    a = p.parse_args()
    points = cli_points(p, a)
    out = fetch(points, a.start, a.end, a.days, chc=a.chc)
    out.to_csv(a.out, index=False) if a.out.endswith(".csv") else out.to_parquet(a.out, index=False, compression="zstd")
    sea = out.groupby("id").precip_mm.apply(lambda s: s.isna().all())
    print(f"{out.id.nunique()} points, {out.date.min()} to {out.date.max()}, {len(out):,} rows -> {a.out}")
    if sea.any():
        print(f"all-NaN (missing coordinates, outside coverage or source nodata): {list(sea[sea].index)}")
    if nodate := sorted(set(points.id) - set(out.id)):
        print(f"no date, so no window fetched: {nodate}")
