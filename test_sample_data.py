"""The made-up athlete: everything the dashboard reads is there, hangs together, and is plainly not a real person's.

  python3 -I test_sample_data.py
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))


def load_module(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, *parts))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sample = load_module("make_sample_data", "sample", "make_sample_data.py")
builder = load_module("build_local_dashboard", "build_local_dashboard.py")
coach_notes = load_module("coach_notes", "coach_notes.py")
END = date(2027, 3, 17)   # a Wednesday, so the current week is partly in the future


def generate(folder, end=END, seed=7):
    with contextlib.redirect_stdout(io.StringIO()):
        sample.make(folder, end=end, seed=seed)


def digest_of(folder):
    out = hashlib.sha256()
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            out.update(os.path.relpath(path, folder).encode())
            with open(path, "rb") as handle:
                out.update(handle.read())
    return out.hexdigest()


class SampleDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = cls.folder.name
        generate(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def path(self, name):
        inside = os.path.join(self.root, "out", name + ".json")
        return inside if os.path.exists(inside) else os.path.join(self.root, name + ".json")

    def data(self, name):
        with open(self.path(name), encoding="utf-8") as handle:
            return json.load(handle)

    def test_every_dataset_the_dashboard_reads_has_rows(self):
        for name in builder.DATASETS:
            with self.subTest(dataset=name):
                self.assertTrue(os.path.exists(self.path(name)), "missing file")
                self.assertTrue(self.data(name), "no rows")

    def test_same_seed_and_end_date_give_identical_files(self):
        with tempfile.TemporaryDirectory() as other:
            generate(other)
            self.assertEqual(digest_of(self.root), digest_of(other))

    def test_another_seed_gives_other_numbers(self):
        with tempfile.TemporaryDirectory() as other:
            generate(other, seed=8)
            self.assertNotEqual(digest_of(self.root), digest_of(other))

    def test_nothing_is_dated_after_the_end_date_except_plans(self):
        for name in ("sessions", "g_sessions", "garmin_daily", "g_days", "g_live_hist", "g_vo2", "g_race", "g_weight", "pb_timeline"):
            with self.subTest(dataset=name):
                self.assertLessEqual(max(row["date"] for row in self.data(name)), END.isoformat())

    def test_every_session_link_and_day_curve_has_its_file(self):
        sessions = self.data("g_sessions")
        self.assertTrue(any(s["trace"] for s in sessions))
        for s in sessions:
            if s["trace"]:
                self.assertTrue(os.path.exists(os.path.join(self.root, "garmin_connect", "sessions", s["id"] + ".json")), s["id"])
        curve_days = [d["date"] for d in self.data("g_days") if d["curves"]]
        self.assertTrue(curve_days)
        for day in curve_days:
            self.assertTrue(os.path.exists(os.path.join(self.root, "garmin_connect", "days", day + ".json")), day)

    def test_session_ids_are_plainly_made_up_and_unique(self):
        ids = [s["id"] for s in self.data("g_sessions")]
        self.assertEqual(len(ids), len(set(ids)))
        for value in ids:
            self.assertRegex(value, r"^9000\d{5}$")

    def test_the_lists_the_page_reads_from_the_top_are_newest_first(self):
        for name in ("g_sessions", "g_trace", "strength", "pb_timeline", "pr_sessions"):
            with self.subTest(dataset=name):
                dates = [row["date"] for row in self.data(name)]
                self.assertEqual(dates, sorted(dates, reverse=True))

    def test_todays_curve_stops_when_the_data_was_pulled_and_agrees_with_the_cards(self):
        with open(os.path.join(self.root, "garmin_connect", "days", END.isoformat() + ".json"), encoding="utf-8") as handle:
            day = json.load(handle)
        for series in ("hr", "bb", "stress"):
            self.assertLessEqual(day[series][-1][0], 21 * 60, series)
        row = next(r for r in self.data("garmin_daily") if r["date"] == END.isoformat())
        levels = [level for _, level in day["bb"]]
        self.assertEqual((min(levels), max(levels)), (row["bb_min"], row["bb_max"]))
        self.assertEqual(row["bb_drained"], row["bb_max"] - levels[-1])
        self.assertIn(f"{levels[-1]} now", self.data("g_read")[-1]["head"])

    def test_longest_and_biggest_records_come_from_the_session_list(self):
        log = self.data("sessions")
        records = {r["key"]: r for r in self.data("pbs")}

        def biggest_week(rows, field):
            weeks = {}
            for x in rows:
                day = date.fromisoformat(x["date"])
                monday = (day - timedelta(days=day.weekday())).isoformat()
                weeks[monday] = weeks.get(monday, 0) + x[field]
            best = max(weeks, key=weeks.get)
            return best, weeks[best]

        for sport, short in (("Run", "run"), ("Ride", "ride"), ("Swim", "swim")):
            with self.subTest(sport=sport):
                rows = [x for x in log if x["sport"] == sport]
                self.assertAlmostEqual(records[f"dist_{short}"]["value"], max(x["km"] for x in rows), places=1)
                self.assertAlmostEqual(records[f"time_{short}"]["value"], max(x["min"] for x in rows), places=1)
                monday, km = biggest_week(rows, "km")
                self.assertEqual(records[f"week_{short}"]["date"], monday)
                self.assertAlmostEqual(records[f"week_{short}"]["value"], km, places=1)
        for short in ("run", "ride"):
            self.assertEqual(records[f"climb_{short}"]["value"], max(x["elev_m"] for x in log if x["sport"] == short.title()))
        self.assertEqual(records["week_hours"]["date"], biggest_week(log, "min")[0])

    def test_leg_times_add_up_to_the_totals(self):
        live = {row["leg"]: row["time_s"] for row in self.data("g_live")}
        self.assertEqual(sum(v for k, v in live.items() if k != "Total"), live["Total"])
        calc = {}
        for row in self.data("race_calc"):
            calc.setdefault(row["scenario"], {})[row["leg"]] = row["time_s"]
        for scenario, legs in calc.items():
            with self.subTest(scenario=scenario):
                self.assertEqual(sum(v for k, v in legs.items() if k != "Total"), legs["Total"])
        for row in self.data("g_live_hist"):
            self.assertLessEqual(abs(row["swim_s"] + row["bike_s"] + row["run_s"] - row["time_s"]), 900)

    def test_the_week_is_monday_to_sunday_around_the_end_date(self):
        week = self.data("g_week")[0]
        monday = END - timedelta(days=END.weekday())
        self.assertEqual([d["date"] for d in week["days"]], [(monday + timedelta(days=i)).isoformat() for i in range(7)])
        for day in week["days"]:
            self.assertEqual(day["future"], day["date"] > END.isoformat())
            if day["future"]:
                self.assertEqual(day["done"], [])

    def test_the_race_is_ahead_and_the_current_phase_covers_the_end_date(self):
        phases = self.data("race_phases")
        self.assertTrue(any(p["start"] <= END.isoformat() <= p["end"] for p in phases))
        race_day = date.fromisoformat(max(p["end"] for p in phases))
        self.assertGreater(race_day, END + timedelta(days=150))
        self.assertEqual(race_day.weekday(), 6)

    def test_the_coach_notes_would_pass_the_lock(self):
        for entry in self.data("coach_notes"):
            self.assertTrue(coach_notes.readable(entry), entry.get("title"))

    def test_treadmill_runs_carry_no_distance_or_pace(self):
        runs = [s for s in self.data("g_sessions") if s["treadmill"]]
        self.assertTrue(runs)
        for s in runs:
            self.assertIsNone(s.get("km"))
            self.assertIsNone(s.get("pace_s"))


if __name__ == "__main__":
    unittest.main()
