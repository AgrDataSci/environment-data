# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "xarray", "zarr>=3", "icechunk", "dask", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py", "pandas", "pyarrow", "rasterio", "numpy"]
# ///
"""Offline tests on synthetic stores. No network. The dependencies are every skill's, plus pytest.

    uv run tests/test_fetch.py
"""

import argparse
import importlib.util
import inspect
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

ROOT = Path(__file__).parents[1]
WEATHER = ["chirps-rainfall", "chirts-temperature", "agera5-climate"]
SKILLS = [*WEATHER, "elevation", "soilgrids-soil"]


def load(path: Path):
    spec = importlib.util.spec_from_file_location(path.parent.parent.name.replace("-", "_") + "_" + path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


MODS = {s: load(ROOT / "skills" / s / "scripts" / "fetch.py") for s in SKILLS}
# per skill: latitude and longitude names, store variables, north-to-south grid, value column, output value on day 10 of the year
STORES = {
    "chirps-rainfall": ("latitude", "longitude", ["precipitation_surface"], True, "precip_mm", 86400.0),
    "chirts-temperature": ("lat", "lon", ["Tmax", "Tmin"], True, "tmax_c", 1.0),
    "agera5-climate": ("latitude", "longitude", [v[0] for v in MODS["agera5-climate"].VARS.values()], False, "et0", 1.0),
}
POINTS = pd.DataFrame({
    "id": ["a", "b", "c", "d"],
    "lat": [5.1, -3.3, 5.2, np.nan],  # d has no coordinates
    "lon": [2.2, 36.7, 2.3, 2.0],
    "date": ["2023-02-01", "2023-06-15", None, "2023-03-01"],  # c has no date
})


def store(lat: str, lon: str, variables: list[str], descending: bool) -> xr.Dataset:
    """A year on a 0.5 degree grid over Africa. Every cell holds a tenth of the day of the year, so a window is easy to check."""
    time = pd.date_range("2023-01-01", "2023-12-31")
    lats = np.arange(-9.75, 10, 0.5)[:: -1 if descending else 1]
    lons = np.arange(-9.75, 45, 0.5)
    doy = np.broadcast_to(np.arange(1, 366, dtype="float32")[:, None, None] / 10, (365, len(lats), len(lons)))
    return xr.Dataset({v: (("time", lat, lon), doy.copy()) for v in variables}, coords={"time": time, lat: lats, lon: lons})


@pytest.fixture(params=WEATHER)
def weather(request, monkeypatch):
    mod, (lat, lon, variables, descending, column, scale) = MODS[request.param], STORES[request.param]
    monkeypatch.setattr(mod, "open_store", lambda: store(lat, lon, variables, descending))
    return mod, column, scale


def test_shared_helpers_are_identical():
    """Each skill is self-contained, so the helpers are copied. This catches a copy that drifts."""
    shared = {"validate_points": SKILLS, "select_daily": WEATHER, "periods": WEATHER, "cli_points": WEATHER, "chc_client": ["chirps-rainfall", "chirts-temperature"], "chc_offer": ["chirps-rainfall", "chirts-temperature"]}
    for name, skills in shared.items():
        assert len({inspect.getsource(getattr(MODS[s], name)) for s in skills}) == 1, name


def test_check_knows_every_host():
    check = load(ROOT / "scripts" / "check.py")
    assert {s: check.NEEDS[s] for s in SKILLS} == {s: MODS[s].HOSTS for s in SKILLS}
    assert check.FALLBACK == {s: m.FALLBACK for s, m in MODS.items() if hasattr(m, "FALLBACK")}


def test_window_per_point(weather):
    mod, column, scale = weather
    out = mod.fetch(POINTS, days=10)
    assert list(out.columns[:3]) == ["id", "date", "day"]
    assert set(out.id) == {"a", "b", "d"}  # c has no date, so no window
    assert out.groupby("id").size().eq(11).all()
    a = out[out.id == "a"]
    assert list(a.day) == list(range(11)) and str(a.date.iloc[0]) == "2023-02-01"
    np.testing.assert_allclose(a[column], np.arange(32, 43) / 10 * scale, rtol=1e-5)  # 1 February is day 32
    assert a.cell_lat.iloc[0] == pytest.approx(5.25) and a.cell_lon.iloc[0] == pytest.approx(2.25)
    assert out[out.id == "b"][column].iloc[0] == pytest.approx(16.6 * scale, rel=1e-5)  # 15 June
    assert out[out.id == "d"][column].isna().all()  # no coordinates: rows stay, values are NaN


def test_one_period_for_all_points(weather):
    mod, column, scale = weather
    out = mod.fetch(POINTS, "2023-03-01", "2023-03-05")
    assert "day" not in out and len(out) == 5 * len(POINTS)
    assert out[out.id == "a"][column].iloc[0] == pytest.approx(6.0 * scale, rel=1e-5)


def test_point_on_a_cell_edge_is_on_grid(weather):
    mod, column, _ = weather
    edge = pd.DataFrame({"id": ["e"], "lat": [5.0 + 1e-9], "lon": [2.0]})  # float noise past the edge between two cells
    assert mod.fetch(edge, "2023-03-01", "2023-03-02")[column].notna().all()


def test_a_failed_read_points_to_check(weather, monkeypatch):
    mod, _, _ = weather
    monkeypatch.setattr(mod, "open_store", lambda: (_ for _ in ()).throw(OSError("Cannot connect to host 127.0.0.1:9")))
    monkeypatch.setattr(mod, "open_chc", lambda *_: (_ for _ in ()).throw(OSError("Cannot connect to host 127.0.0.1:9")), raising=False)
    with pytest.raises(ConnectionError, match="check.py"):
        mod.fetch(POINTS, "2023-03-01", "2023-03-02")


@pytest.mark.parametrize("skill", ["chirps-rainfall", "chirts-temperature"])
def test_a_blocked_store_reads_chc_only_when_asked(skill, monkeypatch):
    mod, (lat, lon, variables, descending, column, scale) = MODS[skill], STORES[skill]
    monkeypatch.setattr(mod, "open_store", lambda: (_ for _ in ()).throw(OSError("blocked")))
    monkeypatch.setattr(mod, "open_chc", lambda *_: store(lat, lon, variables, False))  # CHC files run south to north
    with pytest.raises(ConnectionError, match="--chc") as stopped:  # slow, so not without asking
        mod.fetch(POINTS, "2023-03-01", "2023-03-05")
    assert "MCP server" in str(stopped.value) and "point-years" in str(stopped.value)
    out = mod.fetch(POINTS, "2023-03-01", "2023-03-05", chc=True)
    assert out[out.id == "a"][column].iloc[0] == pytest.approx(6.0 * scale, rel=1e-5)


def test_the_chc_estimate_counts_point_years():
    mod = MODS["chirts-temperature"]
    points = pd.DataFrame({"id": ["a", "b", "c"], "lat": [1.0, 2.0, None], "lon": [1.0, 2.0, 3.0], "date": ["2020-11-01", "2021-03-01", "2021-03-01"]})
    assert "(3 point-years" in mod.chc_offer(points, 100)  # a crosses into 2021; c has no coordinates
    assert "about 2 hours" in mod.chc_offer(pd.concat([points] * 60, ignore_index=True), 100)  # 180 point-years at 45 s


def test_window_outside_the_store_fails(weather):
    mod, _, _ = weather
    late = POINTS.assign(date="2023-12-28")
    with pytest.raises(ValueError, match="within"):  # never shorten a requested period silently
        mod.fetch(late, days=10)
    with pytest.raises(ValueError, match="give start"):
        mod.fetch(POINTS)


@pytest.mark.parametrize("skill", SKILLS)
def test_points_are_validated(skill):
    validate = MODS[skill].validate_points
    with pytest.raises(ValueError, match="missing"):
        validate(pd.DataFrame({"id": ["a"], "latitude": [1.0], "longitude": [2.0]}))
    with pytest.raises(ValueError, match="unique"):
        validate(pd.DataFrame({"id": ["a", "a"], "lat": [1.0, 1.0], "lon": [2.0, 2.0]}))
    with pytest.raises(ValueError, match="outside"):
        validate(pd.DataFrame({"id": ["a"], "lat": [36.7], "lon": [-183.3]}))


def test_cli_takes_one_mode(tmp_path):
    mod = MODS["chirps-rainfall"]
    POINTS.rename(columns={"date": "planting_date"}).to_csv(tmp_path / "points.csv", index=False)
    parser = argparse.ArgumentParser()
    args = dict(points=tmp_path / "points.csv", start=None, end=None, date_col="planting_date", days=10)
    assert "date" in mod.cli_points(parser, argparse.Namespace(**args))
    for wrong in ({"days": None}, {"start": "2023-01-01"}, {"date_col": None}, {"date_col": "sowing"}):
        with pytest.raises(SystemExit):
            mod.cli_points(parser, argparse.Namespace(**(args | wrong)))


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
