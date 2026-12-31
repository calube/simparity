import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from simparity import collect, diagnose_taps


class RemountTapDiagnosticTests(unittest.TestCase):
    def test_instrumentation_keeps_existing_remount_actions(self):
        more_views = collect.ROOT / "experiments/cohort2/MoreViews.swift"
        imports = b"import Foundation\nimport OSLog\n"
        original = imports + more_views.read_bytes()
        source = diagnose_taps.instrument_remount(original)
        self.assertEqual(source.count(b"mounted.toggle()"), 1)
        self.assertEqual(source.count(b"appearances += 1"), 1)
        self.assertLess(source.index(b"mounted.toggle()"), source.index(b"simparity.remount.toggle"))
        self.assertLess(source.index(b"appearances += 1"), source.index(b"simparity.remount.appear"))
        self.assertEqual(more_views.read_bytes(), original.removeprefix(imports))
        with self.assertRaisesRegex(ValueError, "Remount instrumentation site changed"):
            diagnose_taps.instrument_remount(original.replace(b"mounted.toggle()", b"mounted = true"))

    def test_remount_uses_the_full_tap_inventory_and_retry_controls(self):
        results, messages = observations("duplicate")
        results["testAppearanceOnRemount"] = "fail"
        validated = diagnose_taps.validate(results, messages, "duplicate", trace_remount=True)
        self.assertEqual(validated["lifecycle.appearanceOnRemount"], "fail")
        with self.assertRaisesRegex(ValueError, "Negative control missed"):
            diagnose_taps.validate(results, {}, "duplicate", trace_remount=True)
        results.pop("testAppearanceOnRemount")
        with self.assertRaisesRegex(ValueError, "Incomplete tap diagnostic"):
            diagnose_taps.validate(results, messages, "duplicate", trace_remount=True)


def observations(variant):
    results = {test.rsplit("/", 1)[-1]: "pass" for test in diagnose_taps.SELECTORS.values()}
    messages = {}
    if variant == "duplicate":
        for key, assertion in (
            ("order.retry", 'XCTAssertEqual failed: ("2") is not equal to ("1")'),
            ("ui.retry", "XCTAssertTrue failed"),
        ):
            name = diagnose_taps.SELECTORS[key].rsplit("/", 1)[-1]
            results[name] = "fail"
            messages[name] = [f"Checkout.swift:8: {assertion} - {collect.MUTATION['message']}"]
    return results, messages


