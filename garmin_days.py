"""Per-session traces and per-day Garmin curves for the dashboard.

Pulled through Garmin Connect with the unofficial `garminconnect` library, read-only, using the tokens cached
in ~/.garminconnect (the same login garmin_metrics.py uses). It never asks for a password: without a valid
cache it stops and says so.

  python3 -I garmin_days.py [--days 30] [--status-since YYYY-MM-DD] [--sessions 60]

Writes, next to the other Garmin Connect pulls (all git-ignored with the rest of training_data):
  training_data/garmin_connect/sessions/<activityId>.json   heart rate, speed, power, cadence per second (thinned)
  training_data/garmin_connect/days/<date>.json             intraday heart rate, stress and Body Battery, the day's
                                                            Body Battery events, Garmin's readiness, training status
                                                            and load balance
Days and sessions already on disk are kept; today and yesterday are pulled again on every run.
"""
import argparse, json, os, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from garminconnect import Garmin

HERE = Path(__file__).resolve().parent
OUT = HERE / "training_data" / "garmin_connect"
ACTS = HERE / "training_data" / "garmin_personal" / "activities"
TOKENSTORE = str(Path(os.getenv("GARMINTOKENS", "~/.garminconnect")).expanduser())
MAX_POINTS = 700            # per session trace, after thinning


def log(msg):
    print(msg, flush=True)


def call(fn, *a, **k):
    """One Garmin call; None when it fails (one retry after a pause for a rate limit)."""
    for attempt in (0, 1):
        try:
            return fn(*a, **k)
        except Exception as e:                                   # noqa: BLE001
            if attempt == 0 and ("429" in str(e) or "Too Many" in str(e)):
                time.sleep(20)
                continue
            return None
    return None


def minutes_since_midnight(ts_ms, start_gmt_ms):
    return int(round((ts_ms - start_gmt_ms) / 60000))


def load_activities():
    acts = {}
    for f in sorted(ACTS.glob("*.json")):
        try:
            for a in json.load(open(f)):
                acts[a["activityId"]] = a
        except Exception:                                        # noqa: BLE001
            continue
    return acts


# ───────────────────────── sessions ─────────────────────────
def thin(rows, n):
    if len(rows) <= n:
        return rows
    step = len(rows) / n
    return [rows[int(i * step)] for i in range(n)]


def smooth(vals, w):
    """Centered moving mean over w samples, ignoring gaps."""
    out, half = [], w // 2
    for i in range(len(vals)):
        seg = [v for v in vals[max(0, i - half):i + half + 1] if v is not None]
        out.append(sum(seg) / len(seg) if seg else None)
    return out


