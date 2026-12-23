"""Keep the cumulative overlay distinct from the SP-001 baseline."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from simparity import collect, compare, overlay
from simparity.compare import report


class DismissalBuild(unittest.TestCase):
    def test_sp001_cannot_be_scored_as_sp002(self):
        archive = collect.ROOT / "evidence/sp001-linux"
        with self.assertRaisesRegex(ValueError, "overlay"):
            report(archive, None, sp002=True)
        with self.assertRaises(ValueError):
            report(archive, None, sp001=True, sp002=True)

    def test_all_patches_and_both_recipes_bound_to_every_sample(self):
        record = overlay.identity("a" * 64, sp002=True, uikit="b" * 64)
        self.assertEqual(record["name"], "SP-001 + SP-002")
        for key in ("patch_sha256", "recipe_sha256", "dismissal_patch_sha256",
                    "dismissal_recipe_sha256", "cover_patch_sha256",
                    "uikit_patch_sha256"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, "overlay"):
                    overlay.check_record({**record, key: "0" * 64}, sp002=True)
        with self.assertRaisesRegex(ValueError, "overlay"):
            overlay.check_record(record)
        overlay.check_record(record, sp002=True)
        with self.assertRaisesRegex(ValueError, "overlay"):
            overlay.check_record({**record, "uikit_sha256": "invalid"}, sp002=True)

    def test_cover_fix_uses_accessibility_semantics_in_both_layers(self):
        swiftui = (collect.ROOT / "experiments/sp002/cover-accessibility.patch").read_text()
        self.assertEqual(swiftui.count("accessibilityElementsHidden = true"), 1)
        self.assertEqual(swiftui.count("accessibilityElementsHidden = false"), 2)
        self.assertIn("hc.onUIKitDismiss = { [weak state, weak g] in", swiftui)
        self.assertNotIn(".hidden", swiftui)
        self.assertNotIn("opacity", swiftui)
        uikit = (collect.ROOT / "experiments/sp002/uikit-accessibility.patch").read_text()
        additions = [line for line in uikit.splitlines()
                     if line.startswith("+") and not line.startswith("+++")]
        self.assertEqual(additions, ["+    if (v.accessibilityElementsHidden) return;"])
        recipe = (collect.ROOT / "experiments/sp002/build.py").read_text()
        for name in ("on-dismiss.patch", "cover-accessibility.patch",
                     "uikit-accessibility.patch"):
            self.assertEqual(recipe.count(name), 1)

    def test_wrong_manifest_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            sdk = runtime / "isim/sdk/usr/lib/swift"
            for name in (overlay.MODULE, overlay.LIBRARY):
                (sdk / name).parent.mkdir(parents=True, exist_ok=True)
                (sdk / name).write_bytes(b"synthetic")
            uikit = runtime / "isim/sdk" / overlay.UIKIT
            uikit.parent.mkdir(parents=True)
            uikit.write_bytes(b"synthetic UIKit")
            with patch.object(overlay, "MODULE_SHA", overlay.sha(sdk / overlay.MODULE)):
                collect.write(runtime / "build.json", overlay.measured(runtime, sp002=True))
                (sdk / overlay.LIBRARY).write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "overlay changed"):
                    overlay.verify(runtime, sp002=True)
                (sdk / overlay.LIBRARY).write_bytes(b"synthetic")
                collect.write(runtime / "build.json", overlay.measured(runtime, sp002=True))
                uikit.write_bytes(b"changed UIKit")
                with self.assertRaisesRegex(ValueError, "overlay changed"):
                    overlay.verify(runtime, sp002=True)

    def test_sheet_control_requires_the_final_assertion_every_time(self):
        method = "testSheetDismissal"
        baseline = {"observations": {"linux": {"presentation.dismissal": ["fail"] * 3}}}
        with patch.object(compare, "CASES", {"presentation.dismissal": method}), \
                patch.object(compare, "parse_results") as parse:
            parse.return_value = ({}, {method: ["XCTAssertFalse failed"]})
            compare.validate_dismissal(baseline, Path("baseline"))
            self.assertEqual(parse.call_count, 6)
            for bad in (["XCTAssertTrue failed - sheet.callback"],
                        ["XCTAssertFalse failed", "XCTAssertTrue failed"], []):
                with self.subTest(messages=bad):
                    parse.return_value = ({}, {method: bad})
                    with self.assertRaisesRegex(ValueError, "Stale presentation"):
                        compare.validate_dismissal(baseline, Path("baseline"))
            baseline["observations"]["linux"]["presentation.dismissal"] = ["pass"] * 3
            with self.assertRaisesRegex(ValueError, "baseline changed"):
                compare.validate_dismissal(baseline, Path("baseline"))

    def test_expanded_control_requires_both_known_presentation_failures(self):
        cases = {
            "presentation.dismissal": "testSheetDismissal",
            "presentation.coverReturn": "testCoverReturn",
            "state.explicitIdentity": "testExplicitIdentity",
        }
        observations = {
            "presentation.dismissal": ["fail"] * 3,
            "presentation.coverReturn": ["fail"] * 3,
            "state.explicitIdentity": ["pass"] * 3,
        }
        failures = {
            "testSheetDismissal": ["XCTAssertFalse failed"],
            "testCoverReturn": ["XCTAssertFalse failed"],
        }
        with patch.object(compare, "CASES", cases), patch.object(compare, "parse_results") as parse:
            parse.return_value = ({}, failures)
            compare.validate_dismissal({"observations": {"linux": observations}}, Path("baseline"))
            self.assertEqual(parse.call_count, 12)
            parse.return_value = ({}, {**failures, "testCoverReturn": []})
            with self.assertRaisesRegex(ValueError, "presentation.coverReturn"):
                compare.validate_dismissal(
                    {"observations": {"linux": observations}}, Path("baseline"))
            observations["presentation.coverReturn"] = ["pass"] * 3
            with self.assertRaisesRegex(ValueError, "baseline changed"):
                compare.validate_dismissal(
                    {"observations": {"linux": observations}}, Path("baseline"))

    def test_v1_baseline_has_no_presentation_probe_to_validate(self):
        cases = {"state.reinsert": "testConditionalStateResets"}
        baseline = {"observations": {"linux": {"state.reinsert": ["pass"] * 3}}}
        with patch.object(compare, "CASES", cases), patch.object(compare, "parse_results") as parse:
            compare.validate_dismissal(baseline, Path("baseline"))
            parse.assert_not_called()

    def test_no_same_binary_or_cross_trial_reuse(self):
        def arm(library):
            return {"versions": {"linux": {"overlay": {"library_sha256": library}, "device": "iPhone 15"}}}

        a, b = arm("a" * 64), arm("b" * 64)
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp) / "left", Path(tmp) / "right"
            for p, identity in ((left, "a"), (right, "b")):
                p.mkdir()
                row = {"id": identity * 32, "files": {"isim.log": identity, "linux.json": identity}}
                collect.write(p / "run.json", {"samples": {"1-original": row}})
            compare.validate_builds(a, b, left, right)
            with self.assertRaisesRegex(ValueError, "reused"):
                compare.validate_builds(a, b, left, left)
            with self.assertRaisesRegex(ValueError, "same library"):
                compare.validate_builds(a, a, left, right)
            row["files"]["isim.log"] = "a"
            collect.write(right / "run.json", {"samples": {"1-original": row}})
            with self.assertRaisesRegex(ValueError, "evidence reused"):
                compare.validate_builds(a, b, left, right)
            b["versions"]["linux"]["device"] = "different"
            with self.assertRaisesRegex(ValueError, "environment"):
                compare.validate_builds(a, b, left, right)

    def test_cli_never_allows_implicit_baseline_or_stock_substitution(self):
        with tempfile.TemporaryDirectory() as tmp:
            for i, (flags, expected) in enumerate([
                (["--sp002", "--apple", "missing"], "requires --baseline"),
                (["--sp001", "--baseline", "missing"], "requires --sp002"),
                (["--sp002", "--sp001"], "not allowed"),
            ]):
                with self.subTest(flags=flags):
                    out = Path(tmp) / str(i)
                    proc = subprocess.run(
                        [sys.executable, "-m", "simparity", "compare", *flags, "--linux",
                         collect.ROOT / "evidence/sp001-linux", "--out", out],
                        cwd=collect.ROOT, capture_output=True, text=True, timeout=15)
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn(expected, proc.stderr)
                    self.assertFalse((out / "report.json").exists())
