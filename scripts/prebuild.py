# /// script
# requires-python = ">=3.12"
# dependencies = ["xarray", "zarr>=3", "icechunk", "dask", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py", "pandas", "pyarrow", "rasterio", "numpy"]
# ///
"""Fetch every source once for a published set of points and write the tables an agent can read
from GitHub when its network blocks the data stores.

    uv run scripts/prebuild.py prebuilt/tricot.toml build/prebuilt [--fresh] [--limit 500]

Writes into the output folder, named after the config file:
  <name>-static.parquet   one row per site: its keys, point_id, coordinates, date, weather window, elevation and soil
  <name>-weather.parquet  one row per point_id and date: every daily variable
  <name>.json             when it was built, from what, and the dates each store covered

Sites that share coordinates share a point_id, so each location is fetched and stored once.
Files already in the output folder are reused: only locations and days without values are fetched,
so a rerun picks up new sites, days the stores have published since, and whatever a stopped run left.
The tables are saved after every read.
--fresh ignores them. Use it after changing a source or its options."""

import argparse
import importlib.util
import json
import os
import tempfile
import time
import tomllib
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).parents[1]
STATIC = ["elevation", "soilgrids-soil"]
# value columns each weather skill returns; None is the skill's own default list
WEATHER = {"chirps-rainfall": ["precip_mm"], "chirts-temperature": ["tmax_c", "tmin_c"], "agera5-climate": None}
DAYS_PER_READ = 200_000  # point-days per weather read: bounds memory and what a failed read loses
POINTS_PER_READ = 2_000  # locations per elevation and soil read


def load(skill: str):
    path = ROOT / "skills" / skill / "scripts" / "fetch.py"
    spec = importlib.util.spec_from_file_location(skill.replace("-", "_") + "_fetch", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def retry(fn, *args, **kwargs):
    """Stores drop connections now and then; a ValueError is our own mistake and is not retried."""
    for wait in (10, 60, None):
        try:
            return fn(*args, **kwargs)
        except ValueError:
            raise
        except Exception as exc:
            if wait is None:
                raise
            print(f"  read failed ({exc}); again in {wait} s", flush=True)
            time.sleep(wait)


def point_id(lat, lon) -> np.ndarray:
    """A location's id: its coordinates to 5 decimals packed in one integer, so it never changes between builds."""
    return np.round((np.asarray(lat) + 90) * 1e5).astype("int64") * 100_000_000 + np.round((np.asarray(lon) + 180) * 1e5).astype("int64")


def coordinates(pid) -> tuple[np.ndarray, np.ndarray]:
    pid = np.asarray(pid, dtype="int64")
    return pid // 100_000_000 / 1e5 - 90, pid % 100_000_000 / 1e5 - 180


def read_sites(cfg: dict, limit: int | None) -> pd.DataFrame:
    """The points table with its keys, lat, lon, date (day 0, NaT if none) and point_id (NA without usable coordinates)."""
    src = cfg["points"]
    if src.startswith("http"):
        src, _ = urllib.request.urlretrieve(src, Path(tempfile.mkdtemp()) / ("points" + Path(src).suffix))
    columns = [*cfg["keys"], cfg["lat"], cfg["lon"], cfg["date"]]
    sites = pd.read_csv(src, usecols=columns, dtype=dict.fromkeys(cfg["keys"], str)) if str(src).endswith(".csv") else pd.read_parquet(src, columns=columns)
    sites = sites[columns].rename(columns={cfg["lat"]: "lat", cfg["lon"]: "lon", cfg["date"]: "date"}).head(limit)
    if sites.duplicated(cfg["keys"]).any():
        raise ValueError(f"{cfg['keys']} do not identify the rows of {cfg['points']}")
    sites["lat"], sites["lon"] = pd.to_numeric(sites.lat), pd.to_numeric(sites.lon)
    sites["date"] = pd.to_datetime(sites.date).astype("datetime64[s]")
    ok = (sites.lat.abs() <= 90) & (sites.lon.abs() <= 180)  # False for blanks too
    sites["point_id"] = pd.Series(point_id(sites.lat.where(ok, 0), sites.lon.where(ok, 0)), index=sites.index, dtype="Int64").where(ok)
    return sites


def previous(path: Path, fresh: bool) -> pd.DataFrame | None:
    return None if fresh or not path.exists() else pd.read_parquet(path)


def write(df: pd.DataFrame, path: Path, info: dict) -> None:
    """Parquet with dates as dates, and the build record in the file's metadata as well as in the JSON beside it."""
    table = pa.Table.from_pandas(df, preserve_index=False)
    for i, field in enumerate(table.schema):
        if pa.types.is_timestamp(field.type):
            table = table.set_column(i, field.name, table.column(i).cast(pa.date32()))
    table = table.replace_schema_metadata({"environment-data": json.dumps(info)})
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, path.with_suffix(".tmp"), compression="zstd")
    path.with_suffix(".tmp").replace(path)  # never leave a half-written file for the next run to reuse


