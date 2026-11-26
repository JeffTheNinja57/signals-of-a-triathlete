"""Coach notes: the data Claude writes them from, and the lock that keeps finished weeks as they are.

  python3 -I coach_notes.py digest      the current week and block as compact JSON (read by the coach-notes prompt)
  python3 -I coach_notes.py due         exit 0 when today's notes are not written yet, 1 when they are
  python3 -I coach_notes.py snapshot    keep a copy of coach_notes.json before Claude edits it
  python3 -I coach_notes.py check       restore the copy if Claude changed a finished week or block, or broke the file

The notes live in training_data/coach_notes.json (git-ignored personal data). Entries:
  {kind: "summary", start, end, title, written, text, next}   the whole stretch from its start to today
  {kind: "block", start, end, title, text, next}              a stretch of two to three weeks
  {kind: "week", start (a Monday), title, text, next}         one Monday-to-Sunday week
A week is finished once its Sunday has passed; a block once its end has passed. Finished entries never change.
"""
import json, os, shutil, statistics, sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
NOTES = os.path.join(HERE, "training_data", "coach_notes.json")
SNAP = os.path.join(HERE, "training_data", "coach_notes.before.json")
DATA = os.path.join(HERE, "garmin-web", "data")
TODAY = date.today()
MONDAY = TODAY - timedelta(days=TODAY.weekday())


def load(path, default=None):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def finished(e):
    if e.get("kind") == "week":
        return date.fromisoformat(e["start"]) < MONDAY
    if e.get("kind") == "block":
        return date.fromisoformat(e["end"]) < TODAY
    return False


def dow(iso):
    return date.fromisoformat(iso).strftime("%a")


def digest():
    notes = load(NOTES, [])
    blocks = [e for e in notes if e.get("kind") == "block"]
    cur = next((b for b in blocks if b["start"] <= TODAY.isoformat() <= b["end"]), None)
    since = min(date.fromisoformat(cur["start"]) if cur else MONDAY, MONDAY) - timedelta(days=7)   # this block plus the week before, for comparison
    s0 = since.isoformat()
    sess = [{"dow": dow(s["date"])} | {k: s.get(k) for k in ("date", "type", "name", "min", "avg_hr", "max_hr", "load", "te_aer", "te_an", "avg_w")}
            | {"km": None if s.get("treadmill") else s.get("km"), "zone_min": [round(z / 60) for z in (s.get("hrz") or [])]}
            for s in load(os.path.join(DATA, "g_sessions.json"), []) if s["date"] >= s0]
    day_keys = ("hrv", "hrv_bal_low", "hrv_bal_up", "rhr", "sleep_h", "sleep_score", "bb_max", "bb_min", "stress_avg")
    whole_day = ("bb_max", "bb_min", "stress_avg")            # today's are partial (the day is not over), so they are left out
    gd = load(os.path.join(DATA, "garmin_daily.json"), [])
    days = [{"date": d["date"], "dow": dow(d["date"]), **{k: (None if d["date"] == TODAY.isoformat() and k in whole_day else d.get(k)) for k in day_keys}}
            for d in gd if d["date"] >= s0]
    # the athlete's usual range: the 60 days before this stretch, median and 10th-90th percentile
    b0 = (since - timedelta(days=60)).isoformat()
    base = {}
    for k in ("hrv", "rhr", "sleep_h", "sleep_score", "bb_max", "stress_avg"):
        v = sorted(d[k] for d in gd if b0 <= d["date"] < s0 and d.get(k) is not None)
        if len(v) >= 10:
            base[k] = {"median": round(statistics.median(v), 1), "p10": v[len(v) // 10], "p90": v[(9 * len(v)) // 10], "days": len(v)}
    status = [{k: d.get(k) for k in ("date", "phrase", "acute", "chronic", "lb_phrase")} for d in load(os.path.join(DATA, "g_days.json"), [])
              if d["date"] >= s0 and d.get("phrase")]
    week = (load(os.path.join(DATA, "g_week.json"), []) or [{}])[0]
    plan = [{"date": d["date"], "dow": dow(d["date"]), "plan": [{k: p.get(k) for k in ("sport", "name", "detail", "min", "status")} for p in d.get("plan", [])],
             "done": [x.get("name") for x in d.get("done", [])]} for d in week.get("days", [])]
    ahead = [{"dow": dow(r["date"])} | {k: r.get(k) for k in ("date", "sport", "name", "detail", "min")} for r in load(os.path.join(DATA, "garmin_coach.json"), [])
             if r["date"] > TODAY.isoformat() and r.get("sport")]
    phase = next((p for p in load(os.path.join(DATA, "race_phases.json"), []) if p["start"] <= TODAY.isoformat() <= p["end"]), None)
    live = next((r for r in load(os.path.join(DATA, "g_live.json"), []) if r.get("leg") == "Total"), None)
    goal = next((r for r in load(os.path.join(DATA, "targets.json"), []) if r.get("leg") == "Total"), None)
    print(json.dumps({
        "today": TODAY.isoformat(), "week_start": MONDAY.isoformat(), "coach_phase": phase,
        "editable": [e for e in notes if not finished(e)],
        "finished_titles": [f'{e["kind"]} {e["start"]}: {e["title"]}' for e in notes if finished(e)],
        "sessions": sess, "recovery_days": days, "usual_range": base, "garmin_status": status, "plan_this_week": plan, "plan_ahead": ahead,
        "if_raced_today": live and live.get("time"), "goal_time": goal and goal.get("time"),
    }, separators=(",", ":"), default=str))


def readable(e):
    """An entry the dashboard and the next run can read: a known kind, a text and real dates (a block also needs its end)."""
    if not (isinstance(e, dict) and e.get("kind") in ("summary", "block", "week") and e.get("text")):
        return False
    try:
        date.fromisoformat(e["start"])
        if e["kind"] == "block":
            date.fromisoformat(e["end"])
    except (KeyError, TypeError, ValueError):
        return False
    return True


def snapshot():
    """Keep a copy of the notes before Claude edits them. A first run starts an empty list, so there is a file to edit."""
    if not os.path.exists(NOTES):
        os.makedirs(os.path.dirname(NOTES), exist_ok=True)
        with open(NOTES, "w", encoding="utf-8") as handle:
            handle.write("[]\n")
    shutil.copy(NOTES, SNAP)


def check():
    before, after = load(SNAP), load(NOTES)
    ok = isinstance(after, list) and all(readable(e) for e in after)
    if ok and before:
        frozen = {(e["kind"], e["start"]): e for e in before if finished(e)}
        now = {(e["kind"], e["start"]): e for e in after}
        ok = all(now.get(k) == v for k, v in frozen.items())
    if not ok and before is not None:
        shutil.copy(SNAP, NOTES)
        print("coach notes: a finished week or block changed, or the file broke; kept the previous notes")
        return 1
    print("coach notes: checked")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "digest":
        digest()
    elif cmd == "due":
        s = next((e for e in load(NOTES, []) if e.get("kind") == "summary"), {})
        sys.exit(0 if s.get("written") != TODAY.isoformat() else 1)
    elif cmd == "snapshot":
        snapshot()
    elif cmd == "check":
        sys.exit(check())
    else:
        sys.exit(__doc__)
