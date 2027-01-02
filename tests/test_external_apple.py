import json
from pathlib import Path
import plistlib
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import collect, external_apple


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
    def test_missing_switch_after_navigation_is_incomplete_evidence(self):
        report = sample()
        container = report["testNodes"][0]
        container["result"] = "Failed"
        elapsed = container["children"][1]
        elapsed["result"] = "Failed"
        elapsed["children"] = [{"nodeType": "Failure Message", "name":
                                'ViewLifecycleUITests.swift:62: failed: caught error: "switchUnavailable"'}]
        with self.assertRaisesRegex(RuntimeError, "Non-assertion failure.*switchUnavailable"):
            external_apple.validate_xcresult(report, 65, UDID, RUNTIME, expected_architecture="x86_64")

    def test_replays_observations_and_rejects_misattributed_or_false_pass_evidence(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = []
            for index, (method, journey) in enumerate(external_apple.TESTS.items()):
                manifest.append({
                    "testIdentifier": f"ViewLifecycleUITests/{method}()",
                    "attachments": [{"deviceId": UDID, "exportedFileName": f"{index}.json",
                                     "suggestedHumanReadableName": f"ViewLifecycle_0_export.{journey}"}],
                })
            listing = root / "manifest.json"
            listing.write_text(json.dumps(manifest))
            switched = [{"switchOn": True, "branch": "on"}, {"switchOn": False, "branch": "off"}]
            timers = {"@State": [3, 8], "onAppear": [3, 7]}
            (root / "0.json").write_text(json.dumps(switched))
            (root / "1.json").write_text(json.dumps(timers))
            green = {"conditional-content": "pass", "elapsed-time": "pass"}
            external_apple.validate_attachments(root, green, UDID)
            for path, ambiguous in (
                (root / "1.json", '{"@State":[3,3],"@State":[3,8],"onAppear":[3,7]}'),
                (listing, listing.read_text().replace(
                    f'"deviceId": "{UDID}"', f'"deviceId": "other", "deviceId": "{UDID}"', 1
                )),
            ):
                with self.subTest(path=path.name):
                    original = path.read_bytes()
                    try:
                        path.write_text(ambiguous)
                        with self.assertRaisesRegex(ValueError, "Duplicate key"):
                            external_apple.validate_attachments(root, green, UDID)
                    finally:
                        path.write_bytes(original)
            (root / "0.json").write_text(json.dumps([switched[0], switched[0]]))
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                external_apple.validate_attachments(root, green, UDID)
            red = dict(green)
            red["conditional-content"] = "fail"
            external_apple.validate_attachments(root, red, UDID)
            attachment = manifest[0]["attachments"][0]
            for key, value in (("deviceId", "unrelated"), ("exportedFileName", "../0.json")):
                with self.subTest(key=key):
                    original = attachment[key]
                    attachment[key] = value
                    listing.write_text(json.dumps(manifest))
                    with self.assertRaisesRegex(RuntimeError, "identity"):
                        external_apple.validate_attachments(root, red, UDID)
                    attachment[key] = original
            manifest[0]["attachments"].append(attachment)
            listing.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(RuntimeError, "identity"):
                external_apple.validate_attachments(root, red, UDID)

    def test_collector_rejects_missing_observations_or_conflicting_xcresult(self):
        manifest = {
            "id": "ole-swiftui-view-lifecycle", "journeys": [{"id": key} for key in external_apple.TESTS.values()],
            "revision": "pinned", "os_major": 18, "project": "App.xcodeproj",
            "scheme": "App", "app": "build/App.app",
        }

        conflicting_export = False
        native_conflict = None
        test_commands = []

        def invoke(args, **kwargs):
            if args[:2] == ["xcodebuild", "-version"]:
                return SimpleNamespace(stdout="Xcode 16.4\nBuild version 16F6")
            if args[2:4] == ["list", "--json"]:
                return SimpleNamespace(stdout="{}")
            if args[2:3] == ["create"]:
                return SimpleNamespace(stdout=UDID)
            if args[2:4] == ["get", "test-results"]:
                report = json.dumps(sample())
                if conflicting_export:
                    report = report.replace('"result": "Passed"', '"result": "Failed", "result": "Passed"', 1)
                return SimpleNamespace(stdout=report)
            if args[2:4] == ["export", "attachments"]:
                destination = Path(args[args.index("--output-path") + 1])
                destination.mkdir()
                (destination / "manifest.json").write_text("[]")
            return SimpleNamespace(returncode=0)

        def log(args, path, timeout):
            if args[:2] == ["xcodebuild", "build"]:
                derived = Path(args[args.index("-derivedDataPath") + 1])
                info = derived / "Build/Products/Debug-iphonesimulator/App.app/Info.plist"
                info.parent.mkdir(parents=True)
                info.write_bytes(plistlib.dumps({"CFBundleIdentifier": external_apple.BUNDLE_ID}))
            if args[0] == "xcodebuild" and args[1] != "build":
                test_commands.append((args[1], timeout, path.name))
            if args[0] == "xcodebuild" and args[1] in ("test", "test-without-building"):
                bundle = Path(args[args.index("-resultBundlePath") + 1])
                bundle.mkdir()
                root_id = "0~viewLifecycleNative"
                (bundle / "Info.plist").write_bytes(plistlib.dumps({"rootId": {"hash": root_id}}))
                (bundle / "Data").mkdir()
                for prefix in ("data.", "refs."):
                    (bundle / "Data" / (prefix + root_id)).write_bytes(b"native")
                with closing(sqlite3.connect(bundle / "database.sqlite3")) as database:
                    database.executescript("""
                        CREATE TABLE Devices(identifier TEXT, modelName TEXT,
                                             operatingSystemVersionWithBuildNumber TEXT);
                        CREATE TABLE RunDestinations(device_fk INTEGER, architecture TEXT);
                        CREATE TABLE TestCases(identifier TEXT);
                        CREATE TABLE TestCaseRuns(testCase_fk INTEGER, result TEXT);
                    """)
                    database.execute("INSERT INTO Devices VALUES (?, ?, ?)",
                                     (UDID, "iPhone 15", "18.6 (22G86)"))
                    database.execute("INSERT INTO RunDestinations VALUES (1, 'x86_64')")
                    for index, test in enumerate(external_apple.TESTS, 1):
                        database.execute("INSERT INTO TestCases VALUES (?)",
                                         (f"ViewLifecycleUITests/{test}()",))
                        status = "Failure" if index == 1 and native_conflict == "outcome" else "Success"
                        database.execute("INSERT INTO TestCaseRuns VALUES (?, ?)", (index, status))
                    if native_conflict == "duplicate":
                        database.execute("INSERT INTO TestCaseRuns VALUES (1, 'Success')")
                    database.commit()
            return 0

        runtime = dict(RUNTIME, identifier="iOS-18-6")
        with (TemporaryDirectory() as directory,
              patch.object(external_apple.external, "verify_checkout", return_value=("source", 33)),
              patch.object(external_apple.apple, "_destination", return_value=(runtime, "model")),
              patch.object(external_apple.apple, "_invoke", side_effect=invoke),
              patch.object(external_apple, "_log", side_effect=log)):
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "Missing ViewLifecycle observations"):
                external_apple.run(manifest, root / "source", root / "missing")
            conflicting_export = True
            with self.assertRaisesRegex(ValueError, "Duplicate key"):
                external_apple.run(manifest, root / "source", root / "conflicting")
            self.assertFalse((root / "conflicting" / "result.json").exists())
            conflicting_export = False
            for native_conflict in ("outcome", "duplicate"):
                with self.subTest(native_conflict=native_conflict):
                    with (patch.object(external_apple, "validate_attachments"),
                          self.assertRaisesRegex(ValueError, "native XCResult disagrees")):
                        external_apple.run(manifest, root / "source", root / native_conflict)
                    self.assertFalse((root / native_conflict / "result.json").exists())
            native_conflict = None
            with (patch.object(external_apple, "validate_attachments"),
                  patch.object(external_apple.time, "monotonic",
                               side_effect=[100.0, 107.0, 112.0, 115.0, 116.5, 118.0, 123.0])):
                result = external_apple.run(manifest, root / "source", root / "complete")
            self.assertEqual(result, json.loads((root / "complete/result.json").read_text()))
            self.assertEqual(test_commands[-2:], [("build-for-testing", 900, "test-build.log"),
                                                  ("test-without-building", 898.5, "xcodebuild.log")])
            self.assertEqual(result["collection_seconds"], 23.0)
            self.assertEqual((result["test_host_build_seconds"], result["test_execution_seconds"]), (1.5, 1.5))
            self.assertEqual((result["build_seconds"], result["test_seconds"]), (5.0, 3.0))
            self.assertFalse(result["paired"])
            self.assertNotIn("diagnostic", result)
            with (patch.object(external_apple, "validate_attachments"),
                  patch.object(external_apple.time, "monotonic",
                               side_effect=[100.0, 107.0, 112.0, 115.0, 116.5, 118.0, 123.0])):
                diagnostic = external_apple.run(
                    manifest, root / "source", root / "diagnostic", application_relative_press=True,
                )
            self.assertEqual(diagnostic["outcome"], "diagnostic_sample")
            self.assertEqual(diagnostic["diagnostic"], "application-relative-press")
            self.assertFalse(diagnostic["paired"])
            self.assertEqual(diagnostic["journeys"], result["journeys"])
            self.assertEqual(diagnostic["test_seconds"], result["test_seconds"])
            self.assertNotEqual(diagnostic["probe_sha256"], collect.digest(external_apple.PROBE.read_bytes()))
            with (patch.object(external_apple.time, "monotonic",
                               side_effect=[100.0, 107.0, 112.0, 115.0, 1015.0]),
                  self.assertRaisesRegex(RuntimeError, "exhausted the XCTest budget")):
                external_apple.run(manifest, root / "source", root / "exhausted")
            self.assertEqual(test_commands[-1], ("build-for-testing", 900, "test-build.log"))
            self.assertFalse((root / "exhausted/result.json").exists())


    def test_conditional_probe_dispatches_one_50_millisecond_switch_touch(self):
        probe = external_apple.PROBE.read_text().split("func testElapsedTime", 1)[0]
        self.assertIn("let switchFrame = toggle.frame", probe)
        self.assertIn("appFrame.contains(switchFrame)", probe)
        self.assertIn("switchFrame.maxX - switchFrame.height * 1.25", probe)
        self.assertIn("switchFrame.contains(actuator)", probe)
        self.assertIn("toggle.coordinate(withNormalizedOffset: switchOffset).press(forDuration: 0.05)", probe)
        self.assertEqual(probe.count(".press("), 1)
        self.assertNotIn(".tap()", probe)
        self.assertEqual(probe.count("Thread.sleep(forTimeInterval: 0.5)"), 2)
        self.assertIn('XCTAssertEqual(before, ConditionalState(switchOn: true, branch: "on"))', probe)
        self.assertIn('XCTAssertEqual(after, ConditionalState(switchOn: false, branch: "off"))', probe)

    def test_application_relative_press_changes_only_the_coordinate_anchor(self):
        stock = external_apple.PROBE.read_bytes()
        with TemporaryDirectory() as scratch:
            destination = Path(scratch) / "ViewLifecycleUITests.swift"
            stock_digest = external_apple._prepare_probe(destination, application_relative_press=False)
            self.assertEqual(destination.read_bytes(), stock)
            self.assertEqual(stock_digest, collect.digest(stock))
            diagnostic_digest = external_apple._prepare_probe(destination, application_relative_press=True)
            diagnostic = destination.read_bytes()
            self.assertEqual(diagnostic_digest, collect.digest(diagnostic))
            self.assertNotEqual(diagnostic_digest, stock_digest)
            offset = (
                b"let switchOffset = CGVector(dx: (actuator.x - switchFrame.minX) / switchFrame.width,\n"
                b"                                    dy: (actuator.y - switchFrame.minY) / switchFrame.height)\n"
                b"        toggle.coordinate(withNormalizedOffset: switchOffset).press(forDuration: 0.05)"
            )
            self.assertEqual(stock.count(offset), 1)
            self.assertEqual(
                stock.replace(offset, b"app.coordinate(withNormalizedOffset: offset).press(forDuration: 0.05)"),
                diagnostic,
            )

    def test_application_relative_press_runs_as_a_separate_draft_diagnostic(self):
        workflow = (external_apple.ROOT / ".github/workflows/compatibility.yml").read_text()
        fixed, diagnostic = workflow.split("\n  view-lifecycle-switch-diagnostic:\n", 1)
        diagnostic, scored_holdouts = diagnostic.split("\n  habittracking-apple-build:\n", 1)
        for guard in ("github.event_name == 'pull_request'",
                      "github.event.pull_request.head.repo.full_name == github.repository",
                      "github.head_ref == 'codex/simparity-indiehabits-native-smoke'",
                      "github.event.pull_request.draft"):
            self.assertIn(guard, diagnostic)
        self.assertIn("needs: [collect, compare, compare-cohort2]", diagnostic)
        self.assertIn("trial: [1, 2, 3]", diagnostic)
        self.assertIn("--require-pilot-profile --application-relative-press", diagnostic)
        self.assertIn("name: view-lifecycle-switch-diagnostic-trial-${{ matrix.trial }}", diagnostic)
        self.assertNotIn("--application-relative-press", fixed)
        self.assertNotIn("view-lifecycle-switch-diagnostic", scored_holdouts)
        self.assertIn("needs: [external-view-lifecycle-apple]", scored_holdouts)

    def test_navigation_taps_the_unique_if_else_button_with_fixed_deadlines(self):
        helper = external_apple.PROBE.read_text().split("private func openIfElse()", 1)[1].split(
            "private func monitorLabels", 1
        )[0]
        self.assertIn('let entry = app.buttons.matching(identifier: "if/else")', helper)
        self.assertIn("entry.firstMatch.waitForExistence(timeout: 3), entry.count == 1", helper)
        self.assertIn("switches.firstMatch.waitForExistence(timeout: 3), switches.count == 1", helper)
        self.assertEqual(helper.count(".tap()"), 1)
        self.assertIn("appFrame.contains(rowFrame)", helper)
        self.assertIn("entry.firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()", helper)
        self.assertNotIn("app.coordinate(withNormalizedOffset:", helper)
        self.assertNotIn("entry.firstMatch.tap()", helper)

    def test_workflow_retains_reference_after_the_fixed_gates(self):
        workflow = (external_apple.ROOT / ".github/workflows/compatibility.yml").read_text()
        job = workflow.split("\n  external-view-lifecycle-apple:\n", 1)[1]
        self.assertIn("needs: [collect, compare, compare-cohort2]", job)
        self.assertIn("trial: [1, 2, 3]", job)
        self.assertIn("fail-fast: false", job)
        self.assertIn("timeout-minutes: 45", job)
        self.assertIn("DEVELOPER_DIR: /Applications/Xcode_16.4.app/Contents/Developer", job)
        self.assertIn("--require-pilot-profile", job)
        run = job.index("python3 -m simparity.external_apple")
        save = job.index("name: external-view-lifecycle-apple-trial-${{ matrix.trial }}")
        self.assertIn("if: always()", job[run:save])

    def test_maps_both_real_test_methods_to_the_manifest_ids(self):
        self.assertEqual(external_apple.validate_xcresult(sample(), 0, UDID, RUNTIME), {
            "conditional-content": "pass", "elapsed-time": "pass",
        })

    def test_ci_profile_selects_the_measured_runtime_when_a_newer_patch_is_installed(self):
        model = {"name": "iPhone 15", "identifier": "model"}
        pinned = {
            "identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-6",
            "isAvailable": True, **RUNTIME,
        }
        newer = dict(pinned, identifier="com.apple.CoreSimulator.SimRuntime.iOS-18-7",
                     version="18.7", buildversion="22H20")
        catalog = {"runtimes": [pinned, newer], "devicetypes": [model]}
        select = external_apple.apple._destination
        self.assertEqual(select(catalog, "iPhone 15", 18), (newer, "model"))
        self.assertEqual(
            select(catalog, "iPhone 15", 18, runtime_pin=("18.6", "22G86")),
            (pinned, "model"),
        )
        catalog["runtimes"] = [dict(pinned, buildversion="22G85"), newer]
        with self.assertRaisesRegex(RuntimeError, "No available simulator"):
            select(catalog, "iPhone 15", 18, runtime_pin=("18.6", "22G86"))

    def test_ci_profile_rejects_runner_drift_before_creating_a_simulator(self):
        manifest = external_apple.external.load_manifest(
            external_apple.ROOT / "experiments/external/view-lifecycle.json"
        )
        for architecture, version in (
            ("arm64", "Xcode 16.4\nBuild version 16F6"),
            ("x86_64", "Xcode 16.4\nBuild version 16F5"),
        ):
            with (self.subTest(architecture=architecture, version=version),
                  TemporaryDirectory() as directory,
                  patch.object(external_apple.platform, "machine", return_value=architecture),
                  patch.object(external_apple.external, "verify_checkout", return_value=("source", 33)),
                  patch.object(external_apple.apple, "_invoke", return_value=SimpleNamespace(stdout=version))
                  as invoke):
                root = Path(directory)
                with self.assertRaisesRegex(RuntimeError, "pilot Xcode build and architecture"):
                    external_apple.run(manifest, root / "source", root / "out", require_pilot_profile=True)
                invoke.assert_called_once_with(["xcodebuild", "-version"])

    def test_ci_profile_rejects_a_mismatched_xcresult_architecture(self):
        report = sample()
        report["devices"][0]["architecture"] = "arm64"
        with self.assertRaisesRegex(RuntimeError, "does not match the selected simulator"):
            external_apple.validate_xcresult(
                report, 0, UDID, RUNTIME, expected_architecture="x86_64"
            )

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
