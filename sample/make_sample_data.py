"""Writes a made-up athlete for the dashboard: about fourteen months of training for a half-distance triathlon.

Every number comes from the constants below and a seeded random generator. Nothing is read from anyone's data.

  python3 -I sample/make_sample_data.py [--end YYYY-MM-DD] [--seed 7] [--out sample/data]
  python3 -I build_local_dashboard.py --data sample/data

The same seed and end date give the same files. The trend datasets are not made up: analysis_trends.py computes them
from the generated daily values, as it would from recorded ones.
"""
import argparse
import importlib.util
import json
import math
import os
import random
import shutil
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN_NAME = "Sample half-distance plan"
SOURCE = "Garmin Connect"
PULLED_AT = 21 * 60                                    # today's data was pulled at 21:00
DOWS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ZONE_FLOORS = [95, 114, 133, 152, 171]                  # 50, 60, 70, 80 and 90% of a 190 bpm maximum
MAX_HR = 190
# training effect label -> (load per minute, average heart rate)
EFFORT = {"RECOVERY": (0.8, 122), "AEROBIC_BASE": (1.3, 139), "TEMPO": (2.0, 153), "LACTATE_THRESHOLD": (2.4, 163)}
# weekday -> planned sessions: (Garmin type, sport, name, minutes, label)
TEMPLATE = {
    0: [],
    1: [("running", "Run", "Threshold run", 45, "LACTATE_THRESHOLD")],
    2: [("lap_swimming", "Swim", "Technique swim", 45, "RECOVERY"), ("strength_training", "Strength", "Strength A", 40, "RECOVERY")],
    3: [("indoor_cycling", "Ride", "Tempo ride", 60, "TEMPO")],
    4: [("lap_swimming", "Swim", "Aerobic swim", 40, "AEROBIC_BASE")],
    5: [("road_biking", "Ride", "Long ride", 120, "AEROBIC_BASE")],
    6: [("running", "Run", "Long run", 70, "AEROBIC_BASE")],
}
LIFTS = [("Goblet squat", 24.0), ("Romanian deadlift", 50.0), ("Split squat", 16.0), ("Lat pulldown", 45.0),
         ("Dumbbell bench press", 20.0), ("Seated row", 40.0), ("Calf raise", 40.0)]