def fetch_static(pids: np.ndarray, old: pd.DataFrame | None, mods: dict, save) -> pd.DataFrame:
    """Elevation and soil per point_id. A location is read once, or again in each build while it has no values at all."""
    parts = []
    if old is not None:
        old = old[old.point_id.isin(pids)].drop_duplicates("point_id")
        parts.append(old[old.drop(columns="point_id").notna().any(axis=1)])
    new = np.setdiff1d(pids, parts[0].point_id if parts else [])
    soil = mods["soilgrids-soil"]
    print(f"static: {len(pids) - len(new):,} locations kept, {len(new):,} to read", flush=True)
    out = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame({"point_id": pd.Series(dtype="int64")})
    for i in range(0, len(new), POINTS_PER_READ):
        ids = new[i:i + POINTS_PER_READ]
        lat, lon = coordinates(ids)
        pts = pd.DataFrame({"id": ids.astype(str), "lat": lat, "lon": lon})
        elevation = retry(mods["elevation"].fetch, pts)
        layers = retry(soil.fetch, pts, soil.DEFAULT_PROPS.split(","), soil.DEFAULT_DEPTHS.split(","))
        out = pd.concat([out, pd.concat([pd.DataFrame({"point_id": ids}), elevation.drop(columns="id"), layers.drop(columns="id")], axis=1)], ignore_index=True)
        save(out)  # after every read, so a run that is stopped loses one read at most
        print(f"  {min(i + POINTS_PER_READ, len(new)):,} of {len(new):,}", flush=True)
    save(out)
    return out


def point_days(sites: pd.DataFrame, before: int, after: int) -> pd.DataFrame:
    """Every location and day some site's window needs, once."""
    s = sites.dropna(subset=["point_id", "date"])
    days = s.date.values.astype("datetime64[D]")[:, None] + np.arange(-before, after + 1)
    need = pd.DataFrame({"point_id": np.repeat(s.point_id.to_numpy("int64"), days.shape[1]), "date": days.ravel().astype("datetime64[s]")})
    return need.drop_duplicates().sort_values(["point_id", "date"], ignore_index=True)  # sorted by place, so a read stays within few chunks


