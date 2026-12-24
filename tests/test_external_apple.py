import unittest
from unittest.mock import patch

from simparity import external_apple


UDID = "E4CA5350-4867-4820-801F-8CC5A0721CE7"
RUNTIME = {"buildversion": "22G86", "version": "18.6"}


def sample():
    return {
        "devices": [{
            "platform": "iOS Simulator", "deviceId": UDID, "modelName": "iPhone 15",
            "osBuildNumber": "22G86", "osVersion": "18.6", "architecture": "x86_64",
        }],
        "testNodes": [{
            "nodeType": "UI test bundle", "result": "Passed",
            "children": [
                {"nodeType": "Test Case", "nodeIdentifier": f"ViewLifecycleUITests/{test}()",
                 "result": "Passed"}
                for test in external_apple.TESTS
            ],
        }],
    }


class ViewLifecycleReferenceTests(unittest.TestCase):
    def test_conditional_probe_taps_the_trailing_switch_control(self):
        probe = external_apple.PROBE.read_text().split("func testElapsedTime", 1)[0]
        self.assertRegex(
            probe, r"toggle\.coordinate\(withNormalizedOffset: CGVector\(dx: 0\.9, dy: 0\.5\)\)\.tap\(\)"
        )
        self.assertNotIn("toggle.tap()", probe)

    def test_workflow_retains_reference_after_the_fixed_gates(self):
        workflow = (external_apple.ROOT / ".github/workflows/compatibility.yml").read_text()
        job = workflow.split("\n  external-view-lifecycle-apple:\n", 1)[1]
        self.assertIn("needs: [collect, compare, compare-cohort2]", job)
        run = job.index("python3 -m simparity.external_apple")
        save = job.index("name: external-view-lifecycle-apple")
        self.assertIn("if: always()", job[run:save])

    def test_maps_both_real_test_methods_to_the_manifest_ids(self):
        self.assertEqual(external_apple.validate_xcresult(sample(), 0, UDID, RUNTIME), {
            "conditional-content": "pass", "elapsed-time": "pass",
        })

    def test_unmatched_os_device_or_incomplete_inventory_cannot_pass(self):
        for variant in ("os", "device", "missing", "skip", "exit"):
            with self.subTest(variant=variant), self.assertRaises(RuntimeError):
                report = sample()
                bundle = report["testNodes"][0]
                if variant == "os":
                    report["devices"][0]["osVersion"] = "26.0"
                elif variant == "device":
                    report["devices"][0]["deviceId"] = "another device"
                elif variant == "missing":
                    bundle["children"].pop()
                elif variant == "skip":
                    bundle["children"][0]["result"] = "Skipped"
                external_apple.validate_xcresult(report, 65 if variant == "exit" else 0, UDID, RUNTIME)

    def test_preserves_a_timer_assertion_failure(self):
        report = sample()
        bundle = report["testNodes"][0]
        bundle["result"] = "Failed"
        bundle["children"][1].update(result="Failed", children=[{
            "nodeType": "Failure Message",
            "name": "XCTAssertGreaterThan failed: viewLifecycle.appearanceTimer",
        }])
        self.assertEqual(external_apple.validate_xcresult(report, 65, UDID, RUNTIME), {
            "conditional-content": "pass", "elapsed-time": "fail",
        })

    def test_same_method_name_in_a_different_xctest_class_is_rejected(self):
        report = sample()
        test = report["testNodes"][0]["children"][0]
        test["nodeIdentifier"] = test["nodeIdentifier"].replace("ViewLifecycleUITests", "OtherUITests")
        with self.assertRaisesRegex(RuntimeError, "Unexpected external XCTest identifier"):
            external_apple.validate_xcresult(report, 0, UDID, RUNTIME)

    def test_cli_distinguishes_a_valid_red_reference_from_incomplete_evidence(self):
        args = ["external_apple", "--manifest", "manifest", "--checkout", "checkout", "--out", "out"]
        with patch("sys.argv", args), patch.object(external_apple.external, "load_manifest"), \
                patch.object(external_apple, "run") as collect, patch("builtins.print"):
            collect.return_value = {"journeys": {"conditional-content": "pass", "elapsed-time": "fail"}}
            self.assertEqual(external_apple.main(), 1)
            collect.side_effect = RuntimeError("build failed")
            self.assertEqual(external_apple.main(), 2)
