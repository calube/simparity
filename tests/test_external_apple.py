import unittest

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
