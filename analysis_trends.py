"""Plain trend statistics for the dashboard's key numbers: g_trends and g_weekday.

Reads the daily datasets in training_data/out (or the folder passed to write()) and writes g_trends and g_weekday
beside them: python3 -I analysis_trends.py. Standard library only.

For each metric, from the values Garmin recorded:
  usual range   the 10th to 90th percentile of the last 42 days, only with 14 or more values, and where the latest
                value sits against it (-1 below, 0 inside, 1 above).
  rate          the Theil-Sen slope (median of all pairwise slopes) over the last 28 days, per week, with an 80%
                interval from a moving-block bootstrap (7-day blocks, because neighbouring days are not independent).
                dir is 0 ("flat") when that interval includes zero, otherwise the sign of the slope.
  weekday       mean training minutes per weekday over the 8 weeks before this one, and this week's minutes so far.

Descriptive only: a rate is how the recorded values moved, not a forecast and not a cause.
"""
import json
import os
import random
import zlib
from datetime import date, timedelta

DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _d(iso):
    return date.fromisoformat(str(iso)[:10])


def quantile(sorted_vals, p):
    if not sorted_vals:
        return None
    pos = (len(sorted_vals) - 1) * p
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def own_range(values, lo=0.1, hi=0.9, min_n=14):
    v = sorted(float(x) for x in values if x is not None)
    if len(v) < min_n:
        return None
    return {"lo": quantile(v, lo), "hi": quantile(v, hi), "n": len(v)}


def position(value, rng):
    if rng is None or value is None:
        return None
    return -1 if value < rng["lo"] else 1 if value > rng["hi"] else 0


def theil_sen(points):
    """Median of the slopes between every pair of points with different x. None when no such pair exists."""
    s = []
    for i in range(len(points)):
        xi, yi = points[i]
        for j in range(i + 1, len(points)):
            xj, yj = points[j]
            if xj != xi:
                s.append((yj - yi) / (xj - xi))
    if not s:
        return None
    s.sort()
    return quantile(s, 0.5)


def _window(rows, key, today, days):
    t = _d(today)
    out = []
    for r in rows:
        v = r.get(key)
        if v is None:
            continue
        age = (t - _d(r["date"])).days
        if 0 <= age < days:
            out.append((days - 1 - age, float(v)))
    out.sort()
    return out