class TapDiagnostic(unittest.TestCase):
    def test_workflow_gates_full_collection_without_scoring_diagnostic_output(self):
        workflow = (collect.ROOT / ".github/workflows/compatibility.yml").read_text()
        diagnostic, remainder = workflow.split("\n  apple-tap-diagnostic:\n", 1)[1].split(
            "\n  cohort2-apple:\n", 1)
        scored, comparison = remainder.split("\n  compare-cohort2:\n", 1)
        self.assertIn("runs-on: macos-15\n", diagnostic)
        self.assertIn("DEVELOPER_DIR: /Applications/Xcode_16.4.app/Contents/Developer", diagnostic)
        self.assertIn("python3 -m simparity.diagnose_taps --require-arm64 --out runs/apple-tap-diagnostic --trace-remount",
                      diagnostic)
        self.assertIn("if: always()", diagnostic)
        self.assertIn("name: apple-tap-diagnostic", diagnostic)
        self.assertIn("needs: [harness, apple-tap-diagnostic]", scored)
        self.assertIn("runs-on: macos-15\n", scored)
        self.assertIn("DEVELOPER_DIR: /Applications/Xcode_16.4.app/Contents/Developer", scored)
        self.assertIn("timeout-minutes: 135\n", scored)
        self.assertIn("python3 -m simparity run apple --require-arm64-reference --out runs/cohort2-apple", scored)
        self.assertNotIn("apple-tap-diagnostic", comparison)

    def test_arm64_reference_requires_the_same_xcode_and_ios_build(self):
        profile = {"architecture": "arm64", "runtime_version": "18.6",
                   "runtime_build": "22G86", "xcode_build": "16F6"}
        collect.validate_arm64_reference(profile)
        for key, different in (("architecture", "x86_64"), ("runtime_build", "22G90"),
                               ("runtime_version", "18.5"), ("xcode_build", "16E140")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "ARM64 reference"):
                collect.validate_arm64_reference(dict(profile, **{key: different}))

    def test_tap_failures_remain_visible_in_the_duplicate(self):
        results, messages = observations("duplicate")
        for probe in ("state.reinsert", "presentation.dismissal"):
            test = diagnose_taps.SELECTORS[probe].rsplit("/", 1)[-1]
            results[test] = "fail"
            self.assertEqual(diagnose_taps.validate(results, messages, "duplicate")[probe], "fail")

    def test_incomplete_and_wrong_control_are_rejected(self):
        results, messages = observations("duplicate")
        with self.assertRaisesRegex(ValueError, "Negative control missed"):
            diagnose_taps.validate(results, {}, "duplicate")
        del results["testSheetDismissal"]
        with self.assertRaisesRegex(ValueError, "Incomplete tap diagnostic"):
            diagnose_taps.validate(results, messages, "duplicate")

    def test_original_failure_cannot_substitute_for_the_mutation(self):
        results, messages = observations("duplicate")
        with self.assertRaisesRegex(ValueError, "Original order assertion failed"):
            diagnose_taps.validate(results, messages, "original")

    def test_diagnostic_refuses_the_scored_v1_fixture(self):
        with self.assertRaisesRegex(ValueError, "Materialize the expanded cohort"):
            diagnose_taps.run(collect.ROOT / "test-unused-diagnostic")

    def test_full_diagnostic_keeps_six_samples_outside_the_scored_loader(self):
        suite = dict(collect.SUITE, version="2-exploratory")
        cases = {key: value.rsplit("/", 1)[-1] for key, value in diagnose_taps.SELECTORS.items()}

        def record(project, dest, model, os_major, *, test_timeout, only_testing, capture_counter_trace):
            variant = dest.name.split("-", 1)[1]
            self.assertEqual((model, os_major, test_timeout), ("iPhone 15", 18, 1200))
            self.assertEqual(only_testing, tuple(diagnose_taps.SELECTORS.values()))
            self.assertTrue(capture_counter_trace)
            measured = collect.fixture(variant == "duplicate")
            self.assertEqual((project / "CountertopUITests/CountertopUITests.swift").read_bytes(),
                             measured["CountertopUITests/CountertopUITests.swift"])
            self.assertIn(b"simparity.counter.increment",
                          (project / "Countertop/SwiftUIProbes.swift").read_bytes())
            self.assertEqual((project / collect.MUTATION["file"]).read_bytes(),
                             collect.fixture(variant == "duplicate")[collect.MUTATION["file"]])
            results, messages = observations(variant)
            dest.mkdir()
            collect.write(dest / "apple.json", {"udid": str(uuid4()), "failure_messages": messages})
            collect.write(dest / "tests.json", {})
            (dest / "xcodebuild.log").write_text("simulated\n")
            (dest / "counter-trace.log").write_text("simparity.counter.appear count=0\n")
            return results

        with TemporaryDirectory() as temp, patch.object(collect, "SUITE", suite), \
                patch.object(collect, "CASES", cases), patch.object(diagnose_taps.platform, "system", return_value="Darwin"), \
                patch.object(diagnose_taps.apple, "run", side_effect=record):
            out = Path(temp) / "diagnostic"
            result = diagnose_taps.run(out)
            self.assertEqual(len(result["samples"]), 6)
            self.assertTrue(result["complete"])
            self.assertFalse(result["paired"])
            self.assertIn("counter-trace.log", result["samples"]["1-original"]["files"])
            self.assertNotEqual(result["samples"]["1-original"]["instrumented_fixture"],
                                result["contract"]["fixtures"]["original"])
            self.assertEqual(collect.read(out / "diagnostic.json"), result)
            with self.assertRaises(FileNotFoundError):
                collect.load(out, "apple")

    def test_cli_never_returns_green_for_failed_tap_assertion_or_incomplete_run(self):
        samples = {"1-original": {"results": {"state.reinsert": "fail", "presentation.dismissal": "pass", "text.unicodeLabel": "pass"}}}
        with patch("sys.argv", ["diagnose_taps", "--out", "unused"]), \
                patch.object(diagnose_taps, "run", return_value={"samples": samples}) as run, \
                patch("builtins.print"):
            self.assertEqual(diagnose_taps.main(), 1)
            run.side_effect = RuntimeError("Xcode timed out")
            self.assertEqual(diagnose_taps.main(), 2)
