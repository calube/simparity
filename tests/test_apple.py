"""Synthetic Xcode commands and a sanitized real XCResult parser fixture."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from simparity import apple, collect

UDID = "9115DB69-71DF-47F2-A65E-F5B16EDCDC48"
MODEL = "com.apple.CoreSimulator.SimDeviceType.iPhone-15"
MESSAGE = 'Checkout.swift:8: XCTAssertEqual failed: ("2") is not equal to ("1") - retry.orderCount'


def runtime(version="18.5", available=True, name="iPhone 15"):
    return {
        "identifier": "com.apple.CoreSimulator.SimRuntime.iOS-" + version.replace(".", "-"),
        "version": version, "isAvailable": available, "buildversion": "22F76",
        "supportedDeviceTypes": [{"name": name, "identifier": MODEL}],
    }


def case(method="testRetry", status="Passed", messages=()):
    return {
        "nodeType": "Test Case", "name": method + "()",
        "nodeIdentifier": "CheckoutTests/" + method + "()", "result": status,
        "children": [{"nodeType": "Failure Message", "name": m} for m in messages],
    }


def report(*cases):
    return {
        "devices": [{"deviceId": UDID, "platform": "iOS Simulator", "modelName": "iPhone 15",
                     "osBuildNumber": "22F76", "osVersion": "18.5", "architecture": "arm64"}],
        "testNodes": [{"nodeType": "Test Plan", "children": [
            {"nodeType": "Unit test bundle", "children": [
                {"nodeType": "Test Suite", "children": list(cases)}
            ]}
        ]}],
    }


class ResultParsing(unittest.TestCase):
    def test_real_xcode16_duplicate_keeps_both_assertion_markers(self):
        # Run 51111302026, sample 1-duplicate. Only the test tree is retained.
        path = Path(__file__).parent / "fixtures/xcode16-duplicate.json"
        results, failures = apple.parse_results(json.loads(path.read_text()))
        self.assertEqual(results, {
            "testDifferentOrdersAreNotCollapsed": "pass",
            "testLostResponseAndRetry": "fail",
            "testConditionalStateResets": "pass",
            "testDirectTimerInStack": "pass",
            "testRetryKeepsOneOrder": "fail",
            "testTimerAdvances": "pass",
            "testTimerInStack": "pass",
        })
        for name in ("testLostResponseAndRetry", "testRetryKeepsOneOrder"):
            self.assertEqual(len(failures[name]), 2)
            self.assertEqual(sum(m.endswith(" - retry.orderCount") for m in failures[name]), 1)

        for probe in collect.MUTATION["must_fail"]:
            self.assertTrue(collect.retry_control("apple", probe, failures[collect.CASES[probe]]))

    def test_preserves_negative_control_and_skips(self):
        tree = report(case(), case("testBug", "Failed", [MESSAGE]), case("testPending", "Skipped"))
        outcomes, failures = apple.parse_results(tree)
        self.assertEqual(outcomes, {"testRetry": "pass", "testBug": "fail", "testPending": "skip"})
        self.assertEqual(failures, {"testBug": [MESSAGE]})

    def test_xcresult_runner_initialization_error_is_rejected_as_infrastructure(self):
        data = {"testNodes": [{"nodeType": "UI test bundle", "result": "Failed", "children": [{
            "nodeType": "Test Case", "result": "Failed",
            "nodeIdentifier": "CountertopUITests-Runner (1) encountered an error",
            "children": [{"name": "The test runner failed to initialize for UI testing. "
                          "(Underlying Error: Timed out waiting for AX loaded notification)",
                          "nodeType": "Failure Message", "result": "Failed"}],
        }]}]}
        with self.assertRaisesRegex(RuntimeError, "XCTest runner error: .*AX loaded notification"):
            apple.parse_results(data)

    def test_real_xcode16_failed_app_termination_is_incomplete(self):
        # Run 51773786925, attempt 1, diagnostic 1-original. PIDs are redacted.
        path = Path(__file__).parent / "fixtures/xcode16-terminate.json"
        with self.assertRaisesRegex(RuntimeError, "Non-assertion failure in XCResult: .*Failed to terminate"):
            apple.parse_results(json.loads(path.read_text()))

    def test_failure_must_agree_with_its_enclosing_xcode_groups(self):
        for group in ("Test Plan", "Unit test bundle", "UI test bundle", "Test Suite"):
            for status, child in (
                ("Failed", case()), ("Skipped", case()), ("Unknown", case()),
                ("Passed", case(status="Failed", messages=[MESSAGE])),
            ):
                with self.subTest(group=group, status=status):
                    node = {"nodeType": group, "result": status, "children": [child]}
                    # A different failure elsewhere in the plan cannot explain this group.
                    sibling = case("testOther", "Failed", [MESSAGE])
                    with self.assertRaisesRegex(RuntimeError, "XCResult group"):
                        apple.parse_results({"testNodes": [sibling, node]})

    def test_skipped_group_and_mixed_plan_keep_skipped_cases(self):
        skipped = {"nodeType": "Test Suite", "result": "Skipped",
                   "children": [case("testSkipped", "Skipped")]}
        data = report(case(), skipped)
        data["testNodes"][0]["result"] = "Passed"
        results, _ = apple.parse_results(data)
        self.assertEqual(results, {"testRetry": "pass", "testSkipped": "skip"})

    def test_malformed_or_ambiguous_runs_cannot_count_as_assertions(self):
        for data in [
            {}, report(), report(case(), case()), report(case(status="unknown")),
            report(case(status="Expected Failure")), report(case(status="Failed")),
            report(case(status="Failed", messages=["App crashed"])),
            report(case(status="Failed", messages=[MESSAGE, "Simulator unavailable"])),
            report(case(messages=[MESSAGE])), report({"nodeType": "Repetition", "children": [case()]}),
            report({"nodeType": "Test Case", "result": "Passed"}),
        ]:
            with self.subTest(data=data), self.assertRaises(RuntimeError):
                apple.parse_results(data)


class SimulatorRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.output = self.project / "out"
        self.data = report(case())
        self.code = 0
        self.device_id = UDID
        self.calls = []
        self.test_timeout = 900
        self.timeout = False
        self.catalog = {"runtimes": [runtime("18.2"), runtime("26.0"), runtime("18.6", False),
                                     runtime("18.7", name="iPhone 16"), runtime()]}
        mock = patch.object(subprocess, "run", side_effect=self.command)
        mock.start()
        self.addCleanup(mock.stop)

    def command(self, args, **kwargs):
        self.calls.append(args)
        status, text = 0, ""
        if args == ["xcodebuild", "-version"]:
            text = "Xcode 16.4\nBuild version 16F6\n"
        elif args[:2] == ["xcrun", "simctl"]:
            if args[2] == "list":
                text = json.dumps(self.catalog)
            elif args[2] == "create":
                self.assertEqual(args[-2:], [MODEL, runtime()["identifier"]])
                text = self.device_id
            elif args[2] == "bootstatus":
                self.assertEqual(args[3:], [UDID, "-b"])
            elif args[2] == "spawn":
                self.assertEqual(args[3:], [
                    UDID, "log", "show", "--style", "compact", "--predicate",
                    'subsystem == "org.simparity.tap-diagnostic"',
                ])
                kwargs["stdout"].write("simparity.counter.appear count=0\n")
            else:
                self.assertIn(args[2], ["shutdown", "delete"])
                self.assertEqual(args[3:], [UDID])
        elif args[:2] == ["xcodebuild", "test"]:
            self.assertEqual(kwargs["timeout"], self.test_timeout)
            if self.timeout:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            self.assertIn("platform=iOS Simulator,id=" + UDID, args)
            self.assertIn("-derivedDataPath", args)
            bundle = Path(args[args.index("-resultBundlePath") + 1])
            bundle.mkdir()
            (bundle / "Info.plist").touch()
            status = self.code
        elif args[:5] == ["xcrun", "xcresulttool", "get", "test-results", "tests"]:
            text = json.dumps(self.data)
        else:
            self.fail(f"Unexpected command {args}")
        return subprocess.CompletedProcess(args, status, text, "")

    def execute(self):
        return apple.run(self.project, self.output, "iPhone 15", 18)

    def test_diagnostic_selectors_preserve_the_watchdog_and_destination(self):
        selector = "CountertopUITests/CountertopUITests/testSheetDismissal"
        self.test_timeout = 1200
        result = apple.run(self.project, self.output, "iPhone 15", 18,
                           test_timeout=1200, only_testing=(selector,))
        command = next(args for args in self.calls if args[:2] == ["xcodebuild", "test"])
        self.assertIn("-only-testing:" + selector, command)
        self.assertIn(f"platform=iOS Simulator,id={UDID}", command)
        self.assertEqual(result, {"testRetry": "pass"})

    def test_rejects_conflicting_xcresult_os_version_even_if_build_matches(self):
        self.data["devices"][0]["osVersion"] = "26.0"
        with self.assertRaisesRegex(RuntimeError, "XCResult device"):
            self.execute()
        self.assertEqual(self.calls[-1], ["xcrun", "simctl", "delete", UDID])

    def test_success_records_runtime_and_deletes_only_the_new_simulator(self):
        self.assertEqual(self.execute(), {"testRetry": "pass"})
        command = next(args for args in self.calls if args[:2] == ["xcodebuild", "test"])
        self.assertFalse(any(arg.startswith("-only-testing:") for arg in command))
        self.assertEqual(self.calls[-1], ["xcrun", "simctl", "delete", UDID])
        meta = json.loads((self.output / "apple.json").read_text())
        self.assertEqual(meta["xcode_build"], "16F6")
        self.assertEqual(meta["runtime_version"], "18.5")
        self.assertEqual(meta["test_timeout_seconds"], 900)
        self.assertEqual(json.loads((self.output / "tests.json").read_text()), self.data)
        with self.assertRaisesRegex(RuntimeError, "fresh"):
            self.execute()

    def test_exit_65_with_real_assertion(self):
        self.code = 65
        self.data = report(case(status="Failed", messages=[MESSAGE]))
        self.assertEqual(self.execute(), {"testRetry": "fail"})
        self.assertFalse((self.output / "counter-trace.log").exists())

    def test_counter_trace_is_retained_before_deleting_a_red_simulator(self):
        self.code = 65
        self.data = report(case(status="Failed", messages=[MESSAGE]))
        results = apple.run(self.project, self.output, "iPhone 15", 18, capture_counter_trace=True)
        self.assertEqual(results, {"testRetry": "fail"})
        self.assertEqual((self.output / "counter-trace.log").read_text(),
                         "simparity.counter.appear count=0\n")
        self.assertEqual([cmd[2] for cmd in self.calls[-3:]], ["spawn", "shutdown", "delete"])

    def test_rejected_diagnostic_keeps_trace_without_masking_the_error(self):
        self.code = 65
        self.data = report(case(status="Failed", messages=['failed: caught error: "fieldUnavailable"']))

        def failed_trace(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "spawn"]:
                self.calls.append(args)
                raise subprocess.TimeoutExpired(args, kwargs["timeout"])
            return self.command(args, **kwargs)

        for exporter, expected in ((self.command, "simparity.counter.appear count=0\n"), (failed_trace, "")):
            with self.subTest(exporter=exporter.__name__), patch.object(subprocess, "run", side_effect=exporter):
                out = self.project / exporter.__name__
                with self.assertRaisesRegex(RuntimeError, "Non-assertion failure in XCResult: .*fieldUnavailable"):
                    apple.run(self.project, out, "iPhone 15", 18, capture_counter_trace=True)
                self.assertEqual((out / "counter-trace.log").read_text(), expected)
                self.assertNotIn("failure_messages", collect.read(out / "apple.json"))
                self.assertEqual([cmd[2] for cmd in self.calls[-3:]], ["spawn", "shutdown", "delete"])

    def test_exit_65_without_assertion_invalid(self):
        self.code = 65
        with self.assertRaisesRegex(RuntimeError, "disagree"):
            self.execute()
        self.assertEqual(self.calls[-1], ["xcrun", "simctl", "delete", UDID])

    def test_wrong_destination_is_rejected(self):
        self.data["devices"][0]["modelName"] = "iPhone 16"
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            self.execute()

    def test_boot_failure_keeps_diagnostics_and_never_starts_tests(self):
        def failed_boot(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "bootstatus"]:
                self.assertGreater(kwargs["timeout"], 180)
                kwargs["stdout"].write("Waiting on system services")
                if timed_out:
                    raise subprocess.TimeoutExpired(args, kwargs["timeout"])
                return subprocess.CompletedProcess(args, 1)
            return self.command(args, **kwargs)

        for timed_out in (False, True):
            with self.subTest(timed_out=timed_out):
                self.output = self.project / f"boot-{timed_out}"
                self.calls.clear()
                with patch.object(subprocess, "run", side_effect=failed_boot):
                    with self.assertRaisesRegex(RuntimeError, "timed out" if timed_out else "bootstatus"):
                        self.execute()
                self.assertEqual((self.output / "bootstatus.log").read_text(), "Waiting on system services")
                self.assertFalse(any(args[:2] == ["xcodebuild", "test"] for args in self.calls))
                self.assertEqual(self.calls[-1], ["xcrun", "simctl", "delete", UDID])

    def test_timeout_still_deletes_simulator(self):
        self.timeout = True
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            self.execute()
        self.assertEqual(self.calls[-1], ["xcrun", "simctl", "delete", UDID])

    def test_explicit_command_watchdog_does_not_change_test_arguments(self):
        self.test_timeout = 1200
        self.assertEqual(apple.run(self.project, self.output, "iPhone 15", 18,
                                   test_timeout=1200), {"testRetry": "pass"})
        with self.assertRaisesRegex(RuntimeError, "between 900 and 1800"):
            apple.run(self.project, self.project / "short", "iPhone 15", 18,
                      test_timeout=899)

    def test_cold_discovery_timeout_records_diagnostics_before_device_creation(self):
        def cold_start(args, **kwargs):
            if args[:3] == ["xcrun", "simctl", "list"]:
                self.assertEqual(kwargs["timeout"], 240)
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], stderr=b"service busy")
            return self.command(args, **kwargs)

        with patch.object(subprocess, "run", side_effect=cold_start):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                self.execute()
        diagnosis = json.loads((self.output / "discovery.json").read_text())
        self.assertGreaterEqual(diagnosis["seconds"], 0)
        self.assertEqual(diagnosis["stderr_bytes"], 12)
        self.assertFalse(any("create" in args for args in self.calls))
        self.assertFalse((self.output / "tests.json").exists())

    def test_missing_runtime_has_no_fallback_to_another_major(self):
        self.catalog = {"runtimes": [runtime("26.0")]}
        with self.assertRaisesRegex(RuntimeError, "No available"):
            self.execute()
        self.assertEqual(self.calls[-1][2], "list")

    def test_invalid_create_output_is_never_forwarded_to_delete(self):
        self.device_id = "all"
        with self.assertRaises(RuntimeError):
            self.execute()
        self.assertEqual(self.calls[-1][2], "create")