def trend(rows, key, today, days=28, min_n=8, block=7, n_boot=400):
    pts = _window(rows, key, today, days)
    if len(pts) < min_n or pts[-1][0] - pts[0][0] < days / 3:
        return None
    slope = theil_sen(pts)
    if slope is None:
        return None
    blocks = {}
    for x, y in pts:
        blocks.setdefault(x // block, []).append((x, y))
    blocks = list(blocks.values())
    rnd = random.Random(zlib.crc32(f"{key}|{today}|{len(pts)}".encode()))
    boots = []
    for _ in range(n_boot):
        sample = [p for _b in range(len(blocks)) for p in rnd.choice(blocks)]
        s = theil_sen(sample)
        if s is not None:
            boots.append(s)
    boots.sort()
    lo = quantile(boots, 0.1) if boots else slope
    hi = quantile(boots, 0.9) if boots else slope
    lo, hi = min(lo, slope), max(hi, slope)
    flat = lo <= 0 <= hi
    return {"per_week": 7 * slope, "per_week_lo": 7 * lo, "per_week_hi": 7 * hi, "dir": 0 if flat else (1 if slope > 0 else -1), "days": days, "n_trend": len(pts)}


def weekday_pattern(sessions, today, weeks=8):
    t = _d(today)
    monday = t - timedelta(days=t.weekday())
    mins = {}
    for s in sessions:
        if s.get("sport") == "Other" or s.get("min") is None:
            continue
        mins[_d(s["date"])] = mins.get(_d(s["date"]), 0.0) + float(s["min"])
    out = []
    for i, name in enumerate(DOW):
        usual = sum(mins.get(monday - timedelta(days=7 * k) + timedelta(days=i), 0.0) for k in range(1, weeks + 1)) / weeks
        day = monday + timedelta(days=i)
        out.append({"dow": name, "usual_min": round(usual, 1), "this_min": None if day > t else round(mins.get(day, 0.0), 1), "weeks": weeks})
    return out


# metric, dataset, value key, row filter, trend window (days), fewest values for a rate
SPECS = [
    ("hrv", "garmin_daily", "hrv", None, 28, 8), ("rhr", "garmin_daily", "rhr", None, 28, 8),
    ("sleep_h", "garmin_daily", "sleep_h", None, 28, 8), ("sleep_score", "garmin_daily", "sleep_score", None, 28, 8),
    ("stress_avg", "garmin_daily", "stress_avg", None, 28, 8), ("bb_max", "garmin_daily", "bb_max", None, 28, 8),
    ("ready", "g_days", "ready", None, 28, 8), ("acute", "g_days", "acute", None, 28, 8), ("chronic", "g_days", "chronic", None, 28, 8),
    ("form", "g_days", "form", None, 28, 8),
    ("vo2_run", "g_vo2", "value", lambda r: r.get("sport") == "Run", 120, 4), ("weight", "g_weight", "kg", None, 90, 4),
    ("endurance", "g_scores", "value", lambda r: r.get("series") == "Endurance score", 28, 8),
    ("hill", "g_scores", "value", lambda r: r.get("series") == "Hill score", 28, 8),
    ("t5k", "g_race", "t5k", None, 28, 8), ("t10k", "g_race", "t10k", None, 28, 8), ("thalf", "g_race", "thalf", None, 28, 8),
    ("race_live", "g_live_hist", "time_s", None, 28, 8),
]


def build(data, range_days=42):
    dated = [r["date"] for n in ("g_days", "garmin_daily") for r in data.get(n) or [] if r.get("date")]
    if not dated:
        return {"g_trends": [], "g_weekday": []}
    today = max(dated)[:10]
    g_days = [dict(r, form=(r["chronic"] - r["acute"]) if r.get("chronic") is not None and r.get("acute") is not None else None) for r in data.get("g_days") or []]
    sets = dict(data, g_days=g_days)
    rows = []
    for metric, name, key, keep, days, min_n in SPECS:
        src = sorted((r for r in sets.get(name) or [] if r.get(key) is not None and r.get("date") and (keep is None or keep(r))), key=lambda r: r["date"])
        if not src:
            continue
        last = src[-1]
        rng = own_range([v for _, v in _window(src, key, today, range_days)])
        tr = trend(src, key, today, days=days, min_n=min_n)
        row = {"metric": metric, "date": last["date"][:10], "value": last[key], "lo": rng and round(rng["lo"], 2), "hi": rng and round(rng["hi"], 2),
               "n": rng and rng["n"], "pos": position(float(last[key]), rng), "range_days": range_days}
        row.update({k: (round(v, 3) if isinstance(v, float) else v) for k, v in (tr or {"per_week": None, "per_week_lo": None, "per_week_hi": None, "dir": None, "days": days, "n_trend": 0}).items()})
        rows.append(row)
    return {"g_trends": rows, "g_weekday": weekday_pattern(data.get("sessions") or [], today)}


def write(out_dir):
    data = {}
    for name in {s[1] for s in SPECS} | {"sessions"}:
        path = os.path.join(out_dir, name + ".json")
        if os.path.exists(path):
            with open(path) as f:
                data[name] = json.load(f)
    built = build(data)
    for name, rows in built.items():
        with open(os.path.join(out_dir, name + ".json"), "w") as f:
            json.dump(rows, f)
        print(f"{name:12s} rows={len(rows):5d}")
    return built


if __name__ in ("__main__", "analysis_trends_exec"):
    write(os.path.join(os.path.dirname(os.path.abspath(__file__)), "training_data", "out"))
