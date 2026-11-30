# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "xarray", "zarr>=3", "icechunk", "dask", "fsspec", "aiohttp", "aiohttp-retry", "h5netcdf", "h5py", "pandas", "pyarrow", "rasterio", "numpy"]
# ///
"""Offline tests of scripts/prebuild.py: the weather skills on the synthetic stores of test_fetch.py, elevation and soil faked.

    uv run tests/test_prebuild.py
"""

import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_fetch as tf  # noqa: E402

prebuild = tf.load(ROOT / "scripts" / "prebuild.py")
SITES = pd.DataFrame({
    "trial": ["t1", "t1", "t1", "t2", "t2", "t2"],
    "site": ["1", "2", "3", "1", "2", "3"],
    "y": [5.1, 5.1, -3.3, np.nan, 5.2, 5.1],  # t1/1, t1/2 and t2/3 share a location; t2/1 has no coordinates
    "x": [2.2, 2.2, 36.7, 2.0, 2.3, 2.2],
    "sown": ["2023-02-01", "2023-02-03", "2023-06-15", "2023-03-01", None, "2023-12-28"],  # t2/2 has no date; t2/3 runs past the store
})
CONFIG = 'points = "{}"\nkeys = ["trial", "site"]\nlat = "y"\nlon = "x"\ndate = "sown"\nbefore = 2\nafter = 10\n'


@pytest.fixture
def mods(monkeypatch):
    """The real weather skills on synthetic stores; elevation and soil count their reads."""
    read = []
    for skill in tf.WEATHER:
        lat, lon, variables, descending, _, _ = tf.STORES[skill]
        monkeypatch.setattr(tf.MODS[skill], "open_store", lambda a=(lat, lon, variables, descending): tf.store(*a))
        fetch = tf.MODS[skill].fetch
        monkeypatch.setattr(tf.MODS[skill], "fetch", lambda pts, _f=fetch, _s=skill, **kw: (read.append((_s, len(pts))), _f(pts, **kw))[1])

    def elevation(pts):
        read.append(("elevation", len(pts)))
        return pd.DataFrame({"id": pts.id, "elevation_m": (pts.lat * 100).astype("float32")})

    def soil(pts, props, depths):
        return pd.DataFrame({"id": pts.id, "clay_0_5cm": np.float32(20)})

    static = {"elevation": types.SimpleNamespace(fetch=elevation), "soilgrids-soil": types.SimpleNamespace(fetch=soil, DEFAULT_PROPS="clay", DEFAULT_DEPTHS="0-5cm")}
    return {**{s: tf.MODS[s] for s in tf.WEATHER}, **static}, read


def run(tmp_path, mods, sites=SITES, **kwargs):
    sites.to_csv(tmp_path / "points.csv", index=False)
    (tmp_path / "demo.toml").write_text(CONFIG.format(tmp_path / "points.csv"))
    info = prebuild.build(tmp_path / "demo.toml", tmp_path / "out", mods=mods, **kwargs)
    return info, pd.read_parquet(tmp_path / "out" / "demo-static.parquet"), pd.read_parquet(tmp_path / "out" / "demo-weather.parquet")


def test_point_id_keeps_the_coordinates():
    lat, lon = np.array([-25.88, 0.0, 31.53, 89.99999]), np.array([-91.68, 0.0, 104.01, 179.99999])
    back = prebuild.coordinates(prebuild.point_id(lat, lon))
    np.testing.assert_allclose(back, (lat, lon), atol=1e-9)


def test_tables(tmp_path, mods):
    info, static, wx = run(tmp_path, mods[0])
    assert list(static.columns[:8]) == ["trial", "site", "point_id", "y", "x", "sown", "weather_start", "weather_end"]
    assert len(static) == len(SITES) and static.point_id.nunique() == 3 and static.point_id.isna().sum() == 1
    a = static[(static.trial == "t1") & (static.site == "1")].iloc[0]
    assert a.elevation_m == pytest.approx(510) and a.clay_0_5cm == 20 and str(a.weather_start) == "2023-01-30" and str(a.weather_end) == "2023-02-11"
    assert static[static.sown.isna()].weather_start.isna().all()
    # the join an agent does: a site's days are its location's rows within its window
    days = wx[(wx.point_id == a.point_id) & (wx.date >= a.weather_start) & (wx.date <= a.weather_end)]
    assert len(days) == 13 and not wx.duplicated(["point_id", "date"]).any()
    np.testing.assert_allclose(days.precip_mm, np.arange(30, 43) / 10 * 86400, rtol=1e-5)  # 30 January is day 30
    np.testing.assert_allclose(days.tmax_c, np.arange(30, 43) / 10, rtol=1e-5)
    assert days.et0.notna().all()
    # sites 1 and 2 of t1 overlap, so their location holds the union of both windows once
    assert (wx.point_id == a.point_id).sum() == 15 + 6  # 30 January to 13 February, then 26 to 31 December for t2/3
    assert str(wx.date.max()) == "2023-12-31"  # the store ends there; the rest of that window waits for a later build
    assert info["sources"]["chirps-rainfall"]["store_last_day"] == "2023-12-31" and info["point_days"] == len(wx)


def test_a_rerun_reads_only_what_is_new(tmp_path, mods):
    mods, read = mods
    _, static, wx = run(tmp_path, mods)
    read.clear()
    _, static2, wx2 = run(tmp_path, mods)
    assert not [n for _, n in read if n]  # nothing to read
    pd.testing.assert_frame_equal(static, static2), pd.testing.assert_frame_equal(wx, wx2)
    more = pd.concat([SITES, pd.DataFrame({"trial": ["t3"], "site": ["1"], "y": [1.0], "x": [1.0], "sown": ["2023-05-01"]})])
    _, _, wx3 = run(tmp_path, mods, sites=more)
    assert set(read) == {("elevation", 1), *((s, 13) for s in tf.WEATHER)} and len(wx3) == len(wx) + 13
    _, _, wx4 = run(tmp_path, mods)  # the site is gone from the points table, and so are its days
    pd.testing.assert_frame_equal(wx, wx4)


def test_a_failed_read_keeps_what_was_read(tmp_path, mods, monkeypatch):
    mods, read = mods
    monkeypatch.setattr(prebuild.time, "sleep", lambda _: None)
    with monkeypatch.context() as down, pytest.raises(ConnectionError):
        down.setattr(tf.MODS["chirts-temperature"], "fetch", lambda *_, **__: (_ for _ in ()).throw(ConnectionError("down")))
        run(tmp_path, mods)
    wx = pd.read_parquet(tmp_path / "out" / "demo-weather.parquet")
    assert wx.precip_mm.notna().all() and "tmax_c" not in wx
    read.clear()
    _, _, wx = run(tmp_path, mods)
    assert "chirps-rainfall" not in {s for s, n in read if n} and wx.tmax_c.notna().all()


def test_without_a_cds_key_agera5_is_skipped(tmp_path, mods, monkeypatch):
    monkeypatch.setattr(tf.MODS["agera5-climate"], "open_store", lambda: (_ for _ in ()).throw(SystemExit("No CDS key.")))
    info, _, wx = run(tmp_path, mods[0])
    assert "et0" not in wx and wx.precip_mm.notna().all() and "skipped" in info["sources"]["agera5-climate"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, *sys.argv[1:]]))
