"""Tests for analysis_trends.py. Run: python3 -I test_analysis_trends.py"""
import importlib.util
import os
import random
import unittest
from datetime import date, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("analysis_trends", os.path.join(_HERE, "analysis_trends.py"))
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)


def days(n, end="2026-11-11"):
    e = date.fromisoformat(end)
    return [(e - timedelta(days=n - 1 - i)).isoformat() for i in range(n)]


class OwnRange(unittest.TestCase):
    def test_needs_fourteen_values(self):
        self.assertIsNone(T.own_range(list(range(13))))

    def test_middle_eighty_percent(self):
        r = T.own_range(list(range(1, 102)))            # 1..101
        self.assertAlmostEqual(r["lo"], 11.0)
        self.assertAlmostEqual(r["hi"], 91.0)
        self.assertEqual(r["n"], 101)

    def test_position(self):
        r = {"lo": 50, "hi": 60}
        self.assertEqual(T.position(49, r), -1)
        self.assertEqual(T.position(55, r), 0)
        self.assertEqual(T.position(61, r), 1)
        self.assertIsNone(T.position(55, None))


class TheilSen(unittest.TestCase):
    def test_exact_on_a_line(self):
        self.assertAlmostEqual(T.theil_sen([(x, 3 + 0.5 * x) for x in range(20)]), 0.5)

    def test_one_wild_point_does_not_move_it(self):
        pts = [(x, 2.0 * x) for x in range(21)]
        pts[10] = (10, 500.0)
        self.assertAlmostEqual(T.theil_sen(pts), 2.0, places=6)

    def test_needs_two_distinct_days(self):
        self.assertIsNone(T.theil_sen([(1, 5.0), (1, 6.0)]))


class Trend(unittest.TestCase):
    def test_steady_rise_is_up_at_the_right_rate(self):
        ds = days(28)
        rows = [{"date": d, "v": 50 + 0.5 * i} for i, d in enumerate(ds)]
        t = T.trend(rows, "v", ds[-1])
        self.assertEqual(t["dir"], 1)
        self.assertAlmostEqual(t["per_week"], 3.5, places=6)
        self.assertLessEqual(t["per_week_lo"], t["per_week"])
        self.assertGreaterEqual(t["per_week_hi"], t["per_week"])

    def test_noise_around_a_level_is_flat(self):
        rnd = random.Random(7)
        ds = days(28)
        rows = [{"date": d, "v": 60 + rnd.uniform(-5, 5)} for d in ds]
        self.assertEqual(T.trend(rows, "v", ds[-1])["dir"], 0)

    def test_too_few_values(self):
        ds = days(28)
        rows = [{"date": d, "v": 1.0 * i} for i, d in enumerate(ds)][-5:]
        self.assertIsNone(T.trend(rows, "v", ds[-1]))

    def test_values_outside_the_window_are_ignored(self):
        ds = days(60)
        rows = [{"date": d, "v": (100.0 if i < 32 else 10.0 + 0.0 * i)} for i, d in enumerate(ds)]
        self.assertEqual(T.trend(rows, "v", ds[-1])["dir"], 0)

    def test_same_input_same_output(self):
        rnd = random.Random(3)
        ds = days(28)
        rows = [{"date": d, "v": 60 + 0.3 * i + rnd.uniform(-4, 4)} for i, d in enumerate(ds)]
        self.assertEqual(T.trend(rows, "v", ds[-1]), T.trend(rows, "v", ds[-1]))


class Weekday(unittest.TestCase):
    def test_usual_and_this_week(self):
        # today is Wed 11 Nov 2026; the week starts Mon 9 Nov
        sessions = [{"date": "2026-11-10", "sport": "Strength", "min": 57.0},      # this week, Tuesday
                    {"date": "2026-11-03", "sport": "Run", "min": 40.0},           # last week, Tuesday
                    {"date": "2026-10-27", "sport": "Run", "min": 40.0},           # two weeks back, Tuesday
                    {"date": "2026-11-03", "sport": "Other", "min": 500.0}]        # walks and the like are left out
        w = T.weekday_pattern(sessions, "2026-11-11", weeks=8)
        self.assertEqual([r["dow"] for r in w], ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        self.assertAlmostEqual(w[1]["usual_min"], 10.0)                             # 80 minutes over 8 Tuesdays
        self.assertAlmostEqual(w[1]["this_min"], 57.0)
        self.assertEqual(w[0]["this_min"], 0.0)
        self.assertEqual(w[2]["this_min"], 0.0)                                     # today, nothing yet
        self.assertIsNone(w[3]["this_min"])                                         # Thursday has not happened


class Build(unittest.TestCase):
    def test_rows_for_a_daily_metric(self):
        ds = days(60)
        daily = [{"date": d, "hrv": 55 + (i % 7), "rhr": None} for i, d in enumerate(ds)]
        out = T.build({"garmin_daily": daily, "g_days": [{"date": ds[-1], "acute": 1, "chronic": 1}], "sessions": []})
        hrv = next(r for r in out["g_trends"] if r["metric"] == "hrv")
        self.assertEqual(hrv["date"], ds[-1])
        self.assertEqual(hrv["value"], daily[-1]["hrv"])
        self.assertIsNotNone(hrv["lo"])
        self.assertIn(hrv["pos"], (-1, 0, 1))
        self.assertFalse(any(r["metric"] == "rhr" for r in out["g_trends"]))        # nothing recorded, no row
        self.assertEqual(len(out["g_weekday"]), 7)


if __name__ == "__main__":
    unittest.main()
