"""The lock on the coach notes: whatever the model writes, finished entries and a readable file survive.

  python3 -I test_coach_notes.py
"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from datetime import timedelta

spec = importlib.util.spec_from_file_location("coach_notes", os.path.join(os.path.dirname(os.path.abspath(__file__)), "coach_notes.py"))
coach_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coach_notes)

MONDAY = coach_notes.MONDAY
LAST_WEEK = {"kind": "week", "start": (MONDAY - timedelta(days=7)).isoformat(), "title": "Steady week", "text": "Three easy sessions.", "next": ""}
THIS_WEEK = {"kind": "week", "start": MONDAY.isoformat(), "title": "This week", "text": "One ride so far.", "next": "Sleep early."}


class CheckTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        coach_notes.NOTES = os.path.join(folder.name, "coach_notes.json")
        coach_notes.SNAP = os.path.join(folder.name, "coach_notes.before.json")
        self.before = [LAST_WEEK, THIS_WEEK]
        for path in (coach_notes.NOTES, coach_notes.SNAP):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(self.before, handle)

    def run_check(self, after):
        with open(coach_notes.NOTES, "w", encoding="utf-8") as handle:
            handle.write(after if isinstance(after, str) else json.dumps(after))
        with contextlib.redirect_stdout(io.StringIO()):
            code = coach_notes.check()
        with open(coach_notes.NOTES, encoding="utf-8") as handle:
            return code, handle.read()

    def assert_restored(self, after):
        code, text = self.run_check(after)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(text), self.before)

    def test_keeps_an_edit_to_the_current_week(self):
        after = [LAST_WEEK, dict(THIS_WEEK, text="Two rides so far.")]
        code, text = self.run_check(after)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text), after)

    def test_restores_when_a_finished_week_is_rewritten(self):
        self.assert_restored([dict(LAST_WEEK, text="A different story."), THIS_WEEK])

    def test_restores_when_a_finished_week_is_removed(self):
        self.assert_restored([THIS_WEEK])

    def test_restores_when_the_file_is_not_json(self):
        self.assert_restored("[{ this is not json")

    def test_restores_when_an_entry_has_no_start(self):
        self.assert_restored([LAST_WEEK, {"kind": "week", "title": "No date", "text": "Something."}])

    def test_restores_when_a_start_is_not_a_date(self):
        self.assert_restored([LAST_WEEK, dict(THIS_WEEK, start="this Monday")])

    def test_restores_when_a_new_block_has_no_end(self):
        self.assert_restored([LAST_WEEK, THIS_WEEK, {"kind": "block", "start": MONDAY.isoformat(), "title": "Block", "text": "Open ended."}])


class SnapshotTest(unittest.TestCase):
    def test_a_first_run_gets_an_empty_list_to_edit(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        coach_notes.NOTES = os.path.join(folder.name, "training_data", "coach_notes.json")
        coach_notes.SNAP = os.path.join(folder.name, "training_data", "coach_notes.before.json")
        coach_notes.snapshot()
        for path in (coach_notes.NOTES, coach_notes.SNAP):
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), [])


class DigestTest(unittest.TestCase):
    def test_takes_the_goal_time_from_the_targets(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        coach_notes.DATA = folder.name
        coach_notes.NOTES = os.path.join(folder.name, "coach_notes.json")
        with open(os.path.join(folder.name, "targets.json"), "w", encoding="utf-8") as handle:
            json.dump([{"leg": "Swim", "time": "38:00"}, {"leg": "Total", "time": "5:10:00"}], handle)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            coach_notes.digest()
        self.assertEqual(json.loads(out.getvalue())["goal_time"], "5:10:00")


if __name__ == "__main__":
    unittest.main()
