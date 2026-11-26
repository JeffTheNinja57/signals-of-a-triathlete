"""Pull the scheduled Garmin Coach / calendar workouts for a week via python-garminconnect.

The Personal API key (garmin_ingest.py) has no calendar or training-plan routes, so this uses
Garmin Connect's web endpoints through the unofficial `garminconnect` library, which logs in
with your normal Garmin account (email, password, MFA) and caches tokens in ~/.garminconnect.

  pip install --upgrade garminconnect curl_cffi      # Python 3.12+
  python3 garmin_coach_week.py                       # today + 6 days (Coach publishes a rolling 7-day window)
  python3 garmin_coach_week.py --start YYYY-MM-DD --days 7

First run prompts for email / password / MFA code; later runs reuse the cached tokens.
Output: a short table on stdout, the raw JSON in training_data/garmin_coach/<start>_<end>.json, and
training_data/out/garmin_coach.json, the dataset the dashboard's Overview page shows.
`--cached-only` never prompts: without a valid cached login it stops (for scripted runs).
"""
import argparse, json, os
from datetime import date, datetime, timedelta, timezone
from getpass import getpass
from pathlib import Path

from garminconnect import Garmin

HERE = Path(__file__).resolve().parent
OUT = HERE / "training_data" / "garmin_coach"
DASH = HERE / "training_data" / "out"
TOKENSTORE = str(Path(os.getenv("GARMINTOKENS", "~/.garminconnect")).expanduser())


def login(cached_only=False):
    try:
        g = Garmin()
        g.login(TOKENSTORE)
        return g
    except Exception:
        if cached_only:
            raise SystemExit("no valid Garmin Connect login cached; run garmin_coach_week.py once to log in")
        email = os.getenv("GARMIN_EMAIL") or input("Garmin email: ").strip()
        password = os.getenv("GARMIN_PASSWORD") or getpass("Garmin password: ")
        g = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
        g.login(TOKENSTORE)
        return g


def write_dashboard_file(plans, start, end):
    """training_data/out/garmin_coach.json: one row per Coach task in the window (sport None = rest day)."""
    pulled = datetime.now(timezone.utc).isoformat(timespec="seconds")
    plan_name = plans[0].get("name") if plans else None
    rows = []
    for plan in plans:
        for t in plan.get("taskList", []):
            w = t.get("taskWorkout") or {}
            day = str(w.get("scheduledDate") or "")[:10]
            if not (str(start) <= day <= str(end)):
                continue
            has = bool(w.get("workoutName"))
            secs, meters = w.get("estimatedDurationInSecs"), w.get("estimatedDistanceInMeters")
            rows.append({"date": day, "order": t.get("workoutOrder", 1),
                         "sport": (w.get("sportType") or {}).get("sportTypeKey") if has else None,
                         "name": w.get("workoutName"), "detail": w.get("workoutDescription"),
                         "min": round(secs / 60) if secs else None,
                         "km": round(meters / 1000, 1) if meters else None,
                         "plan": plan_name, "pulled": pulled})
    rows.sort(key=lambda r: (r["date"], r["order"]))
    DASH.mkdir(parents=True, exist_ok=True)
    (DASH / "garmin_coach.json").write_text(json.dumps(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", help="YYYY-MM-DD, default today")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--cached-only", action="store_true", help="never prompt for a login")
    a = ap.parse_args()
    start = date.fromisoformat(a.start) if a.start else date.today()
    end = start + timedelta(days=a.days - 1)

    g = login(a.cached_only)
    result = {"start": str(start), "end": str(end)}
    result["scheduled_workouts"] = g.get_scheduled_workouts_by_period(str(start), str(end))
    result["calendar_week"] = g.get_calendar_week(str(start))
    result["adaptive_plans"] = []
    try:
        plans = g.get_active_training_plans(str(start)).get("trainingPlanList", [])
        result["active_training_plans"] = plans
        for p in plans:
            if p.get("trainingPlanCategory") == "FBT_ADAPTIVE":
                result["adaptive_plans"].append(g.get_adaptive_training_plan_by_id(p["trainingPlanId"]))
    except Exception as e:
        result["active_training_plans_error"] = repr(e)[:200]

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{start}_{end}.json"
    path.write_text(json.dumps(result, indent=1, default=str))

    # Garmin Coach (adaptive) workouts live in the plan's taskList, not in workoutScheduleByPeriod.
    # The coach only publishes a rolling 7-day window (today + 6); inside it, a slot with no workout is a rest day.
    # Days past the window are simply absent from the task list.
    rows = []
    for plan in result["adaptive_plans"]:
        for t in plan.get("taskList", []):
            w = t.get("taskWorkout") or {}
            day = str(w.get("scheduledDate") or "")[:10]
            if str(start) <= day <= str(end):
                rows.append((day, (w.get("sportType") or {}).get("sportTypeKey"), w.get("workoutName"),
                             w.get("workoutDescription"), w.get("estimatedDurationInSecs")))
    sched = result["scheduled_workouts"]
    for w in sched if isinstance(sched, list) else []:
        rows.append((w.get("date") or w.get("calendarDate"), None, w.get("workoutName") or w.get("title"), None, None))
    write_dashboard_file(result["adaptive_plans"], start, end)
    print(f"{start} .. {end}: {sum(1 for r in rows if r[2])} workouts, {sum(1 for r in rows if not r[2])} rest days")
    for day, sport, name, desc, secs in sorted(rows, key=lambda r: str(r[0])):
        print(" ", day, "|", sport or "-", "|", name or "rest day", "|", desc or "", "|",
              f"{secs // 60} min" if secs else "")
    print("raw JSON:", path)


if __name__ == "__main__":
    main()
