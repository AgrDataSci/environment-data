# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "mcp>=2,<3", "xarray", "zarr>=3", "icechunk", "dask", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py", "pandas", "pyarrow", "rasterio", "numpy"]
# ///
"""Offline tests of mcp/server.py: its tools called through an MCP client, on the synthetic stores of test_fetch.py.

    uv run tests/test_mcp.py
"""

import asyncio
import inspect
import io
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from mcp import Client
from starlette.testclient import TestClient

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_fetch as tf  # noqa: E402

srv = tf.load(ROOT / "mcp" / "server.py")
POINTS = [{"id": "a", "lat": 5.1, "lon": 2.2, "date": "2023-02-01"}, {"id": "b", "lat": -3.3, "lon": 36.7, "date": "2023-06-15"},
          {"id": "c", "lat": 5.2, "lon": 2.3}, {"id": "d", "lat": None, "lon": 2.0, "date": "2023-03-01"}]  # c has no date, d no coordinates

@pytest.fixture
def server(monkeypatch, tmp_path):
    """The server on synthetic weather and soil stores, with elevation faked and its saved files in a folder of the test."""
    for skill in tf.WEATHER:
        lat, lon, variables, descending, _, _ = tf.STORES[skill]
        monkeypatch.setattr(tf.MODS[skill], "open_store", lambda a=(lat, lon, variables, descending): tf.store(*a))
    elevation = types.SimpleNamespace(fetch=lambda pts: pd.DataFrame({"id": pts.id, "elevation_m": (pts.lat * 100).astype("float32")}),
                                      validate_points=tf.MODS["elevation"].validate_points)
    monkeypatch.setattr(srv, "_mods", {**{s: tf.MODS[s] for s in tf.WEATHER}, "elevation": elevation})
    monkeypatch.setattr(srv, "_soil", {"ds": soil_store()})
    monkeypatch.setattr(srv, "FILES", tmp_path / "files")
    monkeypatch.setenv("CDSAPI_KEY", "test")
    return srv.server


def soil_store() -> xr.Dataset:
    """The 1 km store's layout on a 1 degree grid over Africa: each cell holds its latitude plus a tenth of the depth's midpoint."""
    lat, lon, depth = np.arange(9.5, -10, -1.0), np.arange(-9.5, 45, 1.0), np.array(list(srv.SOIL_DEPTHS.values()))
    cell = np.broadcast_to(lat[None, :, None] + depth[:, None, None] / 10, (len(depth), len(lat), len(lon))).copy()
    cell[:, lat == -3.5, :] = np.nan  # a masked row, as a town is
    return xr.Dataset({p: (("depth", "lat", "lon"), cell) for p in srv.SOURCES["soilgrids-soil"][1]}, coords={"depth": depth, "lat": lat, "lon": lon})


def ask(server, name: str, **args) -> tuple[bool, str, pd.DataFrame | None]:
    """Call a tool as a client does. Returns whether it failed, its text, and the CSV after the blank line as a table."""
    async def go():
        async with Client(server) as client:
            return await client.call_tool(name, args)
    result = asyncio.run(go())
    text = "\n".join(c.text for c in result.content)
    head, _, table = text.partition("\n\n")
    return result.is_error, text, None if result.is_error or "\nrows: " not in head else pd.read_csv(io.StringIO(table), dtype={"id": str, "site_id": str})


def test_static_tools_say_which_points_have_no_values(server):
    _, text, table = ask(server, "elevation", points=POINTS)
    assert table.set_index("id").elevation_m["a"] == 510 and "Copernicus" in text and "retrieved:" in text
    assert "no values at all" in text and "'d'" in text


def test_soil_is_the_1km_store_only(server):
    _, text, table = ask(server, "soil", points=[*POINTS, {"id": "edge", "lat": 6.0, "lon": 2.0}, {"id": "off", "lat": 40.0, "lon": 2.0}],
                         properties=["clay", "wv0033"], depths=["0-5cm", "30-60cm"])
    assert list(table.columns) == ["id", "clay_0_5cm", "clay_30_60cm", "wv0033_0_5cm", "wv0033_30_60cm"] and "clay %, wv0033 vol %" in text
    got = table.set_index("id")
    assert got.loc["a"].tolist() == [5.75, 10.0, 5.75, 10.0] and got.loc["c", "clay_0_5cm"] == 5.75  # the cell centred on 5.5 N
    assert got.loc["edge", "clay_0_5cm"] in (5.75, 6.75)  # on a cell edge: one of its two cells, not off the grid
    assert got.loc[["b", "d", "off"]].isna().all().all() and "['b', 'd', 'off']" in text  # masked, no coordinates, off the grid
    assert "1 km" in text and "250" not in text
    _, text, table = ask(server, "soil", points=POINTS)
    assert len(table.columns) == 1 + 9 * 3 and "wv0010_0_5cm" not in table
    for args in ({"properties": ["ocs"]}, {"depths": ["100-200cm"]}):  # what only the 250 m files or ISRIC's own hold
        failed, text, _ = ask(server, "soil", points=POINTS, **args)
        assert failed, args
    assert not {"stat", "resolution"} & set(inspect.signature(srv.soil).parameters)


def test_one_period_joins_the_sources(server):
    failed, text, table = ask(server, "daily_weather", points=POINTS, start="2023-03-01", end="2023-03-03", variables=["precip_mm", "tmax_c", "et0"])
    assert not failed and list(table.columns) == ["id", "date", "precip_mm", "tmax_c", "et0"] and len(table) == 12
    a = table[table.id == "a"]
    assert a.tmax_c.tolist() == a.et0.tolist() == [6.0, 6.1, 6.2]  # a tenth of the day of the year
    assert a.precip_mm.tolist() == [518400.0, 527040.0, 535680.0]  # the same, read as kg m-2 s-1 and returned per day
    assert table[table.id == "d"].precip_mm.isna().all() and "'d'" in text
    assert text.count("source: ") == 3 and "dates: 2023-03-01 to 2023-03-03" in text


