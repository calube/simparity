"""The published stock scorecard stays separate from the live candidate."""
import unittest

from simparity import collect
from simparity.compare import compare, validate_stock


class Reference(unittest.TestCase):
    def setUp(self):
        self.reference = collect.read(collect.ROOT / "evidence/paired-v1/report.json")
        self.stock = collect.ROOT / "evidence/linux-v1"

    def test_archived_reference_reproduces_score(self):
        validate_stock(self.reference, self.stock)
        data = compare(**self.reference["observations"])
        self.assertEqual(data["rows"], self.reference["rows"])
        self.assertEqual(data["counts"], {"both_pass": 6, "linux_gap": 1})
        self.assertEqual(data["stable_pairs"], 7)
        self.assertFalse(data["all_confirmed"])
        for backend in ("apple", "linux"):
            manifest = collect.read(collect.ROOT / f"evidence/paired-v1/{backend}-run.json")
            self.assert_manifest(manifest, backend, self.reference)

    def test_paired_patch_changes_only_the_stacked_timer(self):
        archive = collect.ROOT / "evidence/sp001-paired-v1"
        patched = collect.read(archive / "report.json")
        self.assertEqual(patched["contract"], self.reference["contract"])
        self.assertEqual(patched["versions"]["apple"], self.reference["versions"]["apple"])
        self.assertEqual(patched["versions"]["linux"]["overlay"]["name"], "SP-001")
        expected = self.reference["observations"]["linux"].copy()
        expected["timer.stack"] = ["pass"] * self.reference["contract"]["trials"]
        self.assertEqual(patched["observations"]["linux"], expected)
        self.assertEqual(patched["observations"]["apple"], self.reference["observations"]["apple"])
        score = compare(**patched["observations"])
        self.assertEqual(score["counts"], {"both_pass": 7})
        for key, value in score.items():
            self.assertEqual(patched[key], value)

        for name in ("apple", "linux", "sp001"):
            manifest = collect.read(archive / f"{name}-run.json")
            backend = "linux" if name == "sp001" else name
            report = self.reference if name == "linux" else patched
            self.assert_manifest(manifest, backend, report)

    def assert_manifest(self, manifest, backend, report):
        self.assertEqual(manifest["backend"], backend)
        self.assertTrue(manifest["complete"])
        self.assertEqual(manifest["contract"], report["contract"])
        samples = manifest["samples"]
        self.assertEqual(len(samples), 6)
        for probe, observations in report["observations"][backend].items():
            for i, original in enumerate(observations, start=1):
                self.assertEqual(samples[f"{i}-original"]["results"][probe], original)
                mutated = "fail" if probe in collect.MUTATION["must_fail"] else original
                self.assertEqual(samples[f"{i}-duplicate"]["results"][probe], mutated)

    def test_rejects_changed_fixture_and_false_pass(self):
        with self.assertRaisesRegex(ValueError, "contract"):
            validate_stock({**self.reference, "contract": {}}, self.stock)
        self.reference["observations"]["apple"]["order.retry"] = ["fail"] * 3
        with self.assertRaisesRegex(ValueError, "observations"):
            validate_stock(self.reference, self.stock)