def session_file(g, aid):
    d = call(g.get_activity_details, str(aid), maxchart=2000, maxpoly=0)
    if not d or not d.get("activityDetailMetrics"):
        return None
    idx = {m["key"]: m["metricsIndex"] for m in d.get("metricDescriptors", [])}
    ts_i = idx.get("directTimestamp")
    if ts_i is None:
        return None
    get = lambda m, key: (m[idx[key]] if key in idx and idx[key] < len(m) else None)   # noqa: E731
    rows = [m["metrics"] for m in d["activityDetailMetrics"] if m.get("metrics") and get(m["metrics"], "directTimestamp")]
    if len(rows) < 10:
        return None
    t0 = get(rows[0], "directTimestamp")
    cols = {"t": [round((get(r, "directTimestamp") - t0) / 1000) for r in rows]}
    for key, name, nd in (("directHeartRate", "hr", 0), ("directSpeed", "speed", 3), ("directPower", "pwr", 0), ("directRunCadence", "cad", 0),
                          ("sumDistance", "dist", 0), ("directBodyBattery", "bb", 0), ("directStrideLength", "stride", 0),
                          ("directGroundContactTime", "gct", 0), ("directVerticalOscillation", "vosc", 1)):
        v = [get(r, key) for r in rows]
        if key in ("directSpeed", "directPower"):
            v = smooth(v, 5)
        cols[name] = [None if x is None else (round(x, nd) if nd else int(round(x))) for x in v]
    keep = [i for i in range(len(rows)) if i % max(1, len(rows) // MAX_POINTS) == 0]
    out = {k: [v[i] for i in keep] for k, v in cols.items() if any(x is not None for x in v)}
    out["t"] = [cols["t"][i] for i in keep]
    return out


def pull_sessions(g, acts, limit):
    folder = OUT / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    todo = [a for a in sorted(acts.values(), key=lambda a: a.get("startTimeLocal", ""), reverse=True) if not (folder / f"{a['activityId']}.json").exists()][:limit]
    ok = 0
    for a in todo:
        s = session_file(g, a["activityId"])
        if s:
            s["id"] = str(a["activityId"])
            (folder / f"{a['activityId']}.json").write_text(json.dumps(s, separators=(",", ":")))
            ok += 1
        time.sleep(0.15)
    return ok, len(todo)


# ───────────────────────── days ─────────────────────────
def day_file(g, day, with_curves):
    out = {"date": day, "pulled": datetime.now().strftime("%Y-%m-%d %H:%M")}          # local time of this pull: the day's notes are built from it
    if with_curves:
        st = call(g.get_stress_data, day)
        if st and st.get("stressValuesArray") is not None:
            start = datetime.fromisoformat(st["startTimestampGMT"]).replace(tzinfo=timezone.utc)
            start_ms = int(start.timestamp() * 1000)
            loc = datetime.fromisoformat(st["startTimestampLocal"]).replace(tzinfo=timezone.utc)
            out["off_min"] = int((loc - start).total_seconds() // 60)
            out["stress"] = [[minutes_since_midnight(t, start_ms), v] for t, v in st["stressValuesArray"] if v is not None and v >= 0]
            d_ = {x["bodyBatteryValueDescriptorKey"]: x["bodyBatteryValueDescriptorIndex"] for x in st.get("bodyBatteryValueDescriptorsDTOList", [])}
            li, ti = d_.get("bodyBatteryLevel", 2), d_.get("timestamp", 0)
            out["bb"] = [[minutes_since_midnight(r[ti], start_ms), r[li]] for r in (st.get("bodyBatteryValuesArray") or []) if r[li] is not None]
            out["stress_avg"], out["stress_max"] = st.get("avgStressLevel"), st.get("maxStressLevel")
            out["start_ms"] = start_ms
        hr = call(g.get_heart_rates, day)
        if hr and hr.get("heartRateValues"):
            start_ms = out.get("start_ms") or int(datetime.fromisoformat(hr["startTimestampGMT"]).replace(tzinfo=timezone.utc).timestamp() * 1000)
            out["hr"] = [[minutes_since_midnight(t, start_ms), v] for t, v in hr["heartRateValues"] if v]
            out["hr_rest"], out["hr_min"], out["hr_max"] = hr.get("restingHeartRate"), hr.get("minHeartRate"), hr.get("maxHeartRate")
            out.setdefault("start_ms", start_ms)
        bb = call(g.get_body_battery, day, day)
        if bb:
            b = bb[0]
            out["bb_charged"], out["bb_drained"] = b.get("charged"), b.get("drained")
            base = out.get("start_ms")
            if base:
                out["bb_events"] = [{"type": e.get("eventType"), "at": minutes_since_midnight(int(datetime.fromisoformat(e["eventStartTimeGmt"]).replace(tzinfo=timezone.utc).timestamp() * 1000), base),
                                     "min": round((e.get("durationInMilliseconds") or 0) / 60000), "impact": e.get("bodyBatteryImpact"), "feedback": e.get("shortFeedback")} for e in (b.get("bodyBatteryActivityEvent") or [])]
            fb = b.get("bodyBatteryDynamicFeedbackEvent") or {}
            if fb:
                out["bb_feedback"] = {"level": fb.get("bodyBatteryLevel"), "short": fb.get("feedbackShortType"), "long": fb.get("feedbackLongType")}
    rd = call(g.get_training_readiness, day)
    if rd:
        r = rd[-1]
        out["readiness"] = {k: r.get(k) for k in ("score", "level", "feedbackShort", "feedbackLong", "sleepScore", "recoveryTime", "recoveryTimeFactorFeedback", "acwrFactorFeedback", "acuteLoad", "hrvFactorFeedback", "hrvWeeklyAverage", "sleepHistoryFactorFeedback", "stressHistoryFactorFeedback")}
    ts = call(g.get_training_status, day)
    if ts:
        dev = ((ts.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData") or {})
        d0 = next((v for v in dev.values() if v.get("primaryTrainingDevice")), next(iter(dev.values()), None))
        if d0:
            ac = d0.get("acuteTrainingLoadDTO") or {}
            out["status"] = {"phrase": d0.get("trainingStatusFeedbackPhrase"), "acute": ac.get("dailyTrainingLoadAcute"), "chronic": ac.get("dailyTrainingLoadChronic"),
                             "chronic_min": ac.get("minTrainingLoadChronic"), "chronic_max": ac.get("maxTrainingLoadChronic"), "ratio": ac.get("dailyAcuteChronicWorkloadRatio"), "acwr": ac.get("acwrStatus")}
        lb = ((ts.get("mostRecentTrainingLoadBalance") or {}).get("metricsTrainingLoadBalanceDTOMap") or {})
        b0 = next((v for v in lb.values() if v.get("primaryTrainingDevice")), next(iter(lb.values()), None))
        if b0:
            out["balance"] = {"low": b0.get("monthlyLoadAerobicLow"), "high": b0.get("monthlyLoadAerobicHigh"), "ana": b0.get("monthlyLoadAnaerobic"),
                              "low_min": b0.get("monthlyLoadAerobicLowTargetMin"), "low_max": b0.get("monthlyLoadAerobicLowTargetMax"),
                              "high_min": b0.get("monthlyLoadAerobicHighTargetMin"), "high_max": b0.get("monthlyLoadAerobicHighTargetMax"),
                              "ana_min": b0.get("monthlyLoadAnaerobicTargetMin"), "ana_max": b0.get("monthlyLoadAnaerobicTargetMax"), "phrase": b0.get("trainingBalanceFeedbackPhrase")}
    return out if len(out) > 2 else None


def pull_days(g, status_since, curve_days):
    folder = OUT / "days"
    folder.mkdir(parents=True, exist_ok=True)
    today = date.today()
    first = date.fromisoformat(status_since)
    ok = tried = 0
    d = first
    while d <= today:
        iso = d.isoformat()
        f = folder / f"{iso}.json"
        recent = (today - d).days <= 1
        wants_curves = (today - d).days < curve_days
        have = json.loads(f.read_text()) if f.exists() else None
        need = recent or have is None or (wants_curves and "hr" not in have and (today - d).days < curve_days and not have.get("no_curves"))
        if need:
            tried += 1
            r = day_file(g, iso, wants_curves)
            if r:
                if wants_curves and "hr" not in r:
                    r["no_curves"] = True
                f.write_text(json.dumps(r, separators=(",", ":")))
                ok += 1
            time.sleep(0.15)
        d += timedelta(days=1)
    return ok, tried


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="how many recent days get intraday curves")
    ap.add_argument("--status-since", default="2026-07-01", help="first day for Garmin's training status and readiness")
    ap.add_argument("--sessions", type=int, default=60, help="most traces to pull in one run")
    a = ap.parse_args()
    g = Garmin()
    try:
        g.login(TOKENSTORE)
    except Exception as e:                                       # noqa: BLE001
        log(f"no valid Garmin Connect login cached ({type(e).__name__}); run garmin_coach_week.py once to log in")
        return 1
    acts = load_activities()
    s_ok, s_try = pull_sessions(g, acts, a.sessions)
    d_ok, d_try = pull_days(g, a.status_since, a.days)
    log(f"Garmin days: {d_ok} of {d_try} days pulled; session traces: {s_ok} of {s_try} pulled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
