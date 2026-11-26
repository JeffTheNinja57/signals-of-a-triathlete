"""Pull Garmin's own performance metrics (VO2 max, race predictions, lactate threshold, FTP, hill and
endurance score, power curve, fitness age) through Garmin Connect with the unofficial `garminconnect`
library. The Personal API key (garmin_ingest.py) has none of these routes.

Read-only. Uses the tokens cached in ~/.garminconnect (the same login garmin_coach_week.py
creates) and never asks for a password: without a valid cache it stops and says so.

  python3 -I garmin_metrics.py [--since YYYY-MM-DD]

Output: training_data/garmin_connect/metrics.json (git-ignored with the rest of training_data).
"""
import argparse, json, os, sys
from datetime import date, datetime, timezone
from pathlib import Path

from garminconnect import Garmin

HERE = Path(__file__).resolve().parent
OUT = HERE / "training_data" / "garmin_connect"
TOKENSTORE = str(Path(os.getenv("GARMINTOKENS", "~/.garminconnect")).expanduser())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-01-01")
    a = ap.parse_args()
    today = date.today().isoformat()
    g = Garmin()
    try:
        g.login(TOKENSTORE)
    except Exception as e:
        print(f"no valid Garmin Connect login cached ({type(e).__name__}); run garmin_coach_week.py once to log in")
        return 1
    calls = {
        "max_range": lambda: g.get_max_metrics_range(a.since, today),
        "max_latest": lambda: g.get_max_metrics_latest(today),
        "race_pred": lambda: g.get_race_predictions(),
        "race_pred_range": lambda: g.get_race_predictions(a.since, today, "daily"),
        "lactate_latest": lambda: g.get_lactate_threshold(latest=True),
        "lactate_range": lambda: g.get_lactate_threshold(latest=False, start_date=a.since, end_date=today),
        "cycling_ftp": lambda: g.get_cycling_ftp(),
        "ftp_range_cycling": lambda: g.get_functional_threshold_power_range(a.since, today, sport="CYCLING"),
        "hill": lambda: g.get_hill_score(a.since, today),
        "endurance": lambda: g.get_endurance_score(a.since, today),
        "power_curve": lambda: g.get_power_curve(a.since, today, "cycling"),
        "fitness_age": lambda: g.get_fitness_age_details(),
    }
    out, status = {"pulled": datetime.now(timezone.utc).isoformat(timespec="seconds"), "since": a.since}, {}
    for name, fn in calls.items():
        try:
            out[name] = fn()
            status[name] = "ok"
        except Exception as e:
            status[name] = f"{type(e).__name__}: {str(e)[:60]}"
    out["status"] = status
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "metrics.json").write_text(json.dumps(out, default=str))
    ok = sum(v == "ok" for v in status.values())
    print(f"Garmin Connect metrics: {ok} of {len(status)} pulled" + ("" if ok == len(status) else f" (failed: {', '.join(k for k, v in status.items() if v != 'ok')})"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
