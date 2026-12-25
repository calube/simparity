from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import habittracking_observations as evidence
from simparity import habittracking_journeys_linux as linux


def detail(name, count, *, hidden=False):
    visibility = " hidden" if hidden else ""
    return (
        f"UIWindow (0 0; 393 x 852){visibility}\n"
        f"  UILabel (0 0; 120 x 21) text={name}\n"
        "  UILabel (0 0; 120 x 21) text=HABIT COMPLETION COUNT\n"
        "  _TtC7SwiftUI14_SUIStepper (0 0; 200 x 21)\n"
        f"    UILabel (0 0; 20 x 21) text={count}\n"
    )

def habit_list(name=None):
    return ("UIWindow (0 0; 393 x 852)\n"
            "  _TtC7SwiftUI14_SUIListScroll (0 103; 393 x 656)\n"
            "    UILabel (0 0; 100 x 52) text=Habit Tracker\n"
            + (f"    UILabel (0 0; 120 x 21) text={name}\n" if name else ""))


class HabitTrackingObservationsTests(unittest.TestCase):
    def test_save_requires_one_visible_title_after_both_launches(self):
        empty, saved = habit_list(), habit_list(evidence.TARGET)
        self.assertTrue(evidence.save_matches(empty, saved, saved))
        self.assertFalse(evidence.save_matches("", saved, saved))
        self.assertFalse(evidence.save_matches(saved, saved, saved))
        self.assertFalse(evidence.save_matches(empty, saved, saved + saved))
        self.assertFalse(evidence.save_matches(empty, saved, detail(evidence.TARGET, 0)))
        outside_list = empty + f"  UILabel (0 0; 120 x 21) text={evidence.TARGET}\n"
        self.assertFalse(evidence.save_matches(empty, saved, outside_list))
        hidden = detail(evidence.TARGET, 0, hidden=True)
        self.assertFalse(evidence.save_matches(empty, saved, hidden))

    def test_completion_requires_identity_value_and_untouched_neighbor(self):
        before = detail(evidence.TARGET, 0)
        after = detail(evidence.TARGET, 2)
        control = detail(evidence.CONTROL, 0)
        self.assertTrue(evidence.completion_matches(before, after, after, control, control))
        self.assertFalse(evidence.completion_matches(before, after, before, control, control))
        self.assertFalse(evidence.completion_matches(before, after, after, control,
                                                    detail(evidence.CONTROL, 1)))
        self.assertFalse(evidence.completion_matches(before, detail(evidence.CONTROL, 2),
                                                    after, control, control))
        self.assertFalse(evidence.completion_matches(before, after,
                                                    detail(evidence.TARGET, 2, hidden=True),
                                                    control, control))
        self.assertFalse(evidence.completion_matches(before, after, after + after, control, control))

    def test_missing_window_invalidates_the_collection(self):
        with TemporaryDirectory() as directory:
            snapshot = Path(directory) / "empty.txt"
            snapshot.write_text("")
            with self.assertRaisesRegex(RuntimeError, "Missing HabitTracking window"):
                linux._snapshots(snapshot.parent, ("empty",))
            snapshot.write_text("UIWindow (0 0; 393 x 852) hidden\n")
            self.assertEqual(linux._snapshots(snapshot.parent, ("empty",)), [snapshot.read_text()])

    def test_cli_distinguishes_valid_red_from_incomplete_evidence(self):
        args = ["habittracking", "--checkout", "source", "--runtime", "runtime", "--out", "out"]
        with patch("sys.argv", args), patch.object(linux, "run") as run, patch("sys.stderr"):
            run.return_value = {"outcome": "unverified_candidate"}
            self.assertEqual(linux.main(), 0)
            run.return_value = {"outcome": "linux_red"}
            self.assertEqual(linux.main(), 1)
            run.side_effect = RuntimeError("Missing HabitTracking window evidence")
            self.assertEqual(linux.main(), 2)
