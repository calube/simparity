from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import habittracking_compare as pairing, overlay


class HabitTrackingComparisonTests(unittest.TestCase):
    def test_workflow_downloads_each_journey_into_its_replay_directory(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/compatibility.yml").read_text()
        comparison = workflow.split("\n  compare-habittracking:\n", 1)[1]
        artifacts = ("habittracking-linux-journeys", *(
            f"habittracking-apple-journeys-{trial}" for trial in pairing.TRIALS))
        for name in artifacts:
            with self.subTest(artifact=name):
                self.assertIn(f"          name: {name}\n"
                              f"          path: runs/external/{name}\n", comparison)

    def test_complete_red_keeps_two_pairs_and_reports_false_passes(self):
        green = {"save": "pass", "completion": "pass"}
        red = {"save": "pass", "completion": "fail"}
        with (patch.object(pairing, "_linux", return_value=([green] * 3, [44.0] * 3)),
              patch.object(pairing, "_apple", return_value=([red] * 3, [800.0] * 3))):
            result = pairing.report(Path("linux"), Path("sp002"), [])
        self.assertEqual(result["rows"]["completion"]["result"], "false_pass")
        self.assertEqual(result["planned"], 2)
        self.assertEqual(result["stable_pairs"], 2)
        self.assertEqual(result["false_pass_rate"], 0.5)
        self.assertFalse(result["all_confirmed"])

    def test_one_flaky_trial_does_not_reduce_the_denominator(self):
        green = {"save": "pass", "completion": "pass"}
        red = {"save": "fail", "completion": "pass"}
        with (patch.object(pairing, "_linux", return_value=([green] * 3, [44.0] * 3)),
              patch.object(pairing, "_apple", return_value=([green, red, green], [800.0] * 3))):
            result = pairing.report(Path("linux"), Path("sp002"), [])
        self.assertEqual(result["rows"]["save"]["result"], "flaky")
        self.assertEqual(result["stable_pairs"], 1)
        self.assertEqual(result["planned"], 2)
        self.assertEqual(result["confirmed_fraction"], 0.5)

    def test_missing_or_changed_raw_bytes_invalidate_replay(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            capture = folder / "saved.txt"
            capture.write_text("actual")
            hashes = {capture.name: overlay.sha(capture)}
            pairing._verify_files(folder, hashes)
            capture.write_text("forged")
            with self.assertRaises(ValueError):
                pairing._verify_files(folder, hashes)
            capture.unlink()
            with self.assertRaises(ValueError):
                pairing._verify_files(folder, hashes)

    def test_apple_replay_rejects_an_incomplete_inventory(self):
        with self.assertRaisesRegex(ValueError, "Incomplete HabitTracking Apple trials"):
            pairing._apple([Path("trial-1"), Path("trial-3")])

    def test_rehashed_launch_keeps_its_process_identity(self):
        started = ("2026-12-24 23:56:36.438 HabitTracking[148:68b400] isim: "
                   "launching HabitTracking (com.bozdemir.HabitTracking) on iPhone 15\n")
        stopped = ("2026-12-24 23:56:42.384 HabitTracking[148:68b400] isim: "
                   "application terminated\n")
        with TemporaryDirectory() as directory:
            original = Path(directory) / "save.log"
            replacement = Path(directory) / "relaunch.log"
            original.write_text(started + stopped)
            replacement.write_text(started + stopped + "unrelated diagnostic\n")
            self.assertNotEqual(overlay.sha(original), overlay.sha(replacement))
            self.assertEqual(pairing._launch_identity(original), pairing._launch_identity(replacement))
            for malformed in (started, stopped + started, started + stopped.replace("[148:", "[306:")):
                with self.subTest(log=malformed):
                    replacement.write_text(malformed)
                    with self.assertRaisesRegex(ValueError, "launch and termination"):
                        pairing._launch_identity(replacement)
