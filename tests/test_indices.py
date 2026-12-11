# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyclimatrends @ git+https://github.com/AgrDataSci/pyclimatrends@023d12cae6105d39ff1dea2e3eebe7e25481ee27",
#   "numpy",
#   "pandas",
#   "pyarrow",
# ]
# ///
"""Offline test of skills/climate-hazards/scripts/indices.py, the same checks as tests/test_indices.R.

    uv run tests/test_indices.py

Keep the pyclimatrends commit above the same as in indices.py.
"""

import contextlib
import importlib.util
import io
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "climate-hazards"
REF = SKILL / "references"
SERIES = REF / "reference_series.csv"

spec = importlib.util.spec_from_file_location("indices", SKILL / "scripts" / "indices.py")
indices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(indices)

pin = re.compile(r"pyclimatrends @ git\+https://github.com/AgrDataSci/pyclimatrends@(\w+)")
assert pin.search((SKILL / "scripts" / "indices.py").read_text())[1] == pin.search(Path(__file__).read_text())[1], \
    "indices.py and this test pin different pyclimatrends commits"

tmp = Path(tempfile.mkdtemp())
failed = 0


def expect(ok, what):
    global failed
    print("ok  " if ok else "FAIL", what)
    failed += not ok


def run(inp, args):
    out = tmp / f"out{np.random.randint(1e9)}.csv"
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        status = indices.main([str(inp), str(out), *args])
    got = pd.read_csv(out, dtype={"id": str}) if status == 0 else None
    return status, got, err.getvalue()


def series():
    return pd.read_csv(SERIES, dtype={"id": str})


def save(x, name):
    path = tmp / name
    x.to_csv(path, index=False)
    return path


values = pd.read_csv(REF / "reference_values.csv", dtype={"id": str})
for case, v in values.groupby("case", sort=False):
    status, got, _ = run(SERIES, v["args"].iloc[0].split())
    g = np.array([got.loc[got["id"] == i, k].iloc[0] for i, k in zip(v["id"], v["index"])], dtype=float)
    expect(status == 0 and np.all(np.abs(g - v["value"]) <= 1e-6 * np.maximum(1, np.abs(v["value"]))),
           f"{case}, {len(v)} values")

frost = pd.read_csv(REF / "reference_late_frost.csv", dtype={"id": str})
status, got, _ = run(SERIES, ["--index", "late_frost"])
expect(status == 0 and got[["id", "date", "event", "duration"]].equals(frost[["id", "date", "event", "duration"]])
       and np.allclose(got["gdd"], frost["gdd"], rtol=1e-6, atol=1e-6), f"late_frost, {len(frost)} events")

# a missing day and a missing value: those ids get NA and complete = False, the others are computed
x = series()
x = x[~((x["id"] == "tropical") & (x["day"] == 10))]
x.loc[(x["id"] == "temperate") & (x["day"] == 50), "tmin"] = np.nan
status, got, msg = run(save(x, "gaps.csv"), ["--index", "rainfall,temperature"])
expect(list(got["complete"]) == [False, False, True] and got["MLDS"][:2].isna().all() and not np.isnan(got["MLDS"][2])
       and "tropical, temperate" in msg, "windows with gaps are listed and not computed")

# beyond 60 degrees ETo uses the 60 degree daylight values instead of NA
x = series()
x = x[x["id"] == "temperate"]
high, at60 = x.assign(id="lat78", lat=78), x.assign(id="lat60", lat=60)
status, got, _ = run(save(pd.concat([high, at60]), "polar.csv"), ["--index", "eto"])
expect(got["ETo"].notna().all() and np.isclose(got["ETo"][0], got["ETo"][1]), "ETo beyond 60 degrees uses the 60 degree row")

# a mistyped option stops the run instead of falling back to its default
status, _, msg = run(SERIES, ["--index", "gdd", "--tbas", "8"])
expect(status != 0 and "unknown option --tbas" in msg, "a mistyped option is refused")

# a join of two weather outputs on id and date, as pandas writes it: day and cell_lat get suffixes
x = series()
x["day_x"] = x["day_y"] = x.pop("day")
x["cell_lat_x"] = x.pop("lat")
status, got, _ = run(save(x, "joined.csv"), ["--index", "rainfall,eto", "--from", "0", "--to", "29"])
expect(status == 0 and (got["n_days"] == 30).all() and got["ETo"].notna().all(),
       "a joined file is read through its suffixed day and cell_lat columns")

# a window asked for beyond a point's rows is not computed: tropical's series ends early
x = series()
x = x[~((x["id"] == "tropical") & (x["day"] > 20))]
status, got, _ = run(save(x, "short.csv"), ["--index", "rainfall", "--from", "0", "--to", "29"])
expect(list(got["complete"]) == list(got["id"] != "tropical") and got.loc[got["id"] == "tropical", "MLDS"].isna().all(),
       "a window short of the period asked for is not computed")

# an id with leading zeros keeps them through a CSV input
x = series()
x.loc[x["id"] == "tropical", "id"] = "007"
status, got, _ = run(save(x, "zeros.csv"), ["--index", "gdd"])
expect("007" in list(got["id"]), "an id keeps its leading zeros")

# parquet in and out, as the weather skills write it
x = series()
x["date"] = pd.to_datetime(x["date"]).dt.date
x.to_parquet(tmp / "weather.parquet", index=False)
out = tmp / "out.parquet"
with contextlib.redirect_stderr(io.StringIO()):
    status = indices.main([str(tmp / "weather.parquet"), str(out), "--index", "gdd"])
expect(status == 0 and len(pd.read_parquet(out)) == 3, "parquet in and out")

# a port that drifts from climatrends stops the run before anything is written
real = indices.pc.rainfall
indices.pc.rainfall = lambda x: real(x) + 1
out = tmp / "drift.csv"
try:
    with contextlib.redirect_stderr(io.StringIO()):
        indices.main([str(SERIES), str(out), "--index", "rainfall"])
    stopped = False
except SystemExit as e:
    stopped = "does not match" in str(e)
indices.pc.rainfall = real
expect(stopped and not out.exists(), "a result that misses the reference values stops the run")

sys.exit(1 if failed else 0)
