# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=1.21,<3", "xarray", "zarr>=3", "icechunk", "dask", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py", "pandas", "pyarrow", "rasterio", "numpy"]
# ///
"""The skills as an MCP server, for agents whose own network blocks the data stores: the server fetches, the agent asks.

    uv run mcp/server.py           on this machine, over stdio (Claude Code, Claude Desktop)
    uv run mcp/server.py --http    over HTTP at http://HOST:PORT/mcp, to host anywhere and add as a connector

Every tool calls the fetch() of a skill and returns text: where the values come from, then CSV. A table too large for
a chat message is saved as a Parquet file for an hour, and the answer gives a summary and where to get the file.
Settings are environment variables, so the same file runs on a laptop, a container or a hosted space:

  HOST, PORT        where --http listens (127.0.0.1, 8000)
  MCP_PATH          path of the endpoint (/mcp); an unguessable path keeps a public server to those who know it
  PUBLIC_URL        the address users reach the server at, for the links to saved files (https://my-server.example)
  CDSAPI_KEY        turns on the AgERA5 variables
  MAX_POINTS        points per call (200)
  MAX_VALUES        values, rows times columns, a call returns in its message (3000); a larger table goes to a file
  MAX_POINT_DAYS    point-days a call reads from a weather store (1500000); a read of that size takes minutes
  MAX_READS         store reads running at once, across all calls (2); each holds hundreds of MB, so more need more memory"""

import argparse
import asyncio
import functools
import importlib.util
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import aiohttp
import anyio
import numpy as np
import pandas as pd
import xarray as xr
from pydantic import BaseModel, Field

ROOT = Path(__file__).parents[1]
MAX_POINTS = int(os.environ.get("MAX_POINTS", 200))
MAX_VALUES = int(os.environ.get("MAX_VALUES", 3000))  # about 10,000 tokens of CSV
MAX_POINT_DAYS = int(os.environ.get("MAX_POINT_DAYS", 1_500_000))
READS = anyio.CapacityLimiter(int(os.environ.get("MAX_READS", 2)))  # further reads wait their turn rather than run the host out of memory
HOST, PORT, PATH = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", 8000)), os.environ.get("MCP_PATH", "/mcp")
# Where users reach the server, for links to saved files. A Hugging Face space says its own; without one, a file is given as a path.
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or ("https://" + os.environ["SPACE_HOST"] if "SPACE_HOST" in os.environ else "")).rstrip("/")
FILES = Path(tempfile.gettempdir()) / "environment-data-files"  # tables too large for a message
KEEP_SECONDS, KEEP_BYTES = 3600, 500_000_000  # a file is deleted after an hour, and the oldest go first when the folder is full

# what each skill returns; the units and grids are those of its SKILL.md
SOURCES = {
    "chirps-rainfall": ("CHIRPS v3 daily rainfall, 0.05° grid, 1981 onward", {"precip_mm": "mm/day"}),
    "chirts-temperature": ("CHIRTS-ERA5 daily temperature, 0.05° grid, 1981 onward", {"tmax_c": "°C", "tmin_c": "°C"}),
    "agera5-climate": ("AgERA5 daily reanalysis, 0.1° grid", {"srad": "MJ/m²/day", "rhmax": "%", "rhmin": "%", "wind": "m/s at 10 m", "et0": "mm/day", "vpd": "hPa"}),
    "elevation": ("Copernicus DEM GLO-90, 90 m, a surface model", {"elevation_m": "m"}),
    "soilgrids-soil": ("SoilGrids 2.0, the 1 km means on a 1/120° grid", {"clay": "%", "sand": "%", "silt": "%", "soc": "g/kg", "nitrogen": "g/kg", "phh2o": "pH", "cec": "cmol(c)/kg", "bdod": "kg/dm³", "cfvo": "vol %", "wv0010": "vol %", "wv0033": "vol %", "wv1500": "vol %"}),
}
# Soil comes from the 1 km lon/lat Zarr copy of the ISRIC means that the soilgrids-soil skill documents ("Regional reads
# at 1 km"), pinned to one commit. The 250 m files are left to the skill's script.
SOIL_STORE = "https://huggingface.co/datasets/aaguilar90/soilgrids-v2-1km/resolve/4e1f8cf7094f35daf62d2b527a5eb4ad3bdf769b/soilgrids-v2-1km.zarr"
SOIL_DEPTHS = {"0-5cm": 2.5, "5-15cm": 10.0, "15-30cm": 22.5, "30-60cm": 45.0, "60-100cm": 80.0}  # the store's depth is the layer's midpoint
SOIL_PROPS = ["clay", "sand", "silt", "soc", "nitrogen", "phh2o", "cec", "bdod", "cfvo"]  # the default; the water contents are asked for by name
SOIL_TOP = ["0-5cm", "5-15cm", "15-30cm"]
SOIL = ("These are model predictions averaged over a cell of about 1 km, not measurements at the farm. The store was regridded from "
        "ISRIC's projection by nearest neighbour, so a point can hold the value of the neighbouring ISRIC cell. Means only: no prediction interval.")
