# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyclimatrends @ git+https://github.com/AgrDataSci/pyclimatrends@023d12cae6105d39ff1dea2e3eebe7e25481ee27",
#   "numpy",
#   "pandas",
#   "pyarrow",
# ]
# ///
"""Climate indices from daily weather, computed with pyclimatrends, the Python port of climatrends 1.3.0.

    uv run indices.py daily.parquet out.csv --index rainfall,temperature
    uv run indices.py daily.parquet out.csv --index gdd --tbase 8 --equation b --degree-days 900
    uv run indices.py daily.parquet out.csv --index crop_sensitive --from 45 --to 65
    uv run indices.py daily.parquet frost.csv --index late_frost --tbase 4 --tfrost -2

The same command line, inputs and outputs as indices.R, which stays the source of truth. Before computing,
the script runs every case in ../references against its R reference values and stops if one does not match,
so a result it writes has passed that check.

daily.parquet is the output of chirps-rainfall, chirts-temperature or agera5-climate, or their join on id and
date, or any table with id, date and the variables below. Columns are found by name: rain from precip_mm or
precip, Tmax from tmax_c or tmax, Tmin from tmin_c or tmin, latitude from cell_lat or lat (ETo only), day
(optional). Writes CSV if out ends in .csv, else parquet. One row per id, or one row per event for late_frost.
Indices are computed only on complete windows: an id whose rows stop short of the window asked for, or miss a
day or value, gets NA and complete = False, and is listed on stderr.

The pyclimatrends commit is pinned above, so every run uses the code that passed the reference check. To
update it, change the commit and run tests/test_indices.py.
"""

import re
import shlex
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyclimatrends as pc

INDICES = ["rainfall", "temperature", "gdd", "crop_sensitive", "eto", "late_frost"]
OPTIONS = ["index", "from", "to", "start", "end", "tbase", "equation", "tbase-max", "degree-days", "kc", "tfrost",
           "hts-mean", "hts-max", "hse", "cdi-mean", "cdi-max", "lethal"]
NAMES = {"rain": ["precip_mm", "precip"], "tmax": ["tmax_c", "tmax"],
         "tmin": ["tmin_c", "tmin"], "lat": ["cell_lat", "lat"]}
REFERENCES = Path(__file__).resolve().parent.parent / "references"
TOLERANCE = 1e-6  # relative to max(1, |value|), as in tests/test_indices.R
USAGE = """uv run indices.py daily.parquet out.csv --index rainfall,temperature,gdd,crop_sensitive,eto
  [--from DAY --to DAY | --start YYYY-MM-DD --end YYYY-MM-DD]
  [--tbase 10] [--equation default|a|b|c] [--tbase-max 45] [--degree-days N]
  [--kc 1] [--tfrost -2]
  [--hts-mean 32,35,38] [--hts-max 36,39,42] [--hse 31]
  [--cdi-mean 22,23,24] [--cdi-max 27,28,29] [--lethal 43,46,49]"""


class Refused(Exception):
    """A problem with the request, reported to the user as one line."""


def say(text):
    print(text, file=sys.stderr)


def parse_options(args):
    if len(args) % 2 != 0:
        raise Refused("each option needs a value")
    opt = {}
    for key, value in zip(args[0::2], args[1::2]):
        name = key[2:] if key.startswith("--") else key
        # a mistyped option would otherwise be stored, never read, and its default used without a word
        if name not in OPTIONS:
            raise Refused(f"unknown option {key}; options are " + ", ".join("--" + o for o in OPTIONS))
        opt[name.replace("-", "_")] = value
    return opt


def num(x, default=None):
    if x is None:
        return default
    return [float(v) for v in x.split(",")]


def one(x, default=None):
    return default if x is None else num(x)[0]


def read_table(path):
    if str(path).lower().endswith(".csv"):
        x = pd.read_csv(path, dtype={"id": str}, keep_default_na=True)
    else:
        x = pd.read_parquet(path)
    # joining two weather outputs on id and date suffixes the columns both have (day_x and day_y in pandas,
    # day.x and day.y in R); take the first of each under its own name, so --from, --to and ETo find them
    rename, taken = {}, set(x.columns)
    for c in x.columns:
        base = re.sub(r"[._][xy]$", "", c)
        if base != c and base not in taken:
            rename[c] = base
            taken.add(base)
    x = x.rename(columns=rename)
    x["id"] = x["id"].astype(str)  # identifiers stay text, leading zeros included
    x["date"] = pd.to_datetime(x["date"]).dt.normalize()
    return x


def write_table(x, path):
    if str(path).lower().endswith(".csv"):
        x.to_csv(path, index=False, na_rep="")
    else:
        x.to_parquet(path, index=False)