def fetch_weather(need: pd.DataFrame, old: pd.DataFrame | None, mods: dict, info: dict, save) -> pd.DataFrame:
    """Daily variables per point_id and date. Days that already hold a value are kept; the rest are read where the store has them."""
    wx = need
    if old is not None:
        wx = need.merge(old.assign(date=pd.to_datetime(old.date).astype("datetime64[s]")), how="left", on=["point_id", "date"])

    def filled() -> pd.DataFrame:
        """The rows and columns that hold a value: an empty row is a day no store had yet, an empty column a source never read."""
        values = wx.drop(columns=["point_id", "date"]).dropna(axis=1, how="all")
        return wx.loc[values.notna().any(axis=1), ["point_id", "date", *values.columns]]

    for skill, columns in WEATHER.items():
        mod, source = mods[skill], info["sources"].setdefault(skill, {})
        try:
            times = retry(mod.open_store).indexes["time"].normalize()
        except SystemExit as exc:  # AgERA5 without a CDS key
            source["skipped"] = str(exc)
            print(f"{skill}: skipped, {exc}", flush=True)
            continue
        columns = columns or mod.DEFAULT.split(",")
        for c in columns:
            if c not in wx:
                wx[c] = np.float32(np.nan)
        source |= {"columns": columns, "store_first_day": str(times[0].date()), "store_last_day": str(times[-1].date())}
        todo = np.flatnonzero((wx[columns].isna().all(axis=1) & wx.date.between(times[0], times[-1])).values)
        print(f"{skill}: {len(todo):,} point-days to read, store ends {times[-1].date()}", flush=True)
        where = [wx.columns.get_loc(c) for c in columns]
        for i in range(0, len(todo), DAYS_PER_READ):
            rows = todo[i:i + DAYS_PER_READ]
            lat, lon = coordinates(wx.point_id.values[rows])
            pts = pd.DataFrame({"id": rows.astype(str), "lat": lat, "lon": lon, "date": wx.date.values[rows].astype("datetime64[D]").astype(str)})
            got = retry(mod.fetch, pts, days=0)  # one day per row: any mix of locations and dates in a single read
            wx.iloc[got.id.astype(int).values, where] = got[columns].values
            save(filled())  # after every read, so a run that is stopped loses one read at most
            print(f"  {min(i + DAYS_PER_READ, len(todo)):,} of {len(todo):,}", flush=True)
    save(filled())
    return wx


def build(config: Path, out: Path, fresh: bool = False, limit: int | None = None, mods: dict | None = None) -> dict:
    cfg, name = tomllib.loads(config.read_text()), config.stem
    mods = mods or {s: load(s) for s in [*STATIC, *WEATHER]}
    sites = read_sites(cfg, limit)
    before, after = cfg.get("before", 0), cfg["after"]
    info = {
        "point_set": name, "built": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "points": cfg["points"],
        "code": f"https://github.com/AgrDataSci/environment-data/tree/{os.environ.get('GITHUB_SHA', 'main')}",
        "weather_window_days": [-before, after], "sites": len(sites),
        "sites_with_coordinates": int(sites.point_id.notna().sum()),
        "sites_with_coordinates_and_date": int((sites.point_id.notna() & sites.date.notna()).sum()),
        "sources": {},
    }
    names = {"lat": cfg["lat"], "lon": cfg["lon"], "date": cfg["date"]}
    static_path, weather_path = out / f"{name}-static.parquet", out / f"{name}-weather.parquet"

    def save_static(per_point: pd.DataFrame) -> None:
        has = sites.point_id.notna() & sites.date.notna()
        table = sites.assign(weather_start=(sites.date - pd.Timedelta(days=before)).where(has), weather_end=(sites.date + pd.Timedelta(days=after)).where(has))
        table = table[[*cfg["keys"], "point_id", "lat", "lon", "date", "weather_start", "weather_end"]]
        table = table.merge(per_point.astype({"point_id": "Int64"}), how="left", on="point_id").rename(columns=names)
        info["locations"] = len(per_point)
        write(table, static_path, info)

    old = previous(static_path, fresh)
    if old is not None:
        fixed = [*cfg["keys"], *names.values(), "weather_start", "weather_end"]
        old = old.dropna(subset="point_id").drop(columns=fixed, errors="ignore").astype({"point_id": "int64"})
    pids = np.unique(sites.point_id.dropna().to_numpy("int64"))
    per_point = fetch_static(pids, old, mods, save_static)

    def save_weather(wx: pd.DataFrame) -> None:
        info["point_days"] = len(wx)
        write(wx, weather_path, info)

    fetch_weather(point_days(sites, before, after), previous(weather_path, fresh), mods, info, save_weather)
    save_static(per_point)  # again, so both files carry the finished record
    (out / f"{name}.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("config", type=Path), p.add_argument("out", type=Path)
    p.add_argument("--fresh", action="store_true", help="ignore tables already in the output folder")
    p.add_argument("--limit", type=int, help="only the first rows of the points table, to try a build")
    a = p.parse_args()
    print(json.dumps(build(a.config, a.out, a.fresh, a.limit), indent=2))
