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
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from starlette.testclient import TestClient

from mcp import Client

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_fetch as tf  # noqa: E402

srv = tf.load(ROOT / "mcp" / "server.py")
POINTS = [{"id": "a", "lat": 5.1, "lon": 2.2, "date": "2023-02-01"}, {"id": "b", "lat": -3.3, "lon": 36.7, "date": "2023-06-15"},
          {"id": "c", "lat": 5.2, "lon": 2.3}, {"id": "d", "lat": None, "lon": 2.0, "date": "2023-03-01"}]  # c has no date, d no coordinates

@pytest.fixture
def server(monkeypatch, tmp_path):
    """The server running fake_skill.py in place of each skill's script, with its saved files in a folder of the test."""
    monkeypatch.setattr(srv, "RUN", [sys.executable, str(ROOT / "tests" / "fake_skill.py")])
    monkeypatch.setattr(srv, "FILES", tmp_path / "files")
    monkeypatch.setenv("CDSAPI_KEY", "test")
    return srv.server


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


def test_soil_is_the_1km_means_through_the_script(server):
    _, text, table = ask(server, "soil", points=POINTS, properties=["clay", "soc"], depths=["0-5cm", "30-60cm"])
    assert list(table.columns) == ["id", "clay_0_5cm", "clay_30_60cm", "soc_0_5cm", "soc_30_60cm"] and "clay %, soc g/kg" in text
    assert table.set_index("id").loc["a", "clay_0_5cm"] == 5.1 and "['b', 'd']" in text  # b is masked here, d has no coordinates
    assert "1 km" in text and "250" not in text
    _, text, table = ask(server, "soil", points=POINTS)  # the script's defaults
    assert len(table.columns) == 1 + 9 * 3 and "clay %" in text
    failed, text, _ = ask(server, "soil", points=POINTS, properties=["rain"])
    assert failed and "unknown ['rain']" in text and "ValueError" not in text  # the script's message, without the error's name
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


def test_notes_come_from_the_skill(server):
    _, text, _ = ask(server, "source_notes", source="soilgrids-soil")
    assert "## Cite" in text and "## Caveats" in text and "10.5194/soil-7-217-2021" in text and "## Run" not in text
    _, text, _ = ask(server, "sources")
    assert "not available" not in text and "saved as a file" in text and "tricot" not in text



def test_values_are_never_rounded(monkeypatch, tmp_path):
    """0.996 mm rounded to 1.00 would turn a three-day dry spell into a one-day one at a 1 mm cutoff."""
    rain = pd.DataFrame({"id": ["a"] * 3, "precip_mm": np.array([0.2, 0.996, 0.2], dtype="float32"), "total": [12.300000190734863] * 3})
    shown = pd.read_csv(io.StringIO(srv.answer([], rain).split("\n\n")[1]))
    assert shown.precip_mm.tolist() == [0.2, 0.996, 0.2] and shown.total[0] == 12.3  # no float32 noise either
    monkeypatch.setattr(srv, "FILES", tmp_path)
    monkeypatch.setattr(srv, "MAX_VALUES", 2)
    saved = srv.answer([], rain).split("full table: ")[1].splitlines()[0]
    assert pd.read_parquet(saved).precip_mm.tolist() == rain.precip_mm.tolist()  # the file holds the script's values as they were


def stopped(server, monkeypatch, code: str) -> str:
    """The elevation tool's answer when its script runs this Python code instead."""
    monkeypatch.setattr(srv, "RUN", [sys.executable, "-c", code])
    failed, text, _ = ask(server, "elevation", points=POINTS)
    assert failed
    return text


def test_a_script_that_stops_is_explained(server, monkeypatch):
    blocked = "raise ConnectionError(\"could not read example.org (refused). If the network blocks it, run scripts/check.py, then see 'If the script cannot run' in this skill's SKILL.md\")"
    text = stopped(server, monkeypatch, blocked)  # a skill's message tells a client to use the server; from the server it must not
    assert "example.org" in text and "check_network" in text and "SKILL.md" not in text
    text = stopped(server, monkeypatch, "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")  # as the host does when memory runs out
    assert "lack of memory" in text
    monkeypatch.setattr(srv, "MAX_SECONDS", 1)
    assert "was stopped" in stopped(server, monkeypatch, "import time; time.sleep(30)")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