WEATHER = [s for s in SOURCES if s not in ("elevation", "soilgrids-soil")]
TOTALS = {"precip_mm", "et0"}  # summed over a month or period; every other daily variable is averaged
GRIDDED = "Values are gridded estimates for the cell a point falls in, not station readings or measurements at the point."

INSTRUCTIONS = f"""Daily weather, elevation and soil for points such as farms and trial sites, fetched by this server so the client needs no access to the data stores. It is the environment layer of maniva.

- If the environment-data skill scripts run here and reach their stores, use them instead: they do more. This server is for when they cannot.
- Points are WGS84 decimal degrees with a unique id each. Never shift or guess coordinates to obtain values.
- {GRIDDED} Report the source, grid, units, dates and retrieval date each result states, and the points and days without values. Never estimate or fill in a value.
- Before reporting values, call source_notes for the source: it gives the caveats and what to cite. Never invent a DOI, licence or date.
- A result holds at most {MAX_VALUES:,} values, rows times columns. A larger table is saved as a Parquet file kept for an hour: the result gives its address and shows a summary or the first rows. Give the user that address. Do not ask again in smaller pieces to read the whole table.
- Write maniva and tricot in lowercase, always. tricot stands for triadic comparison of technology options."""

# Stateless and JSON: each call is one request and one answer, so the server runs behind any proxy. Saved files are on
# this machine's disk, so run one copy of the server: a second would not hold the files the first one linked to.
# Both generations of the MCP package are served, as some hosts pin the older one (Gradio does, on a Hugging Face space).
ABOUT = dict(instructions=INSTRUCTIONS, website_url="https://github.com/AgrDataSci/environment-data")
HTTP = dict(streamable_http_path=PATH, stateless_http=True, json_response=True)
try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    server = MCPServer("environment-data", title="maniva environment data", **ABOUT)
    http_app = functools.partial(server.streamable_http_app, host=HOST, **HTTP)  # the ASGI app, to mount in another
    serve = functools.partial(server.run, "streamable-http", host=HOST, port=PORT, **HTTP)
except ModuleNotFoundError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError
    server = FastMCP("environment-data", host=HOST, port=PORT, **ABOUT, **HTTP)
    http_app, serve = server.streamable_http_app, functools.partial(server.run, "streamable-http")
_mods: dict = {}


class Point(BaseModel):
    id: str = Field(description="unique identifier, returned with the values")
    lat: float | None = Field(description="latitude, WGS84 decimal degrees, -90 to 90")
    lon: float | None = Field(description="longitude, WGS84 decimal degrees, -180 to 180")
    date: str | None = Field(None, description="the point's own day 0 (YYYY-MM-DD), such as its planting date; only for daily_weather with days")


def kept(open_store):
    """A skill's open_store, opened once and reused by every call: opening is seconds of each read. A store gains days,
    so it is opened again each day."""
    held = {}
    def opened():
        if held.get("day") != date.today():
            held.update(store=open_store(), day=date.today())
        return held["store"]
    return opened


def mod(skill: str):
    if skill not in _mods:
        spec = importlib.util.spec_from_file_location(skill.replace("-", "_") + "_fetch", ROOT / "skills" / skill / "scripts" / "fetch.py")
        _mods[skill] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_mods[skill])
        if hasattr(_mods[skill], "open_store"):
            _mods[skill].open_store = kept(_mods[skill].open_store)  # its fetch() looks the name up at each call
        if skill == "chirts-temperature":
            _mods[skill].THREADS = 4  # each thread holds a 92 MB chunk of this store, and the skill's 32 need more memory than a small host has
    return _mods[skill]


