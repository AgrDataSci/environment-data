# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "mcp>=2,<3", "pandas", "pyarrow", "numpy"]
# ///
"""Offline tests of mcp/server.py: its tools called through an MCP client, with made-up values in place of the skills' scripts.
The scripts themselves are tested in test_fetch.py.

    uv run tests/test_mcp.py
"""

import asyncio
import importlib.util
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
spec = importlib.util.spec_from_file_location("server", ROOT / "mcp" / "server.py")
srv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(srv)
POINTS = [{"id": "a", "lat": 5.1, "lon": 2.2, "date": "2023-02-01"}, {"id": "b", "lat": -3.3, "lon": 36.7, "date": "2023-06-15"},
          {"id": "c", "lat": 5.2, "lon": 2.3}, {"id": "d", "lat": None, "lon": 2.0, "date": "2023-03-01"}]  # c has no date, d no coordinates

calls = []  # (skill, options) of each script the server asked for


async def fake_run(skill: str, points: pd.DataFrame, *options: str) -> pd.DataFrame:
    """Stands in for the server's run(): no script, no network. Elevation and soil are made from the latitude (soil is
    masked south of the equator), weather is a tenth of the day of the year, and a point without coordinates gets no values."""
    calls.append((skill, options))
    given = dict(zip(options[::2], options[1::2]))  # every option the server passes takes a value
    if skill == "elevation":
        return pd.DataFrame({"id": points.id, "elevation_m": points.lat * 100})
    if skill == "soilgrids-soil":
        props = given.get("--props", "clay,sand,silt,soc,nitrogen,phh2o,cec,bdod,cfvo").split(",")
        depths = given.get("--depths", "0-5cm,5-15cm,15-30cm").split(",")
        return pd.DataFrame({"id": points.id, **{f"{p}_{d.replace('-', '_')}": points.lat.where(points.lat > 0) for p in props for d in depths}})
    rows = []
    for point in points.itertuples():
        if "--days" in given:
            if pd.isna(point.date):
                continue
            first, count = pd.Timestamp(point.date), int(given["--days"]) + 1
        else:
            first, count = pd.Timestamp(given["--start"]), (pd.Timestamp(given["--end"]) - pd.Timestamp(given["--start"])).days + 1
        for day in range(count):
            when = first + pd.Timedelta(days=day)
            value = when.day_of_year / 10 if pd.notna(point.lat) else np.nan
            rows.append({"id": point.id, "date": when.date(), "day": day, **dict.fromkeys(srv.SOURCES[skill][1], value)})
    return pd.DataFrame(rows)


@pytest.fixture
def server(monkeypatch, tmp_path):
    """The server with fake_run() in place of the skills' scripts, and its saved files in a folder of the test."""
    calls.clear()
    monkeypatch.setattr(srv, "run", fake_run)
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
    assert calls[-1] == ("soilgrids-soil", ("--res", "1000", "--props", "clay,soc", "--depths", "0-5cm,30-60cm"))
    assert list(table.columns) == ["id", "clay_0_5cm", "clay_30_60cm", "soc_0_5cm", "soc_30_60cm"] and "clay %, soc g/kg" in text
    assert table.set_index("id").loc["a", "clay_0_5cm"] == 5.1 and "['b', 'd']" in text  # b is masked here, d has no coordinates
    assert "1 km" in text and "250" not in text
    _, text, table = ask(server, "soil", points=POINTS)
    assert calls[-1] == ("soilgrids-soil", ("--res", "1000")) and len(table.columns) == 1 + 9 * 3 and "clay %" in text  # the script's defaults
    assert not {"stat", "resolution"} & set(inspect.signature(srv.soil).parameters)


def test_one_period_joins_the_sources(server):
    failed, text, table = ask(server, "daily_weather", points=POINTS, start="2023-03-01", end="2023-03-03", variables=["precip_mm", "tmax_c", "et0"])
    period = ("--start", "2023-03-01", "--end", "2023-03-03")
    assert sorted(calls) == [("agera5-climate", (*period, "--vars", "et0")), ("chirps-rainfall", period), ("chirts-temperature", period)]
    assert not failed and list(table.columns) == ["id", "date", "precip_mm", "tmax_c", "et0"] and len(table) == 12
    a = table[table.id == "a"]
    assert a.precip_mm.tolist() == a.tmax_c.tolist() == a.et0.tolist() == [6.0, 6.1, 6.2]  # one row per day, the sources side by side
    assert table[table.id == "d"].precip_mm.isna().all() and "'d'" in text
    assert text.count("source: ") == 3 and "dates: 2023-03-01 to 2023-03-03" in text


def test_a_window_per_point_and_its_summaries(server):
    _, text, table = ask(server, "daily_weather", points=POINTS, days=30)
    assert calls[0][1] == ("--date-col", "date", "--days", "30")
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
        ({"start": "2023-03-01", "end": "2023-03-03", "summary": "weekly"}, "summary is"),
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


def stopped(monkeypatch, code: str) -> str:
    """The elevation tool's answer when the server's real run() starts this Python code in place of the script."""
    monkeypatch.setattr(srv, "RUN", [sys.executable, "-c", code])
    failed, text, _ = ask(srv.server, "elevation", points=POINTS)
    assert failed
    return text


def test_a_script_that_stops_is_explained(monkeypatch):
    text = stopped(monkeypatch, "raise ValueError('unknown [\\'rain\\']')")
    assert "unknown ['rain']" in text and "ValueError" not in text  # its message, without the error's name
    blocked = "raise ConnectionError(\"could not read example.org (refused). If the network blocks it, run scripts/check.py, then see 'If the script cannot run' in this skill's SKILL.md\")"
    text = stopped(monkeypatch, blocked)  # a skill's message tells a client to use the server; from the server it must not
    assert "example.org" in text and "check_network" in text and "SKILL.md" not in text
    text = stopped(monkeypatch, "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")  # as the host does when memory runs out
    assert "lack of memory" in text
    monkeypatch.setattr(srv, "MAX_SECONDS", 1)
    assert "was stopped" in stopped(monkeypatch, "import time; time.sleep(30)")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