def pick(x, what, required):
    hit = [c for c in NAMES[what] if c in x.columns]
    if not hit:
        if required:
            raise Refused(f"no {what} column; expected one of " + ", ".join(NAMES[what]))
        return None
    return hit[0]


def complete_window(w, cols, opt):
    """One window per id, in date order. Complete when it spans the window asked for with every day and value."""
    w = w.sort_values("date")
    days = (w["date"].max() - w["date"].min()).days + 1
    spans = ((opt.get("from") is None or w["day"].min() == one(opt["from"]))
             and (opt.get("to") is None or w["day"].max() == one(opt["to"]))
             and (opt.get("start") is None or w["date"].min() == pd.Timestamp(opt["start"]))
             and (opt.get("end") is None or w["date"].max() == pd.Timestamp(opt["end"])))
    ok = bool(spans and len(w) == days and not w["date"].duplicated().any() and w[cols].notna().all().all())
    return w, ok


def per_id(w, idx, opt, col, quiet=False):
    out = []
    if "rainfall" in idx:
        out.append(pc.rainfall(w[col["rain"]].to_numpy(float)))
    if "temperature" in idx:
        out.append(pc.temperature(w[col["tmax"]].to_numpy(float), w[col["tmin"]].to_numpy(float)))
    tmax = w[col["tmax"]].to_numpy(float) if col["tmax"] else None
    tmin = w[col["tmin"]].to_numpy(float) if col["tmin"] else None
    if "gdd" in idx:
        args = dict(tmin=tmin, tbase=one(opt.get("tbase"), 10), equation=opt.get("equation", "default"))
        if opt.get("tbase_max") is not None:
            args["tbase_max"] = one(opt["tbase_max"])
        acc = pc.GDD(tmax, return_as="acc", **args)["gdd"].to_numpy()
        g = {"gdd": acc[-1]}
        if opt.get("degree_days") is not None:
            g["gdd_ndays"] = int(pc.GDD(tmax, return_as="ndays", degree_days=one(opt["degree_days"]), **args)["gdd"].iloc[0])
        out.append(pd.DataFrame([g]))
    if "crop_sensitive" in idx:
        out.append(pc.crop_sensitive(
            tmax, tmin,
            hts_mean_threshold=num(opt.get("hts_mean")), hts_max_threshold=num(opt.get("hts_max")),
            hse_threshold=num(opt.get("hse")), cdi_mean_threshold=num(opt.get("cdi_mean")),
            cdi_max_threshold=num(opt.get("cdi_max")), lethal_threshold=num(opt.get("lethal"))))
    if "eto" in idx:
        lat = None if col["lat"] is None else float(w[col["lat"]].iloc[0])
        # the FAO daylight table stops at 60 degrees
        if lat is not None and not np.isnan(lat) and abs(lat) > 60:
            if not quiet:
                say(f"{w['id'].iloc[0]}: latitude beyond 60 degrees, ETo uses the 60 degree daylight values")
            lat = float(np.sign(lat) * 60)
        if lat is not None and np.isnan(lat):
            lat = None
        month = None if lat is None else int(w["date"].iloc[0].month)
        e = pc.ETo(tmax, tmin, Kc=one(opt.get("kc"), 1), lat=lat, month=month)
        out.append(pd.DataFrame({"ETo": [float(np.asarray(e["ETo"])[0])]}))
    return pd.concat([o.reset_index(drop=True) for o in out], axis=1)