def frame(points: list[Point]) -> pd.DataFrame:
    if not 0 < len(points) <= MAX_POINTS:
        raise ValueError(f"give 1 to {MAX_POINTS} points per call; got {len(points)}")
    return pd.DataFrame([p.model_dump() for p in points]).astype({"id": str})


async def call(fn, *args, **kwargs):
    """A fetch blocks while it reads, so it runs in a thread, at most MAX_READS at once. A skill that stops with a message
    becomes a tool error."""
    def run():
        try:
            return fn(*args, **kwargs)
        except SystemExit as exc:
            raise ToolError(str(exc)) from None
    return await anyio.to_thread.run_sync(run, limiter=READS)


def tool(fn):
    """Register a tool. What a caller can act on (a bad argument, a store out of reach) reaches it as the message;
    the SDK hides the text of any other exception."""
    @functools.wraps(fn)
    async def wrapped(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except ConnectionError as exc:  # a skill's message sends the client here; here it is the server that is cut off
            raise ToolError(str(exc).split(" If the network")[0] + " This server cannot reach the store right now; check_network says which hosts it reaches. "
                            "Do not estimate the values.") from None
        except (ValueError, OSError) as exc:
            raise ToolError(str(exc)) from None
    return server.tool()(wrapped)


def save(table: pd.DataFrame) -> str:
    """Write a table to the files folder and say where to get it: an address when the server has one, else a path."""
    FILES.mkdir(exist_ok=True)
    held = sorted(((f, f.stat()) for f in FILES.glob("*.parquet")), key=lambda x: x[1].st_mtime)
    size = sum(stat.st_size for _, stat in held)
    for f, stat in held:
        if time.time() - stat.st_mtime > KEEP_SECONDS or size > KEEP_BYTES:
            f.unlink(missing_ok=True)
            size -= stat.st_size
    name = secrets.token_urlsafe(16)  # the name is the only key to the file
    table.to_parquet(FILES / f"{name}.parquet", index=False)
    if not PUBLIC_URL:
        return str(FILES / f"{name}.parquet")
    return f"{PUBLIC_URL}/files/{name}.parquet (the same address ending in .csv gives it as CSV)"


def answer(lines: list[str], table: pd.DataFrame, decimals: int = 2, shorter: tuple[tuple[str, pd.DataFrame], ...] = ()) -> str:
    """The lines, then the table as CSV. A table over MAX_VALUES is saved as a file instead, and the message shows the
    first of `shorter` (what it is, the table) that fits, or else the table's first rows."""
    def rounded(t: pd.DataFrame) -> pd.DataFrame:
        return t.astype({c: "float64" for c in t.select_dtypes("floating")}).round(decimals)  # float32 would print 22.700001
    table, lines = rounded(table), [*lines, f"retrieved: {date.today()}"]
    if table.size > MAX_VALUES:
        where = save(table)
        what, shown = next(((w, rounded(t)) for w, t in shorter if t.size <= MAX_VALUES), ("its first rows", table.head(max(1, MAX_VALUES // len(table.columns)))))
        lines += [f"full table: {where}",
                  f"The full table has {len(table):,} rows, too many for a message, so it is a Parquet file, kept for an hour. Give the user where it is.",
                  f"shown here: {what}"]
        table = shown
    return "\n".join([*lines, f"rows: {len(table)}", "", table.to_csv(index=False)])


def gaps(table: pd.DataFrame, columns: list[str], by: str = "id") -> list[str]:
    """Which points lack values, said in words: a blank cell alone is easy to miss."""
    empty = table[columns].isna().all(axis=1).groupby(table[by]).all()
    some = table[columns].isna().any(axis=1).groupby(table[by]).sum()
    some = some[(some > 0) & ~empty.reindex(some.index)]
    def listed(ids: list) -> str:
        return f"{len(ids)}: {ids[:30]}" + (" and more; see the blanks in the table" if len(ids) > 30 else "")
    out = []
    if empty.any():
        out.append(f"no values at all (missing coordinates, outside coverage or masked by the source), {listed(empty[empty].index.tolist())}")
    if len(some):
        out.append(f"some values missing, {listed(some.index.tolist())}")
    return out or ["missing values: none"]


def summarise(daily: pd.DataFrame, keys: list[str], columns: list[str], summary: str) -> pd.DataFrame:
    """Daily rows as they are, or one row per month or per point: totals for rainfall and ET0, means for the rest."""
    if summary == "daily":
        return daily
    if summary not in ("monthly", "total"):
        raise ValueError("summary is 'daily', 'monthly' or 'total'")
    when = pd.to_datetime(daily.date)
    daily = daily.assign(month=when.dt.strftime("%Y-%m"), first_day=when, last_day=when)
    by = [*keys, "month"] if summary == "monthly" else keys
    how = {"first_day": ("first_day", "min"), "last_day": ("last_day", "max"), "days": ("date", "size")}
    for c in columns:
        how[f"{c}_sum" if c in TOTALS else f"{c}_mean"] = (c, (lambda s: s.sum(min_count=1)) if c in TOTALS else "mean")
        how[f"{c}_days"] = (c, "count")  # days that held a value: a total over fewer days than `days` is short
    out = daily.groupby(by, sort=False).agg(**how).reset_index()
    return out.assign(first_day=out.first_day.dt.date, last_day=out.last_day.dt.date)


SUMMARY = "A summary sums precip_mm and et0 and averages the rest; <variable>_days counts the days that held a value."


@tool
async def sources() -> str:
    """What this server holds: each source, its variables and units, and the limits of a call. Start here."""
    lines = []
    for name, (label, units) in SOURCES.items():
        note = ""
        if name == "agera5-climate":
            try:
                mod(name).cds_key()
            except SystemExit:
                note = "  [not available: this server has no CDS key]"
        lines.append(f"{name}: {label}{note}\n  " + ", ".join(f"{v} ({u})" for v, u in units.items()))
    lines.append(f"limits per call: {MAX_POINTS} points and {MAX_POINT_DAYS:,} point-days read from a weather store. "
                 f"A table over {MAX_VALUES:,} values, rows times columns, is saved as a file and the result says where it is.")
    lines.append(GRIDDED + " Call source_notes(source) for caveats and what to cite.")
    return "\n\n".join(lines)


@tool
async def source_notes(source: str) -> str:
    """The caveats, units and citation of one source, from its skill. Read before reporting its values.

    source: chirps-rainfall, chirts-temperature, agera5-climate, elevation or soilgrids-soil."""
    if source not in SOURCES:
        raise ValueError(f"unknown source {source}; choose from {', '.join(SOURCES)}")
    text = (ROOT / "skills" / source / "SKILL.md").read_text()
    keep = re.findall(r"^## (?:Properties and units|Regional reads at 1 km|Caveats|Cite)\n.*?(?=^## |\Z)", text, flags=re.M | re.S)
    note = "This server reads soil only from the 1 km Zarr copy described under 'Regional reads at 1 km'; the 250 m files are the skill script's.\n\n" if source == "soilgrids-soil" else ""
    return f"{source}: {SOURCES[source][0]}\n\n{note}" + "\n".join(s.strip() + "\n" for s in keep)


@tool
async def elevation(points: list[Point]) -> str:
    """Surface elevation in metres for each point, from the Copernicus 90 m DEM."""
    out = await call(mod("elevation").fetch, frame(points))
    lines = ["source: elevation, " + SOURCES["elevation"][0], "units: elevation_m in metres", GRIDDED,
             "It is a surface model: values include tree canopy and buildings.", *gaps(out, ["elevation_m"])]
    return answer(lines, out, 1)


_soil: dict = {}


def soil_store() -> xr.Dataset:
    if "ds" not in _soil:  # opened once: the store's index is the slow part of a read
        _soil["ds"] = xr.open_zarr(SOIL_STORE, consolidated=True, chunks={}, storage_options={"client_kwargs": {"trust_env": True}})
    return _soil["ds"]


def soil_1km(points: pd.DataFrame, properties: list[str], depths: list[str]) -> pd.DataFrame:
    """One row per point, one column per property and depth (clay_0_5cm), from the cell each point falls in."""
    units = SOURCES["soilgrids-soil"][1]
    if bad := [x for x in properties if x not in units] + [x for x in depths if x not in SOIL_DEPTHS]:
        raise ValueError(f"unknown {bad}; properties {', '.join(units)}; depths {', '.join(SOIL_DEPTHS)}")
    points = mod("elevation").validate_points(points)
    try:
        ds = soil_store()
        idx = {}
        for col in ("lat", "lon"):  # -1 when off the grid or blank; it reads the last cell, then is masked
            half = abs(float(ds[col][1] - ds[col][0])) / 2 + 1e-5  # slack: the store rounds its coordinates, and a point on a cell edge must not fall off the grid
            idx[col] = xr.DataArray(ds.indexes[col].get_indexer(points[col], method="nearest", tolerance=half), dims="pt")
        sub = ds[properties].sel(depth=[SOIL_DEPTHS[d] for d in depths]).isel(idx).compute(num_workers=32)  # reads wait on the network, not the CPU
    except (OSError, aiohttp.ClientError) as exc:
        raise ConnectionError(f"could not read the soil store on huggingface.co ({exc}).") from None
    on_grid = ((idx["lat"] >= 0) & (idx["lon"] >= 0)).values
    out = {f"{p}_{d.replace('-', '_')}": np.where(on_grid, sub[p].sel(depth=SOIL_DEPTHS[d]).values, np.nan) for p in properties for d in depths}
    return pd.DataFrame({"id": points.id.values, **out})


def soil_units(properties: list[str]) -> str:
    return ", ".join(f"{p} {SOURCES['soilgrids-soil'][1][p]}" for p in properties)


@tool
async def soil(points: list[Point], properties: list[str] | None = None, depths: list[str] | None = None) -> str:
    """Soil properties for each point from the SoilGrids 2.0 1 km means, one column per property and depth (such as clay_0_5cm).

    properties: any of clay, sand, silt, soc, nitrogen, phh2o, cec, bdod, cfvo, and the water contents wv0010, wv0033 and wv1500
      (at 10, 33 and 1500 kPa). Default: the first nine.
    depths: any of 0-5cm, 5-15cm, 15-30cm, 30-60cm, 60-100cm. Default: the first three."""
    properties, depths = properties or SOIL_PROPS, depths or SOIL_TOP
    out = await call(soil_1km, frame(points), properties, depths)
    lines = ["source: soilgrids-soil, " + SOURCES["soilgrids-soil"][0] + " (the Zarr copy on Hugging Face of ISRIC's 1 km files)",
             f"units: {soil_units(properties)}", SOIL, "Towns, water, ice and bare rock are masked and come back empty.", *gaps(out, list(out.columns[1:]))]
    return answer(lines, out)


@tool
async def daily_weather(points: list[Point], variables: list[str] | None = None, start: str | None = None, end: str | None = None,
                        days: int | None = None, summary: str = "daily") -> str:
    """Daily weather for each point: rainfall (CHIRPS v3), temperature (CHIRTS-ERA5) and, with a CDS key on the server, AgERA5.

    variables: any of precip_mm, tmax_c, tmin_c, srad, rhmax, rhmin, wind, et0, vpd. Default: precip_mm, tmax_c, tmin_c.
    Give the period in one of two ways:
      start and end (YYYY-MM-DD): one period for all points.
      days: a window per point, from its own `date` (day 0) to `days` later, with a `day` column counting from 0.
        Use it when points have their own dates, such as planting dates. A point without a date gets no rows.
    summary: 'daily' (default), 'monthly' or 'total' (one row per point). Sums precip_mm and et0 and averages the rest;
      <variable>_days counts the days that held a value, so a total over fewer days than `days` is short.
    A table too large for a message is saved as a file: the result says where it is and shows a summary in its place."""
    variables = variables or ["precip_mm", "tmax_c", "tmin_c"]
    known = {v: s for s in WEATHER for v in SOURCES[s][1]}
    if bad := [v for v in variables if v not in known]:
        raise ValueError(f"unknown variables {bad}; choose from {', '.join(known)}")
    pts = frame(points)
    if (days is None) == (start is None) or (days is not None and end) or (days is None and not end):
        raise ValueError("give start and end for one period, or days with a date on each point for a window per point")
    if days is None:
        pts, span = pts.drop(columns="date"), (pd.Timestamp(end) - pd.Timestamp(start)).days + 1
    else:
        span = days + 1
    if span < 1 or len(pts) * span > MAX_POINT_DAYS:
        raise ValueError(f"{len(pts)} points x {span} days; a call reads 1 to {MAX_POINT_DAYS:,} point-days. Ask for fewer points or a shorter period.")
    if summary not in ("daily", "monthly", "total"):
        raise ValueError("summary is 'daily', 'monthly' or 'total'")
    if any(known[v] == "agera5-climate" for v in variables):
        await call(mod("agera5-climate").cds_key)  # no key: say so before the other sources are read
    keys = ["id", "date"] if days is None else ["id", "date", "day"]
    wanted = {skill: cols for skill in WEATHER if (cols := [v for v in variables if known[v] == skill])}

    async def read(skill: str, cols: list[str]) -> pd.DataFrame:
        kwargs = {"names": cols} if skill == "agera5-climate" else {}
        return (await call(mod(skill).fetch, pts, start, end, days=days, **kwargs))[[*keys, *cols]]

    tables = await asyncio.gather(*(read(skill, cols) for skill, cols in wanted.items()))  # each store at once: the reads wait on the network

    def report() -> str:
        out = functools.reduce(lambda a, b: a.merge(b, how="outer", on=keys), tables).sort_values(keys[:2], ignore_index=True)
        lines = [f"source: {skill}, {SOURCES[skill][0]}; " + ", ".join(f"{c} in {SOURCES[skill][1][c]}" for c in cols) for skill, cols in wanted.items()]
        lines += [f"dates: {out.date.min()} to {out.date.max()}", GRIDDED, *gaps(out, variables)]
        if nodate := sorted(set(pts.id) - set(out.id)):
            lines.append(f"no date, so no window fetched: {nodate}")
        if summary != "daily":
            lines.append(SUMMARY)
        table = summarise(out, ["id"], variables, summary)
        coarser = {"daily": ["monthly", "total"], "monthly": ["total"], "total": []}[summary] if table.size > MAX_VALUES else []
        return answer(lines, table, shorter=tuple((f"the '{c}' summary. {SUMMARY}", summarise(out, ["id"], variables, c)) for c in coarser))

    return await anyio.to_thread.run_sync(report)  # merging, summarising and saving a large table take seconds that other calls should not wait


@tool
async def check_network() -> str:
    """Which data stores this server can reach right now. Call it when a tool fails to connect."""
    try:  # not behind the reads: it is what a caller asks when they seem stuck
        done = await anyio.to_thread.run_sync(lambda: subprocess.run([sys.executable, str(ROOT / "scripts" / "check.py")], capture_output=True, text=True, timeout=300))
    except subprocess.TimeoutExpired:
        raise ToolError("the network check took more than 5 minutes; the stores may be slow or out of reach") from None
    return (done.stdout + done.stderr).strip()


@server.custom_route("/", methods=["GET"])
async def home(request):
    from starlette.responses import PlainTextResponse
    return PlainTextResponse("maniva environment data, an MCP server. Add its MCP endpoint as a connector in your client.\n"
                             "https://github.com/AgrDataSci/environment-data\n")


@server.custom_route("/files/{name}", methods=["GET"])
async def saved_file(request):
    from starlette.responses import FileResponse, PlainTextResponse, Response
    stem, _, kind = request.path_params["name"].rpartition(".")
    path = FILES / f"{stem}.parquet"
    if not re.fullmatch(r"[\w-]+", stem) or kind not in ("parquet", "csv") or not path.exists() or time.time() - path.stat().st_mtime > KEEP_SECONDS:
        return PlainTextResponse("No such file, or it is more than an hour old. Ask for the table again.\n", status_code=404)
    if kind == "parquet":
        return FileResponse(path, filename="environment-data.parquet")
    text = await anyio.to_thread.run_sync(lambda: pd.read_parquet(path).to_csv(index=False))
    return Response(text, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="environment-data.csv"'})


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--http", action="store_true", help="serve over HTTP instead of stdio")
    if p.parse_args().http:
        PUBLIC_URL = PUBLIC_URL or f"http://{'localhost' if HOST == '0.0.0.0' else HOST}:{PORT}"
        serve()
    else:
        server.run("stdio")
