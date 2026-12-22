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
            self.assertTrue(manifest["complete"])
            self.assertEqual(manifest["contract"], self.reference["contract"])
            for probe, observations in self.reference["observations"][backend].items():
                for i, original in enumerate(observations, start=1):
                    samples = manifest["samples"]
                    self.assertEqual(samples[f"{i}-original"]["results"][probe], original)
                    expected = "fail" if probe in collect.MUTATION["must_fail"] else original
                    self.assertEqual(samples[f"{i}-duplicate"]["results"][probe], expected)

    def test_rejects_changed_fixture_and_false_pass(self):
        with self.assertRaisesRegex(ValueError, "contract"):
            validate_stock({**self.reference, "contract": {}}, self.stock)
        self.reference["observations"]["apple"]["order.retry"] = ["fail"] * 3
        with self.assertRaisesRegex(ValueError, "observations"):
            validate_stock(self.reference, self.stock)