def compute(x, opt, quiet=False):
    """The indices for a daily table, as indices.R computes them. Returns the table and the ids not computed."""
    if opt.get("index") is None:
        raise Refused("give --index, one or more of " + ", ".join(INDICES))
    idx = opt["index"].split(",")
    bad = [i for i in idx if i not in INDICES]
    if bad:
        raise Refused(f"unknown index {', '.join(bad)}; choose from " + ", ".join(INDICES))
    if opt.get("equation") is not None and opt["equation"] not in ("default", "a", "b", "c"):
        raise Refused("--equation must be one of default, a, b, c")
    if opt.get("equation") == "c" and opt.get("tbase_max") is None:
        raise Refused("--equation c needs --tbase-max, the temperature above which growth no longer speeds up")
    if "late_frost" in idx and len(idx) > 1:
        raise Refused("late_frost returns one row per event, so run it on its own")

    needs_rain = "rainfall" in idx
    needs_temp = any(i != "rainfall" for i in idx)
    col = {"rain": pick(x, "rain", needs_rain), "tmax": pick(x, "tmax", needs_temp),
           "tmin": pick(x, "tmin", needs_temp), "lat": pick(x, "lat", False)}
    if "eto" in idx and col["lat"] is None and not quiet:
        say("no latitude column: ETo uses p = 0.27 for every id")

    # the window: days counted from each id's own day 0, or one calendar period for all
    if opt.get("from") is not None or opt.get("to") is not None:
        if "day" not in x.columns:
            raise Refused("--from and --to need a day column; fetch with --date-col and --days")
        x = x[(x["day"] >= one(opt.get("from"), -np.inf)) & (x["day"] <= one(opt.get("to"), np.inf))]
    if opt.get("start") is not None:
        x = x[x["date"] >= pd.Timestamp(opt["start"])]
    if opt.get("end") is not None:
        x = x[x["date"] <= pd.Timestamp(opt["end"])]
    if len(x) == 0:
        raise Refused("no rows left in the window")

    vars_ = ([col["rain"]] if needs_rain else []) + ([col["tmax"], col["tmin"]] if needs_temp else [])
    rows, gaps = [], []
    for id_ in pd.unique(x["id"]):
        w, ok = complete_window(x[x["id"] == id_], vars_, opt)
        head = pd.DataFrame({"id": [id_], "first_date": [w["date"].min().date()], "last_date": [w["date"].max().date()],
                             "n_days": [(w["date"].max() - w["date"].min()).days + 1], "complete": [ok]})
        if not ok:
            gaps.append(id_)
            if "late_frost" not in idx:
                rows.append(head)
            continue
        if "late_frost" in idx:
            ev = pc.late_frost(w[col["tmax"]].to_numpy(float), w[col["tmin"]].to_numpy(float),
                               dates=w["date"].to_numpy(), tbase=one(opt.get("tbase"), 4),
                               tfrost=one(opt.get("tfrost"), -2), equation=opt.get("equation", "b"))
            ev = ev.reset_index(drop=True)
            ev["event"] = ev["event"].astype(str)
            ev["date"] = pd.to_datetime(ev["date"]).dt.date
            ev.insert(0, "id", id_)
            rows.append(ev)
            continue
        rows.append(pd.concat([head, per_id(w, idx, opt, col, quiet)], axis=1))
    if not rows:
        raise Refused("no id has a complete window")
    # incomplete ids carry only the window columns; give them NA for every index
    full = []
    for r in rows:
        full += [c for c in r.columns if c not in full]
    res = pd.concat([r.reindex(columns=full) for r in rows], ignore_index=True)
    return res, gaps


def reference_check():
    """Run every reference case and compare with the R values. Returns the number of values checked."""
    series = read_table(REFERENCES / "reference_series.csv")
    values = pd.read_csv(REFERENCES / "reference_values.csv", dtype={"id": str})
    wrong = []
    for case, v in values.groupby("case", sort=False):
        args = shlex.split(v["args"].iloc[0])
        got, _ = compute(series, parse_options(args), quiet=True)
        got = got.set_index("id")
        for _, r in v.iterrows():
            g = float(got.loc[r["id"], r["index"]])
            if not abs(g - r["value"]) <= TOLERANCE * max(1, abs(r["value"])):
                wrong.append(f"{case} {r['id']} {r['index']}: {g} instead of {r['value']}")
    frost = pd.read_csv(REFERENCES / "reference_late_frost.csv", dtype={"id": str})
    got, _ = compute(series, {"index": "late_frost"}, quiet=True)
    same = (len(got) == len(frost)
            and list(got["id"]) == list(frost["id"])
            and [str(d) for d in got["date"]] == list(frost["date"])
            and list(got["event"]) == list(frost["event"])
            and list(got["duration"]) == list(frost["duration"])
            and all(abs(a - b) <= TOLERANCE * max(1, abs(b)) for a, b in zip(got["gdd"], frost["gdd"])))
    if not same:
        wrong.append("late_frost events differ from reference_late_frost.csv")
    if wrong:
        raise SystemExit("pyclimatrends does not match the climatrends reference values, so nothing was computed. "
                         "Do not report indices from this run.\n" + "\n".join(wrong[:20]))
    return len(values) + len(frost)


def main(argv):
    if len(argv) < 2 or any(a in ("-h", "--help") for a in argv):
        print(USAGE)
        return 1 if len(argv) < 2 else 0
    try:
        opt = parse_options(argv[2:])
        n = reference_check()
        say(f"reference check passed: pyclimatrends {pc.__version__} matched {n} climatrends 1.3.0 values")
        res, gaps = compute(read_table(argv[0]), opt)
    except Refused as e:
        say(f"error: {e}")
        return 1
    if gaps:
        say("not computed, window is short of the period asked for or has missing days or values: " + ", ".join(gaps))
    write_table(res, argv[1])
    say(f"wrote {len(res)} rows to {argv[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