def iso(d):
    return d.isoformat()


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def mmss(seconds):
    seconds = int(round(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def hms(seconds):
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else mmss(rest)


def monday_of(d):
    return d - timedelta(days=d.weekday())


class Athlete:
    def __init__(self, end, seed):
        self.end = end
        self.rnd = random.Random(seed)
        self.first = end - timedelta(days=430)          # training history, for the records page
        self.wellness_from = end - timedelta(days=179)  # daily watch data

    def progress(self, d):
        """0 at the start of the daily data, 1 today: what improves, improves along this."""
        return clamp((d - self.wellness_from).days / 179, 0.0, 1.0)

    def lerp(self, d, a, b):
        return a + (b - a) * self.progress(d)

    # ── training ────────────────────────────────────────────────────────────
    def volume(self, d):
        ramp = 0.62 + 0.40 * clamp((d - self.first).days / (self.end - self.first).days, 0, 1)
        easy_week = (monday_of(d).toordinal() // 7) % 4 == 0
        return ramp * (0.68 if easy_week else 1.0)

    def sessions(self):
        out, n, d = [], 0, self.first
        while d <= self.end:
            week = monday_of(d).toordinal() // 7
            plan = list(TEMPLATE[d.weekday()])
            if d.weekday() == 5 and week % 2 == 0:
                plan.append(("running", "Run", "Brick run", 22, "TEMPO"))
            if d.weekday() == 6 and self.rnd.random() < 0.18:
                plan.append(("walking", "Other", "Walk", 50, "RECOVERY"))
            for slot, (kind, sport, name, minutes, label) in enumerate(plan):
                if self.rnd.random() < 0.09:
                    continue                              # sessions get missed
                if kind == "running" and name == "Threshold run" and week % 4 == 1:
                    kind, name = "treadmill_running", "Treadmill intervals"
                n += 1
                out.append(self.session(n, d, slot, kind, sport, name, minutes, label))
            d += timedelta(days=1)
        return out

    def session(self, n, d, slot, kind, sport, name, minutes, label):
        r = self.rnd
        mins = round(minutes * (1 if sport in ("Strength", "Other") else self.volume(d)) * r.uniform(0.92, 1.08), 1)
        per_min, hr = EFFORT[label]
        hr = hr + r.gauss(0, 3) - (7 if sport == "Swim" else 0) - (28 if sport == "Strength" else 0) - (30 if sport == "Other" else 0)
        hour = 7 + slot * 11 if d.weekday() < 5 else 9 + slot * 3
        treadmill = kind == "treadmill_running"
        s = {"id": f"9000{n:05d}", "date": iso(d), "start": f"{iso(d)} {min(hour, 20):02d}:{r.randrange(0, 60):02d}", "type": kind,
             "sport": sport, "name": name, "min": mins, "avg_hr": round(hr), "max_hr": round(min(hr + r.uniform(12, 24), MAX_HR - 2)),
             "te_aer": round(clamp(1.4 + per_min * mins / 90 + r.gauss(0, 0.2), 0.8, 4.6), 1),
             "te_an": round(clamp((per_min - 1.2) * r.uniform(0.6, 1.4), 0.0, 3.0), 1), "te_label": label,
             "load": round(per_min * mins * r.uniform(0.9, 1.1)), "bb": -round(mins * per_min / 9), "treadmill": treadmill,
             "km": None, "avg_w": None, "np_w": None, "cad": None, "pace_s": None, "kmh": None, "pace100": None, "pwz": None, "trace": False}
        if sport == "Run":
            base = self.lerp(d, 308, 290) if label == "LACTATE_THRESHOLD" else self.lerp(d, 322, 306) if label == "TEMPO" else self.lerp(d, 352, 334)
            pace = base + r.gauss(0, 5)
            s.update(cad=round(r.gauss(171, 2)), avg_w=round(self.lerp(d, 252, 268) + r.gauss(0, 9)))
            if not treadmill:
                s.update(pace_s=round(pace), km=round(mins * 60 / pace, 2))
        elif sport == "Ride":
            kmh = self.lerp(d, 27.4, 29.6) + r.gauss(0, 0.7) + (1.2 if kind == "indoor_cycling" else 0)
            watts = self.lerp(d, 158, 178) + (18 if label == "TEMPO" else 0) + r.gauss(0, 7)
            s.update(kmh=round(kmh, 1), km=round(kmh * mins / 60, 2), avg_w=round(watts), np_w=round(watts * r.uniform(1.03, 1.09)), cad=round(r.gauss(86, 2)))
        elif sport == "Swim":
            pace100 = self.lerp(d, 127, 117) + r.gauss(0, 2.5)
            s.update(pace100=round(pace100), km=round(mins * 60 * 0.78 / pace100 / 10, 2), cad=round(r.gauss(28, 1)))
        elif sport == "Other":
            s.update(km=round(mins / 11.5, 2))
        s["hrz"] = self.zone_seconds(s["avg_hr"], mins)
        return s

    def zone_seconds(self, avg_hr, mins):
        centres = [(a + b) / 2 for a, b in zip(ZONE_FLOORS, ZONE_FLOORS[1:] + [MAX_HR])]
        weight = [math.exp(-((c - avg_hr) / 13.0) ** 2) for c in centres]
        total = sum(weight) or 1.0
        return [round(mins * 60 * w / total) for w in weight]

    # ── days ────────────────────────────────────────────────────────────────
    def days(self, sessions):
        r = self.rnd
        load = {}
        for s in sessions:
            load[s["date"]] = load.get(s["date"], 0) + s["load"]
        daily, status, kg_rows = [], [], []
        d = self.wellness_from
        while d <= self.end:
            window = [load.get(iso(d - timedelta(days=k)), 0) for k in range(28)]
            acute, chronic = 0.85 * sum(window[:7]), 0.85 * sum(window) / 4
            ratio = acute / chronic if chronic else 1.0
            strain = clamp(ratio - 1.0, -0.5, 0.7)
            sleep_h = clamp(r.gauss(7.35, 0.5) + (0.3 if d.weekday() >= 5 else 0), 5.4, 9.1)
            score = round(clamp(76 + (sleep_h - 7.35) * 13 + r.gauss(0, 5), 42, 96))
            hrv_base = self.lerp(d, 58, 65)
            hrv = round(hrv_base - strain * 9 + (sleep_h - 7.35) * 2 + r.gauss(0, 3.4))
            rhr = round(self.lerp(d, 54, 50) + strain * 3.5 + r.gauss(0, 1.1))
            stress = round(clamp(29 + strain * 11 + r.gauss(0, 4.5), 14, 62))
            bb_max = round(clamp(72 + (score - 76) * 0.8 - strain * 12 + r.gauss(0, 5), 34, 100))
            bb_min = round(clamp(17 - strain * 8 + r.gauss(0, 5), 5, bb_max - 20))
            bed = round(-0.85 + r.gauss(0, 0.35), 2)
            wake = round(bed + sleep_h + 0.3, 2)
            recent = [row["hrv"] for row in daily[-6:]] + [hrv]
            week_hrv = round(sum(recent) / len(recent), 1)
            row = {
                "date": iso(d), "rhr": rhr, "hr_min": rhr - r.randrange(1, 4), "hr_max": round(clamp(128 + load.get(iso(d), 0) / 5 + r.gauss(0, 8), 100, MAX_HR - 4)),
                "steps": round(clamp(r.gauss(8800, 2300), 2500, 19000)), "intensity_mod_min": r.randrange(5, 45), "intensity_vig_min": r.randrange(0, 40),
                "kcal_active": round(300 + load.get(iso(d), 0) * 3.2 + r.gauss(0, 60)), "stress_avg": stress, "stress_max": min(99, stress + r.randrange(40, 60)),
                "stress_rest_min": r.randrange(500, 700), "stress_low_min": r.randrange(250, 420), "stress_med_min": r.randrange(60, 180), "stress_high_min": r.randrange(5, 60),
                "bb_min": bb_min, "bb_max": bb_max, "bb_charged": bb_max - bb_min + r.randrange(-6, 7), "bb_drained": bb_max - bb_min + r.randrange(-6, 7), "floors": r.randrange(3, 22),
                "respiration_awake": round(r.gauss(14.6, 0.4), 1), "spo2_day": round(r.gauss(96, 0.8)), "sleep_h": round(sleep_h, 2), "deep_h": round(sleep_h * r.uniform(0.15, 0.21), 2),
                "rem_h": round(sleep_h * r.uniform(0.19, 0.25), 2), "awake_h": round(r.uniform(0.1, 0.6), 2), "nap_h": 0.0, "sleep_score": score, "respiration": round(r.gauss(13.4, 0.4), 1),
                "spo2": round(r.gauss(95, 0.9)), "sleep_stress": r.randrange(10, 26), "sleep_hr": rhr + r.randrange(1, 5), "awake_count": r.randrange(0, 4),
                "bedtime_h": bed, "waketime_h": wake, "hrv": hrv, "hrv_5min_high": hrv + r.randrange(14, 30), "hrv_weekly": week_hrv, "hrv_bal_low": round(hrv_base - 7),
                "hrv_bal_up": round(hrv_base + 7), "hrv_base7": week_hrv, "sleep_debt_h": round(max(0.0, 7.8 - sleep_h), 2), "bedtime_sd7": round(r.uniform(0.2, 0.7), 2),
            }
            row["light_h"] = round(max(0.0, sleep_h - row["deep_h"] - row["rem_h"]), 2)
            if d.weekday() == 0:
                kg = round(self.lerp(d, 73.6, 72.1) + r.gauss(0, 0.25), 1)
                row["weight_kg"] = kg
                kg_rows.append({"date": iso(d), "kg": kg})
            daily.append(row)

            ready = round(clamp(66 + (hrv - hrv_base) * 2.4 - strain * 34 + (score - 76) * 0.55 + r.gauss(0, 5), 8, 98))
            level = "POOR" if ready < 25 else "LOW" if ready < 50 else "MODERATE" if ready < 75 else "HIGH" if ready < 95 else "PRIME"
            acwr = "LOW" if ratio < 0.8 else "OPTIMAL" if ratio <= 1.3 else "HIGH" if ratio <= 1.5 else "VERY_HIGH"
            phrase = "RECOVERY_1" if ratio < 0.85 else "OVERREACHING_1" if ratio > 1.45 else "PRODUCTIVE_1" if ratio > 1.03 else "MAINTAINING_1"
            four_weeks = [s for s in sessions if 0 <= (d - date.fromisoformat(s["date"])).days < 28]
            low = sum(s["load"] for s in four_weeks if s["te_label"] in ("RECOVERY", "AEROBIC_BASE"))
            high = sum(s["load"] for s in four_weeks if s["te_label"] in ("TEMPO", "LACTATE_THRESHOLD"))
            ana = round(sum(s["load"] * s["te_an"] / 12 for s in four_weeks))
            total = low + high + ana or 1
            bands = {"low": (0.42, 0.66), "high": (0.24, 0.44), "ana": (0.04, 0.14)}
            limits = {f"lb_{k}_{edge}": round(total * share) for k, pair in bands.items() for edge, share in zip(("min", "max"), pair)}
            verdict = ("AEROBIC_LOW_SHORTAGE" if low < limits["lb_low_min"] else "AEROBIC_HIGH_SHORTAGE" if high < limits["lb_high_min"]
                       else "ABOVE_TARGETS" if low > limits["lb_low_max"] or high > limits["lb_high_max"] else "BALANCED")
            status.append({"date": iso(d), "curves": (self.end - d).days < 45, "phrase": phrase, "acute": round(acute), "chronic": round(chronic),
                           "chronic_min": round(chronic * 0.8, 1), "chronic_max": round(chronic * 1.5, 1), "ratio": round(ratio, 2), "acwr": acwr,
                           "lb_low": low, "lb_high": high, "lb_ana": ana, **limits, "lb_phrase": verdict, "ready": ready, "ready_level": level,
                           "ready_why": "GOOD_SLEEP" if score >= 80 else "RECOVERY_TIME" if strain > 0.2 else "BALANCED_LOAD", "recovery_h": max(0, round(18 + strain * 40 + r.gauss(0, 5))),
                           "bb_charged": row["bb_charged"], "bb_drained": row["bb_drained"], "bb_end": bb_min})
            d += timedelta(days=1)
        if kg_rows[-1]["date"] != iso(self.end):
            kg_rows.append({"date": iso(self.end), "kg": round(72.1 + r.gauss(0, 0.2), 1)})
        return daily, status[-140:], kg_rows

    # ── per-session traces and per-day curves ───────────────────────────────
    def trace(self, s):
        r = self.rnd
        seconds = int(s["min"] * 60)
        step = max(5, seconds // 700)
        t = list(range(0, seconds + 1, step))
        hard = s["te_label"] in ("TEMPO", "LACTATE_THRESHOLD")
        speed = None if s["treadmill"] else {"Run": 1000 / s["pace_s"] if s["pace_s"] else None, "Ride": s["kmh"] / 3.6 if s["kmh"] else None,
                                             "Swim": 100 / s["pace100"] if s["pace100"] else None}.get(s["sport"])
        out = {"id": s["id"], "t": t, "hr": [], "speed": [] if speed else None, "pwr": [] if s["avg_w"] else None, "cad": [] if s["cad"] else None}
        drift_speed = drift_power = 0.0
        for x in t:
            drift_speed = 0.9 * drift_speed + r.gauss(0, 0.008)
            drift_power = 0.8 * drift_power + r.gauss(0, 0.018)
            warm = 1 - math.exp(-x / 240)
            wave = (math.sin(x / 150) if hard and 600 < x < seconds - 300 else 0) * 1.0
            out["hr"].append(round(clamp(92 + (s["avg_hr"] - 92) * warm + wave * 9 + r.gauss(0, 1.6), 75, s["max_hr"])))
            if speed:
                out["speed"].append(round(max(0.2, speed * (1 + wave * 0.1 + drift_speed)), 2))
            if s["avg_w"]:
                out["pwr"].append(round(max(0, s["avg_w"] * (1 + wave * 0.17 + drift_power))))
            if s["cad"]:
                out["cad"].append(round(max(0, r.gauss(s["cad"], 1.4))))
        return out

    def day_curves(self, row, todays, until=1440):
        r = self.rnd
        wake_min, bed_min = int(row["waketime_h"] * 60), int((row["bedtime_h"] + 24) * 60)
        events = [{"type": "SLEEP", "at": 0, "min": wake_min, "impact": row["bb_charged"], "feedback": "RESTFUL_SLEEP"}]
        busy = []
        for s in todays:
            at = int(s["start"][11:13]) * 60 + int(s["start"][14:16])
            busy.append((at, at + int(s["min"]), s["avg_hr"]))
            events.append({"type": "ACTIVITY", "at": at, "min": int(s["min"]), "impact": s["bb"], "feedback": "EXERCISE"})
        def effort_at(minute):
            return next((beat for start, stop, beat in busy if start <= minute < stop), None)

        peak_at, span = wake_min // 4 * 4, row["bb_max"] - row["bb_min"]
        cost = {m: 4 if effort_at(m) else 1 for m in range(peak_at + 4, 1440, 4)}      # training drains four times as fast
        hr, bb, stress, spent = [], [], [], 0
        for minute in range(0, min(until + 1, 1440), 4):
            asleep = minute < wake_min or minute >= bed_min
            effort = effort_at(minute)
            beat = effort if effort else row["sleep_hr"] if asleep else row["rhr"] + 18
            hr.append([minute, round(clamp(beat + r.gauss(0, 2 if asleep else 5), row["hr_min"], MAX_HR - 3))])
            if minute <= peak_at:
                level = row["bb_min"] + span * minute / max(1, peak_at)
            else:
                spent += cost[minute]
                level = row["bb_max"] - span * spent / sum(cost.values())
            bb.append([minute, round(level)])
            stress.append([minute, round(clamp((9 if asleep else row["stress_avg"] + 6) + r.gauss(0, 5 if asleep else 14), 1, 99))])
        return {"date": row["date"], "pulled": f"{row['date']} 21:00", "hr": hr, "bb": bb, "stress": stress, "hr_rest": row["rhr"],
                "hr_min": row["hr_min"], "hr_max": row["hr_max"], "bb_events": [e for e in events if e["at"] <= until]}


# ── tables built from the simulated sessions and days ──────────────────────
def training_tables(a, sessions):
    recent = (a.end - timedelta(days=109)).isoformat()
    garmin = [s for s in sessions if s["date"] >= recent]
    for s in garmin:
        s["trace"] = s["sport"] != "Strength"
    log = [{"id": ("g" + s["id"]) if s["date"] >= recent else "s" + s["id"], "date": s["date"], "sport": s["sport"],
            "type": {"Run": "Run", "Ride": "VirtualRide" if s["type"] == "indoor_cycling" else "Ride", "Swim": "Swim", "Strength": "WeightTraining"}.get(s["sport"], "Walk"),
            "km": s["km"] or 0, "min": s["min"], "elev_m": round(s["km"] * a.rnd.uniform(4, 11)) if s["km"] and s["sport"] in ("Run", "Ride") and s["type"] != "indoor_cycling" else 0,
            "effort": round(s["load"] * 0.75), "source": "Garmin" if s["date"] >= recent else "Strava"} for s in sessions]
    zones = [{"id": s["id"], "date": s["date"], "sport": s["sport"], "name": s["name"], **{f"z{i + 1}_min": round(v / 60, 1) for i, v in enumerate(s["hrz"])}}
             for s in sessions if s["date"] >= (a.end - timedelta(days=300)).isoformat()]
    km = lambda sport: round(sum(s["km"] or 0 for s in sessions if s["sport"] == sport))
    gear = [{"key": "road", "name": "Road bike", "type": "Bike", "km": km("Ride")}, {"key": "daily", "name": "Daily running shoes", "type": "Shoe", "km": round(km("Run") * 0.82)},
            {"key": "fast", "name": "Race shoes", "type": "Shoe", "km": round(km("Run") * 0.18)}]
    return garmin, log, zones, gear


def week_tables(a, garmin):
    monday = monday_of(a.end)
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        done = [s for s in garmin if s["date"] == iso(d)]
        free = list(done)
        plan = []
        for kind, sport, name, minutes, label in TEMPLATE[i]:
            planned = round(minutes * (1 if sport == "Strength" else a.volume(d)) / 5) * 5
            hit = next((s for s in free if s["sport"] == sport), None)
            if hit:
                free.remove(hit)
            plan.append({"name": name, "detail": f"{EFFORT[label][1]} bpm", "min": planned, "sport": sport, "kind": kind,
                         "status": "done" if hit else "missed" if d < a.end else "planned", "match": {"id": hit["id"], "min": hit["min"]} if hit else None})
        days.append({"date": iso(d), "dow": DOWS[i], "future": d > a.end, "today": d == a.end, "plan": plan, "rest": not plan, "no_plan": False, "changed": [],
                     "done": [{k: s[k] for k in ("id", "sport", "type", "name", "min", "load", "trace")} for s in done]})
    week = [{"start": iso(monday), "end": iso(monday + timedelta(days=6)), "elapsed": a.end.weekday() + 1, "days": days, "plan_name": PLAN_NAME}]
    coach = []
    for k in range(7):
        d = a.end + timedelta(days=k)
        items = TEMPLATE[d.weekday()]
        if not items:
            coach.append({"date": iso(d), "order": 0, "sport": None, "name": None, "detail": None, "min": None, "km": None, "plan": PLAN_NAME, "pulled": iso(a.end)})
        for order, (kind, sport, name, minutes, label) in enumerate(items):
            coach.append({"date": iso(d), "order": order, "sport": kind, "name": name, "detail": f"{EFFORT[label][1]} bpm",
                          "min": round(minutes * (1 if sport == "Strength" else a.volume(d)) / 5) * 5, "km": None, "plan": PLAN_NAME, "pulled": iso(a.end)})
    return week, coach


def session_notes(a, garmin, traces, week):
    review, trace_rows = [], []
    planned = {d["date"]: d["plan"] for d in week[0]["days"]}
    for s in garmin[-16:]:
        review.append({"id": s["id"], "lines": [f"{round(s['min'])} min at an average of {s['avg_hr']} bpm.", f"Garmin load {s['load']}."]})
    for s in [x for x in garmin if x["trace"]][-60:]:
        hr = traces[s["id"]]["hr"]
        half = len(hr) // 2
        first, second = round(sum(hr[:half]) / half), round(sum(hr[half:]) / (len(hr) - half))
        row = {"id": s["id"], "date": s["date"], "sport": s["sport"], "lines": [
            {"k": "Heart rate, halves", "v": f"{first} bpm in the first half, {second} bpm in the second."},
            {"k": "Consistency", "v": "Intervals show as waves in the heart rate." if s["te_label"] in ("TEMPO", "LACTATE_THRESHOLD") else "Steady after the warm-up."},
            {"k": "Coverage", "v": "Heart rate recorded for the whole session."}]}
        match = next((p for p in planned.get(s["date"], []) if p["match"] and p["match"]["id"] == s["id"]), None)
        if match:
            row["plan"] = {"name": match["name"], "detail": match["detail"], "min": match["min"], "lines": [f"{round(s['min'])} of {match['min']} planned minutes."]}
        else:
            row["note"] = "No planned workout is stored for this day."
        trace_rows.append(row)
    return review, trace_rows


def fitness_tables(a, garmin, daily, kg_rows):
    r = a.rnd
    kg_now = kg_rows[-1]["kg"]
    ftp_now = 226
    vo2, race, scores, lt = [], [], [], []
    for k in range(137, -1, -1):
        d = a.end - timedelta(days=k)
        v = a.lerp(d, 47.4, 50.2)
        t5k = round(1392 - (v - 47.4) * 27 + r.gauss(0, 4))
        race.append({"date": iso(d), "t5k": t5k, "t10k": round(t5k * 2.09), "thalf": round(t5k * 4.64), "tmar": round(t5k * 9.75)})
        if k % 5 == 0:
            vo2.append({"date": iso(d), "sport": "Run", "value": round(v + r.gauss(0, 0.2), 1), "shown": round(v)})
            lt += [{"date": iso(d), "series": "Heart rate", "value": round(a.lerp(d, 166, 168) + r.gauss(0, 0.6)), "sport": "running"},
                   {"date": iso(d), "series": "Pace", "value": round(a.lerp(d, 288, 274) + r.gauss(0, 1.5)), "sport": "running"},
                   {"date": iso(d), "series": "Power", "value": round(a.lerp(d, 292, 306) + r.gauss(0, 2)), "sport": "running"}]
        if k % 15 == 0:
            vo2.append({"date": iso(d), "sport": "Ride", "value": round(a.lerp(d, 49.1, 52.3) + r.gauss(0, 0.3), 1), "shown": round(a.lerp(d, 49.1, 52.3))})
        if k < 76:
            scores += [{"date": iso(d), "series": "Hill score", "value": round(a.lerp(d, 41, 52) + r.gauss(0, 1.2))},
                       {"date": iso(d), "series": "Hill strength", "value": round(a.lerp(d, 24, 33) + r.gauss(0, 1))},
                       {"date": iso(d), "series": "Hill endurance", "value": round(a.lerp(d, 29, 38) + r.gauss(0, 1))}]
        if k % 7 == 0 or k < 28:
            scores.append({"date": iso(d), "series": "Endurance score", "value": round(a.lerp(d, 5420, 6180) + r.gauss(0, 45))})
    endurance = [x for x in scores if x["series"] == "Endurance score"][-1]["value"]
    hill = [x for x in scores if x["series"] == "Hill score"][-1]["value"]
    last = race[-1]
    thr = [("VO₂ max, running", f"{vo2[-1]['value']:.1f}"), ("VO₂ max, cycling", "52.3"), ("Cycling FTP", f"{ftp_now} W"),
           ("Cycling FTP per kg", f"{ftp_now / kg_now:.2f} · at {kg_now:.1f} kg"), ("Running FTP", f"305 W · {305 / kg_now:.2f} W/kg"),
           ("Lactate threshold heart rate", "168 bpm"), ("Lactate threshold pace", "4:34 /km"), ("Maximum heart rate used", f"{MAX_HR} bpm"),
           ("Resting heart rate used", f"{daily[-1]['rhr']} bpm"), ("Endurance score", f"{endurance} · Trained"), ("Hill score", str(hill)), ("Fitness age", "27.5 · age 32"),
           ("Race prediction, 5 km", hms(last["t5k"])), ("Race prediction, 10 km", hms(last["t10k"])), ("Race prediction, half marathon", hms(last["thalf"]))]
    g_thr = [{"metric": m, "value": v, "date": iso(a.end - timedelta(days=4)), "source": SOURCE} for m, v in thr]
    bands = [("Recreational", 3000), ("Intermediate", 5100), ("Trained", 5800), ("Well trained", 6500), ("Expert", 7300), ("Superior", 8100), ("Elite", 8800)]
    g_endu = [{"name": n, "lo": lo, "hi": (bands[i + 1][1] - 1) if i + 1 < len(bands) else 10500} for i, (n, lo) in enumerate(bands)]

    perf_runs, perf_rides = [], []
    for s in garmin:
        d = date.fromisoformat(s["date"])
        if s["sport"] == "Run":
            moving = not s["treadmill"]
            perf_runs.append({"id": s["id"], "date": s["date"], "name": s["name"], "km": s["km"], "min": s["min"], "hr": s["avg_hr"], "te": s["te_aer"], "te_an": s["te_an"],
                              "load": s["load"], "treadmill": s["treadmill"], "pace_s": s["pace_s"], "gap_s": s["pace_s"] - r.randrange(2, 7) if moving else None, "cad": s["cad"],
                              "stride_cm": round(a.lerp(d, 101, 106) + r.gauss(0, 1.5)) if moving else None, "gct_ms": round(r.gauss(252, 5)), "gct_bal": round(r.gauss(49.8, 0.3), 1),
                              "vosc_cm": round(r.gauss(8.7, 0.25), 1), "vratio": round(r.gauss(8.2, 0.25), 1) if moving else None, "loss_pct": round(r.gauss(5.4, 0.3), 1) if moving else None,
                              "power_w": s["avg_w"], "np_w": s["avg_w"] + r.randrange(2, 12)})
        elif s["sport"] == "Ride":
            kg = min(kg_rows, key=lambda w: abs((date.fromisoformat(w["date"]) - d).days))
            curve = {sec: round(watts * r.uniform(0.9, 1.0) * (s["avg_w"] / 185)) for sec, watts in
                     ((5, 720), (30, 465), (60, 370), (120, 305), (300, 262), (600, 249), (1200, 236), (1800, 224), (3600, 205)) if sec <= s["min"] * 60}
            share = [0.2, 0.42, 0.22, 0.1, 0.04, 0.015, 0.005]
            perf_rides.append({"id": s["id"], "date": s["date"], "name": s["name"], "km": s["km"], "min": s["min"], "hr": s["avg_hr"], "te": s["te_aer"], "te_an": s["te_an"],
                               "load": s["load"], "type": s["type"], "kg": kg["kg"], "kg_date": kg["date"], "kmh": s["kmh"], "avg_w": s["avg_w"], "np_w": s["np_w"],
                               "vi": round(s["np_w"] / s["avg_w"], 2), "cad": s["cad"], "z_s": [round(s["min"] * 60 * x) for x in share], "best": {str(k): v for k, v in curve.items()}})
    rides = perf_rides[-40:]
    g_curve = []
    for sec, watts in ((1, 810), (5, 742), (10, 668), (30, 486), (60, 384), (120, 318), (300, 271), (600, 252), (1200, 241), (1800, 229), (3600, 209), (5400, 196), (7200, 188)):
        ride = rides[r.randrange(len(rides))]
        g_curve.append({"dur_s": sec, "watts": watts, "date": ride["date"], "id": ride["id"], "kg": ride["kg"], "kg_date": ride["kg_date"]})
    meta = [{"key": "gc_pulled", "text": f"Sample data to {iso(a.end)}"}, {"key": "pb_source", "text": "Made-up records"}, {"key": "skipped", "text": ""}]
    return {"g_vo2": vo2, "g_race": race, "g_scores": scores, "g_lt": lt, "g_thr": g_thr, "g_endu": g_endu, "g_weight": kg_rows,
            "perf_runs": perf_runs, "perf_rides": perf_rides, "g_curve": g_curve, "perf_meta": meta}


def race_tables(a, garmin, race_pred):
    prep = monday_of(a.end) - timedelta(days=70)
    phases, start = [], prep
    for name, weeks in (("Prep", 12), ("Base", 12), ("Build", 10), ("Peak", 5), ("Taper", 2)):
        end = start + timedelta(days=7 * weeks - 1)
        phases.append({"phase": name, "start": iso(start), "end": iso(end), "weeks": weeks})
        start = end + timedelta(days=1)
    order = ["Swim", "Bike", "Run", "Transitions"]
    goal = {"Swim": 2340, "Bike": 9720, "Run": 6180, "Transitions": 360}
    targets = [{"leg": "Swim", "distance": "1.9 km", "time": hms(goal["Swim"]), "pace": "2:03 /100 m"}, {"leg": "Bike", "distance": "90 km", "time": hms(goal["Bike"]), "pace": "33.3 km/h"},
               {"leg": "Run", "distance": "21.1 km", "time": hms(goal["Run"]), "pace": "4:53 /km"}, {"leg": "Total", "distance": "", "time": hms(sum(goal.values())), "pace": ""},
               {"leg": "Transitions", "distance": "", "time": hms(goal["Transitions"]), "pace": ""}]

    hist = []
    for k in range(83, -1, -1):
        d = a.end - timedelta(days=k)
        done = 1 - k / 83
        half = next(x["thalf"] for x in race_pred if x["date"] == iso(d))
        swim, bike, run = round(2330 - 130 * done + a.rnd.gauss(0, 7)), round(10180 - 440 * done + a.rnd.gauss(0, 22)), round(half * 1.058)
        total = swim + bike + run + 480
        hist.append({"date": iso(d), "time_s": total, "low_s": round(total * 0.972), "high_s": round(total * 1.036), "swim_s": swim, "bike_s": bike, "run_s": run})
    last = hist[-1]
    now = {"Swim": last["swim_s"], "Bike": last["bike_s"], "Run": last["run_s"], "Transitions": 480}
    basis = {"Swim": ("Pool pace over 1.9 km with an open-water factor.", "measured pool sessions", 3), "Bike": ("90 km at the share of FTP the long rides hold.", "Garmin FTP", 4),
             "Run": ("Half-marathon prediction plus the brick penalty.", "Garmin race prediction", 1), "Transitions": ("A fixed allowance.", "hand-set", None)}
    live = []
    for leg in order + ["Total"]:
        t = now.get(leg, sum(now.values()))
        text, source, age = basis.get(leg, ("Sum of the legs.", "", None))
        live.append({"leg": leg, "time_s": t, "time": hms(t), "low_s": round(t * 0.972), "high_s": round(t * 1.036), "low": hms(t * 0.972), "high": hms(t * 1.036), "basis": text, "source": source,
                     "evidence_date": iso(a.end - timedelta(days=age)) if age is not None else None, "age_days": age, "stale": False})

    calc, summary = [], []
    for scenario, gain, load in (("Today", 0.0, None), ("Race day, 50% load", 0.016, 0.5), ("Race day, 75% load", 0.036, 0.75), ("Race day, 100% load", 0.055, 1.0), ("Race day, 125% load", 0.066, 1.25)):
        legs = {leg: round(now[leg] * (1 - (gain if leg != "Transitions" else 0))) for leg in order}
        legs["Total"] = sum(legs.values())
        calc += [{"scenario": scenario, "leg": leg, "time_s": legs[leg], "time": hms(legs[leg]), "detail": "Made-up projection", "capacity": f"{round(100 * (0.86 + gain))}%"} for leg in order + ["Total"]]
        summary.append({"scenario": scenario, "total_s": legs["Total"], "total": hms(legs["Total"]), "load": load})

    inputs = [("Swim pace", "1:56 /100 m", "measured", "Recent pool sessions."), ("Open-water factor", "1.03", "hand-set", "Allowance over pool pace."),
              ("Cycling FTP", "226 W", "Garmin", "Latest value."), ("Share of FTP held for 90 km", "78%", "hand-set", "A planning assumption."),
              ("Half-marathon prediction", hms(race_pred[-1]["thalf"]), "Garmin", "Latest value."), ("Brick penalty", "5.8%", "measured", "Runs straight after rides."),
              ("Transitions", "8:00", "hand-set", "A fixed allowance.")]
    live_inputs = [{"item": i, "value": v, "source": s, "date": iso(a.end - timedelta(days=3)) if s != "hand-set" else None, "detail": t} for i, v, s, t in inputs]
    rides = [s for s in garmin if s["name"] == "Long ride"][-6:]
    live_rides = [{"date": s["date"], "name": s["name"], "km": s["km"], "kmh": s["kmh"], "avg_w": s["avg_w"], "type": s["type"], "model_kmh": round(s["kmh"] + a.rnd.gauss(0, 0.6), 1)} for s in rides]
    bricks = []
    for run in [s for s in garmin if s["name"] == "Brick run"][-4:]:
        ride = next((s for s in garmin if s["date"] == run["date"] and s["sport"] == "Ride"), None)
        if ride:
            ref = run["pace_s"] - a.rnd.randrange(12, 24)
            bricks.append({"date": run["date"], "name": run["name"], "id": run["id"], "ride_km": ride["km"], "ride_kmh": ride["kmh"], "run_km": run["km"], "run_pace_s": run["pace_s"],
                           "run_hr": run["avg_hr"], "ref_n": a.rnd.randrange(4, 11), "ref_pace_s": ref, "penalty_pct": round(100 * (run["pace_s"] / ref - 1), 1)})

    goal_rows = [{"leg": "Swim 1.9 km", "goal": "39:00", "marker": "Pool pace", "marker_now": "1:56 /100 m", "marker_goal": "1:50 /100 m"},
                 {"leg": "Bike 90 km", "goal": "2:42:00", "marker": "Cycling FTP", "marker_now": "226 W", "marker_goal": "245 W"},
                 {"leg": "Run 21.1 km", "goal": "1:43:00", "marker": "Half prediction", "marker_now": hms(race_pred[-1]["thalf"]), "marker_goal": "1:36:00"},
                 {"leg": "Transitions", "goal": "6:00", "marker": "Allowance", "marker_now": "8:00", "marker_goal": "6:00"},
                 {"leg": "Total", "goal": "5:10:00", "marker": "", "marker_now": "", "marker_goal": ""}]
    past = [("Swim", 1.5, 1795, 154), ("T1", None, 171, None), ("Bike", 40.0, 4520, 158), ("T2", None, 92, None), ("Run", 10.0, 2905, 166)]
    last_race = [{"leg": leg, "km": km, "sec": sec, "time": hms(sec), "avg_hr": hr, "decoupling_pct": None} for leg, km, sec, hr in past]
    course = [{"key": "swim", "item": "Swim", "detail": "One lake loop of 1.9 km."}, {"key": "bike", "item": "Bike", "detail": "Two rolling laps, 90 km."},
              {"key": "run", "item": "Run", "detail": "Three flat laps, 21.1 km."}, {"key": "date", "item": "Race day", "detail": "The Sunday that ends the taper."}]
    return {"race_phases": phases, "targets": targets, "g_live": live, "g_live_hist": hist, "g_live_inputs": live_inputs, "g_live_rides": live_rides, "g_live_bricks": bricks,
            "race_calc": calc, "race_summary": summary, "goal": goal_rows, "race": last_race, "course": course}


def distance_records(log):
    """The longest and biggest entries, read off the session list so that the pages agree with each other."""
    def clock(minutes):
        return f"{int(minutes) // 60}:{int(minutes) % 60:02d}"

    def entry(key, label, sport, value, display, when, sub=""):
        return {"group": "Distance and time", "key": key, "label": label, "sport": sport, "value": value, "lower_better": False, "display": display,
                "sub": sub, "date": when, "name": f"Sample {sport.lower()}", "source": "Garmin", "n": 1, "efforts": []}

    def biggest_week(rows, field):
        weeks = {}
        for x in rows:
            monday = iso(monday_of(date.fromisoformat(x["date"])))
            weeks[monday] = weeks.get(monday, 0) + x[field]
        return max(weeks.items(), key=lambda pair: pair[1])

    out = []
    for sport, noun, decimals in (("Run", "run", 1), ("Ride", "ride", 1), ("Swim", "swim", 2)):
        rows = [x for x in log if x["sport"] == sport]
        far, long = max(rows, key=lambda x: x["km"]), max(rows, key=lambda x: x["min"])
        monday, km = biggest_week(rows, "km")
        out += [entry(f"dist_{noun}", f"Longest {noun}", sport, far["km"], f"{far['km']:.{decimals}f} km", far["date"]),
                entry(f"time_{noun}", f"Longest {noun} by time", sport, long["min"], clock(long["min"]), long["date"], "h:mm"),
                entry(f"week_{noun}", f"Biggest week, {noun}", sport, round(km, 2), f"{km:.1f} km", monday)]
        if sport != "Swim":
            steep = max(rows, key=lambda x: x["elev_m"])
            out.append(entry(f"climb_{noun}", f"Most climb in a {noun}", sport, steep["elev_m"], f"{steep['elev_m']} m", steep["date"]))
    monday, minutes = biggest_week(log, "min")
    out.append(entry("week_hours", "Biggest training week", "Other", round(minutes, 1), clock(minutes), monday, "h:mm, all sessions"))
    return out


def strength_and_records(a, sessions, log):
    r = a.rnd
    gym = [s for s in sessions if s["sport"] == "Strength"]
    strength, strength_sessions, best = [], [], {}
    for index, s in enumerate(gym):
        growth = 1 + 0.18 * index / max(1, len(gym))
        picks = r.sample(LIFTS, 4)
        volume = 0
        for exercise, start_kg in picks:
            top = round(start_kg * growth * r.uniform(0.95, 1.05) * 2) / 2
            reps = r.choice([8, 10, 12])
            sets = 3
            kg_moved = round(top * reps * sets * 0.95)
            volume += kg_moved
            e1rm = round(top * (1 + reps / 30), 1)
            strength.append({"key": f"{s['id']}-{exercise}", "date": s["date"], "exercise": exercise, "sets": sets, "reps": reps * sets, "volume_kg": kg_moved,
                             "e1rm_kg": e1rm, "top_kg": top, "avg_rpe": round(r.uniform(6.5, 8.5), 1)})
            if top > best.get(exercise, (0,))[0]:
                best[exercise] = (top, e1rm, s["date"])
        strength_sessions.append({"id": s["id"], "date": s["date"], "name": s["name"], "min": s["min"], "logged": True, "volume_kg": volume})

    def some_earlier_day():
        return iso(a.end - timedelta(days=r.randrange(5, 200)))

    def record(group, key, label, sport, value, display, lower, sub=""):
        return {"group": group, "key": key, "label": label, "sport": sport, "value": value, "lower_better": lower, "display": display, "sub": sub,
                "date": some_earlier_day(), "name": f"Sample {sport.lower()}", "source": "Garmin", "n": 1, "efforts": []}

    pbs = [record("Running", key, label, "Run", sec, mmss(sec), True, f"{mmss(sec / km)} /km") for key, label, sec, km in
           (("Fastest400", "400 m", 84, 0.4), ("FastestHalfMile", "800 m", 181, 0.805), ("Fastest1k", "1 km", 232, 1.0), ("FastestMile", "1 mile", 392, 1.609),
            ("Fastest2Mile", "2 mile", 816, 3.219), ("Fastest5k", "5 km", 1334, 5.0), ("Fastest10k", "10 km", 2802, 10.0))]
    pbs += distance_records(log)
    pbs += [record("Cycling and swimming", "bike_40k", "Fastest 40 km ride", "Ride", 4262, hms(4262), True), record("Cycling and swimming", "swim_100", "Fastest 100 m swim", "Swim", 98, mmss(98), True, "per 100 m")]
    pbs += [record("Cycling power", f"power_{sec}", label, "Ride", watts, f"{watts} W", False) for sec, label, watts in
            ((5, "5 s", 742), (30, "30 s", 486), (60, "1 min", 384), (300, "5 min", 271), (1200, "20 min", 241), (3600, "1 h", 209))]
    for exercise, (top, e1rm, when) in sorted(best.items()):
        pbs.append({**record("Strength", "lift_" + exercise, exercise, "Strength", top, f"{top:g} kg", False, f"estimated 1-rep max {e1rm:g} kg"), "date": when})

    timeline = []
    for key, label, base in (("Fastest1k", "1 km", 232), ("Fastest5k", "5 km", 1334), ("Fastest10k", "10 km", 2802), ("bike_40k", "Fastest 40 km ride", 4262), ("swim_100", "Fastest 100 m swim", 98)):
        sport = "Ride" if key == "bike_40k" else "Swim" if key == "swim_100" else "Run"
        steps = [round(base * f) for f in (1.11, 1.07, 1.045, 1.02, 1.0)]
        for i, sec in enumerate(steps):
            when = a.end - timedelta(days=(len(steps) - i) * 78 - r.randrange(0, 40))
            timeline.append({"date": iso(when), "group": "Running" if sport == "Run" else "Cycling and swimming", "key": key, "label": label, "sport": sport, "display": hms(sec),
                             "prev": hms(steps[i - 1]) if i else None, "gain": mmss(steps[i - 1] - sec) if i else None, "source": "Garmin", "name": f"Sample {sport.lower()}", "current": i == len(steps) - 1})
    timeline.sort(key=lambda x: (x["date"], x["key"]), reverse=True)
    years = []
    for offset, factor in ((1, 1.05), (0, 1.0)):
        for key, label, base, km in (("Fastest1k", "1 km", 232, 1.0), ("FastestMile", "1 mile", 392, 1.609), ("Fastest5k", "5 km", 1334, 5.0), ("Fastest10k", "10 km", 2802, 10.0)):
            sec = round(base * factor)
            years.append({"year": a.end.year - offset, "key": key, "label": label, "value": sec, "display": mmss(sec), "pace": f"{mmss(sec / km)} /km"})
    pr = [{"date": x["date"], "name": x["name"], "sport": x["sport"], "source": "Garmin", "count": r.randrange(1, 4)} for x in timeline[:18]]
    return {"strength": strength, "strength_sessions": strength_sessions, "pbs": pbs, "pb_timeline": timeline, "pb_years": years, "pr_sessions": pr}


def read_notes(a, daily, status, now):
    rows = []
    by_day = {x["date"]: x for x in status}
    for d in daily[-120:]:
        s = by_day.get(d["date"], {})
        today = d["date"] == iso(a.end)
        rows.append({"date": d["date"], "head": f"Body Battery {d['bb_max']} high" + (f" · {now} now" if today else ""),
                     "lines": [f"HRV {d['hrv']} ms, balanced range {d['hrv_bal_low']} to {d['hrv_bal_up']} ms.", f"Slept {d['sleep_h']:.1f} h with a score of {d['sleep_score']}.",
                               f"Training readiness {s.get('ready', '—')}."], "pulled": f"{d['date']} 21:00", "final": not today})
    return rows


def coach_notes(a, garmin, daily):
    monday = monday_of(a.end)

    def facts(start, end):
        ses = [s for s in garmin if iso(start) <= s["date"] <= iso(end) and s["sport"] != "Other"]
        nights = [d for d in daily if iso(start) <= d["date"] <= iso(end)]
        hours = sum(s["min"] for s in ses) / 60
        hrv = round(sum(d["hrv"] for d in nights) / len(nights)) if nights else 0
        sleep = sum(d["sleep_h"] for d in nights) / len(nights) if nights else 0
        return len(ses), hours, hrv, sleep

    first = monday - timedelta(days=56)
    n, hours, hrv, sleep = facts(first, a.end)
    notes = [{"kind": "summary", "start": iso(first), "end": iso(a.end), "title": "Building the base", "written": iso(a.end),
              "text": f"You logged {n} sessions and {hours:.0f} hours in this stretch. Nightly HRV averaged {hrv} ms and sleep {sleep:.1f} h. The long ride and long run have grown a little at a time.",
              "next": "Keep the long sessions easy and protect the sleep before them."}]
    for index, title in enumerate(("Finding a rhythm", "Longer weekends", "Steady and consistent")):
        start = first + timedelta(days=21 * index)
        end = start + timedelta(days=20)
        n, hours, hrv, sleep = facts(start, min(end, a.end))
        notes.append({"kind": "block", "start": iso(start), "end": iso(end), "title": title,
                      "text": f"{n} sessions and {hours:.0f} hours, with HRV averaging {hrv} ms and sleep {sleep:.1f} h a night.", "next": "Add time to the long ride before adding intensity." if index == 2 else ""})
    for k in range(5, -1, -1):
        start = monday - timedelta(days=7 * k)
        n, hours, hrv, sleep = facts(start, min(start + timedelta(days=6), a.end))
        notes.append({"kind": "week", "start": iso(start), "title": "This week so far" if k == 0 else "A solid week" if n >= 6 else "A lighter week",
                      "text": f"{n} sessions, {hours:.1f} hours. HRV averaged {hrv} ms and you slept {sleep:.1f} h a night.", "next": "Finish the weekend sessions at an easy heart rate." if k == 0 else ""})
    return notes


def dump(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, separators=(",", ":"))


def make(out, end, seed=7):
    a = Athlete(end, seed)
    sessions = a.sessions()
    daily, status, kg_rows = a.days(sessions)
    garmin, log, zones, gear = training_tables(a, sessions)
    week, coach = week_tables(a, garmin)
    traces = {s["id"]: a.trace(s) for s in garmin if s["trace"]}
    review, trace_rows = session_notes(a, garmin, traces, week)
    fitness = fitness_tables(a, garmin, daily, kg_rows)
    curved = {x["date"] for x in status if x["curves"]}
    curves = {row["date"]: a.day_curves(row, [s for s in garmin if s["date"] == row["date"]], until=PULLED_AT if row["date"] == iso(end) else 1440)
              for row in daily if row["date"] in curved}
    now = curves[iso(end)]["bb"][-1][1]                     # the cards and the curve show the same Body Battery
    daily[-1]["bb_drained"] = status[-1]["bb_drained"] = daily[-1]["bb_max"] - now
    tables = {"sessions": log, "zones": zones, "gear": gear, "garmin_daily": daily, "g_days": status, "g_read": read_notes(a, daily, status, now),
              "zone_limits": [{"zone": i + 1, "from": lo, "to": (ZONE_FLOORS[i + 1] - 1) if i < 4 else MAX_HR} for i, lo in enumerate(ZONE_FLOORS)],
              "g_sessions": garmin, "g_review": review, "g_trace": trace_rows, "g_week": week, "garmin_coach": coach,
              **fitness, **race_tables(a, garmin, fitness["g_race"]), **strength_and_records(a, sessions, log)}

    for name in ("g_sessions", "g_trace", "strength"):
        tables[name] = tables[name][::-1]                   # the page reads these from the top: newest first

    shutil.rmtree(os.path.join(out, "out"), ignore_errors=True)
    shutil.rmtree(os.path.join(out, "garmin_connect"), ignore_errors=True)
    for name, rows in tables.items():
        dump(os.path.join(out, "out", name + ".json"), rows)
    dump(os.path.join(out, "coach_notes.json"), coach_notes(a, garmin, daily))
    for sid, trace in traces.items():
        dump(os.path.join(out, "garmin_connect", "sessions", sid + ".json"), trace)
    for day, curve in curves.items():
        dump(os.path.join(out, "garmin_connect", "days", day + ".json"), curve)

    # g_trends and g_weekday are computed from the generated days, by the same code that runs on recorded ones.
    spec = importlib.util.spec_from_file_location("analysis_trends", os.path.join(HERE, os.pardir, "analysis_trends.py"))
    trends = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trends)
    trends.write(os.path.join(out, "out"))


def main():
    parser = argparse.ArgumentParser(description="Write the made-up athlete the dashboard can be built from.")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(), help="the athlete's 'today' (default: today)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=os.path.join(HERE, "data"))
    args = parser.parse_args()
    make(args.out, end=args.end, seed=args.seed)
    print(f"Sample data to {args.end} written to {args.out}")


if __name__ == "__main__":
    main()