def test_a_window_per_point_and_its_summaries(server):
    _, text, table = ask(server, "daily_weather", points=POINTS, days=30)
    assert table.groupby("id").day.max().to_dict() == {"a": 30, "b": 30, "d": 30} and "no date, so no window fetched: ['c']" in text
    _, _, month = ask(server, "daily_weather", points=POINTS, days=30, summary="monthly", variables=["et0", "tmax_c"])
    feb = month[(month.id == "a") & (month.month == "2023-02")].iloc[0]
    assert (feb.days, feb.et0_days) == (28, 28) and feb.et0_sum == pytest.approx(sum(range(32, 60)) / 10) and feb.tmax_c_mean == pytest.approx(4.55)
    _, _, total = ask(server, "daily_weather", points=POINTS, days=30, summary="total", variables=["et0", "tmax_c"])
    d = total.set_index("id").loc["d"]
    assert len(total) == 3 and d.days == 31 and d.et0_days == 0 and np.isnan(d.et0_sum)  # no coordinates: no total, not zero


def test_a_caller_is_told_what_to_change(server, monkeypatch):
    for args, said in (
        ({"start": "2023-03-01"}, "give start and end"),
        ({"start": "2023-03-01", "end": "2023-03-03", "variables": ["rain"]}, "unknown variables"),
        ({"start": "2023-03-01", "end": "2023-03-03", "points": POINTS * 2}, "unique"),
        ({"start": "2022-12-01", "end": "2023-01-03"}, "within 2023-01-01 to 2023-12-31"),
    ):
        failed, text, _ = ask(server, "daily_weather", **{"points": POINTS, **args})
        assert failed and said in text, text
    monkeypatch.delenv("CDSAPI_KEY")
    monkeypatch.setattr(Path, "home", lambda: Path("/nonexistent"))
    failed, text, _ = ask(server, "daily_weather", points=POINTS, start="2023-03-01", end="2023-03-03", variables=["et0"], summary="total")
    assert failed and "No CDS key" in text


def test_a_large_table_goes_to_a_file(server, monkeypatch):
    period = {"points": POINTS, "start": "2023-03-01", "end": "2023-03-03"}  # 12 daily rows of 5 columns
    monkeypatch.setattr(srv, "MAX_VALUES", 50)
    failed, text, shown = ask(server, "daily_weather", **period)
    saved = Path(text.split("full table: ")[1].splitlines()[0])  # no address of its own: a path
    assert not failed and saved.parent == srv.FILES and len(pd.read_parquet(saved)) == 12
    assert "shown here: the 'monthly' summary" in text and len(shown) == 4 and "precip_mm_sum" in shown
    monkeypatch.setattr(srv, "MAX_VALUES", 20)  # no summary fits
    _, text, shown = ask(server, "daily_weather", **period)
    assert "shown here: its first rows" in text and len(shown) == 4 and list(shown.columns) == ["id", "date", "precip_mm", "tmax_c", "tmin_c"]
    _, text, shown = ask(server, "daily_weather", **period, summary="total")  # the file holds what was asked for
    assert len(pd.read_parquet(text.split("full table: ")[1].splitlines()[0])) == 4 and len(shown) == 2

    monkeypatch.setattr(srv, "PUBLIC_URL", "https://example.org")
    _, text, _ = ask(server, "daily_weather", **period)
    address = text.split("full table: https://example.org")[1].split()[0]
    web = TestClient(srv.http_app())
    assert address.startswith("/files/") and len(pd.read_parquet(io.BytesIO(web.get(address).content))) == 12
    assert len(pd.read_csv(io.StringIO(web.get(address.replace(".parquet", ".csv")).text))) == 12
    assert web.get("/files/unknown.parquet").status_code == 404 and web.get(address.replace(".parquet", ".txt")).status_code == 404
    monkeypatch.setattr(srv, "KEEP_SECONDS", -1)  # every file is now too old
    assert web.get(address).status_code == 404
    ask(server, "daily_weather", **period)
    assert len(list(srv.FILES.glob("*.parquet"))) == 1  # a new file clears out the old ones


def test_a_store_is_opened_once_a_day(monkeypatch):
    opened = []
    store = srv.kept(lambda: opened.append("store") or len(opened))
    assert store() == store() == 1
    monkeypatch.setattr(srv, "date", types.SimpleNamespace(today=lambda: "tomorrow"))
    assert store() == store() == 2
    assert srv.mod("chirps-rainfall").open_store.__qualname__.startswith("kept")  # a skill loaded by the server keeps its store


def test_notes_come_from_the_skill(server):
    _, text, _ = ask(server, "source_notes", source="soilgrids-soil")
    assert "## Cite" in text and "## Caveats" in text and "10.5194/soil-7-217-2021" in text and "## Run" not in text
    _, text, _ = ask(server, "sources")
    assert "not available" not in text and "saved as a file" in text and "tricot" not in text



def test_a_blocked_store_is_the_servers_own_network(server, monkeypatch):
    """A skill's network error tells a client to use the server; from the server it must not."""
    def blocked(*_):
        raise ConnectionError("could not read example.org (refused). If the network blocks it, run scripts/check.py, then see 'If the script cannot run' in this skill's SKILL.md")
    monkeypatch.setattr(srv._mods["elevation"], "fetch", blocked)
    failed, text, _ = ask(server, "elevation", points=POINTS)
    assert failed and "example.org" in text and "check_network" in text and "SKILL.md" not in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
