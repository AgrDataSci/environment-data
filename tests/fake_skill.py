"""Stands in for `uv run` in the server's tests. Takes a skill script's command line and runs that skill's fetch() on the
synthetic stores of test_fetch.py, so the server is tested through the same command line and files it uses in earnest.

    python fake_skill.py skills/<skill>/scripts/fetch.py points.csv out.parquet [the script's options]

Elevation and soil read files no test can serve, so they return a value made from the latitude."""

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import test_fetch as tf  # noqa: E402

skill = Path(sys.argv[1]).parents[1].name
parser = argparse.ArgumentParser()
parser.add_argument("points"), parser.add_argument("out")
for option in ("--start", "--end", "--date-col", "--vars", "--props", "--depths"):
    parser.add_argument(option)
parser.add_argument("--days", type=int), parser.add_argument("--res", type=int)
given = parser.parse_args(sys.argv[2:])
points = pd.read_csv(given.points, dtype={"id": str})
module = tf.MODS[skill]

if skill in tf.STORES:
    lat, lon, variables, descending, _, _ = tf.STORES[skill]
    module.open_store = lambda: tf.store(lat, lon, variables, descending)
    if given.date_col:
        points = points.rename(columns={given.date_col: "date"})
    names = {"names": given.vars.split(",")} if given.vars else {}
    out = module.fetch(points, given.start, given.end, days=given.days, **names)
else:
    points = module.validate_points(points)
    if skill == "elevation":
        out = pd.DataFrame({"id": points.id, "elevation_m": (points.lat * 100).astype("float32")})
    else:
        props, depths = (given.props or module.DEFAULT_PROPS).split(","), (given.depths or module.DEFAULT_DEPTHS).split(",")
        known_props, known_depths = (module.STORE_PROPS, module.STORE_DEPTHS) if given.res == 1000 else (module.FACTOR, module.DEPTHS)
        if bad := sorted((set(props) - set(known_props)) | (set(depths) - set(known_depths))):
            raise ValueError(f"unknown {bad}")
        out = pd.DataFrame({"id": points.id, **{f"{p}_{d.replace('-', '_')}": points.lat.where(points.lat > 0) for p in props for d in depths}})
out.to_parquet(given.out, index=False)
