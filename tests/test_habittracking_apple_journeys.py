import json
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import collect, habittracking_journeys_apple as reference


UDID = "E4CA5350-4867-4820-801F-8CC5A0721CE7"
RUNTIME = {"buildversion": "22G86", "version": "18.6"}
OTHER = "EF96622A-4E6F-4C59-9F8A-8BF664DD580E"


def sample(journey, *, failure=None):
    method = reference.METHODS[journey]
    test = {"nodeType": "Test Case", "nodeIdentifier": f"HabitTrackingUITests/{method}()",
            "result": "Failed" if failure else "Passed"}
    if failure:
        test["children"] = [{"nodeType": "Failure Message", "name": failure}]
    return {
        "devices": [{"platform": "iOS Simulator", "deviceId": UDID, "modelName": "iPhone 15",
                     "osBuildNumber": "22G86", "osVersion": "18.6", "architecture": "x86_64"}],
        "testNodes": [test],
    }


class HabitTrackingAppleJourneysTests(unittest.TestCase):
    def test_collector_installs_a_clean_app_on_a_different_device_for_each_journey(self):
        devices = iter((UDID, OTHER))
        installs = []
        deletes = []
        setup = []
        build_timeouts = []
        derived_dirs = []
        installed_apps = []
        test_builds = []
        test_runs = []
        selectors = []

        def invoke(args, **unused):
            if args[:2] == ["xcodebuild", "-version"]:
                return SimpleNamespace(stdout="Xcode 16.4\nBuild version 16F6\n")
            if args[:3] == ["xcrun", "simctl", "list"]:
                return SimpleNamespace(stdout="{}")
            if args[:3] == ["xcrun", "simctl", "create"]:
                setup.append("create")
                return SimpleNamespace(stdout=next(devices))
            if args[:3] == ["xcrun", "simctl", "delete"]:
                deletes.append(args[3])
            if args[:4] == ["xcrun", "xcresulttool", "get", "test-results"]:
                journey = args[args.index("--path") + 1].parent.name
                report = sample(journey)
                report["devices"][0]["deviceId"] = installs[-1]
                return SimpleNamespace(stdout=json.dumps(report))
            if args[:4] == ["xcrun", "xcresulttool", "export", "attachments"]:
                folder = args[args.index("--output-path") + 1]
                folder.mkdir()
                journey = folder.parent.name
                observed = {"listEntries": [0, 1, 1]} if journey == "save" else {
                    "target": [{"title": reference.probe.TARGET, "count": n} for n in (0, 2, 2)],
                    "control": [{"title": reference.probe.CONTROL, "count": 0}] * 2,
                }
                collect.write(folder / "manifest.json", [{
                    "testIdentifier": f"HabitTrackingUITests/{reference.METHODS[journey]}()",
                    "attachments": [{"deviceId": installs[-1], "exportedFileName": "obs.json",
                                     "suggestedHumanReadableName": f"HabitTracking_0_export.{journey}"}],
                }])
                collect.write(folder / "obs.json", observed)

        def log(args, file, timeout):
            file.touch()
            if args[:3] == ["xcrun", "simctl", "bootstatus"]:
                setup.append("boot")
            if args[:3] == ["xcrun", "simctl", "install"]:
                setup.append("install")
                installs.append(args[3])
                installed_apps.append(args[4])
                self.assertEqual(timeout, 120)
            if args[:2] == ["xcodebuild", "build"]:
                setup.append("build")
                build_timeouts.append(timeout)
                derived = args[args.index("-derivedDataPath") + 1]
                derived_dirs.append(derived)
                self.assertIn(f"MODULE_CACHE_DIR={derived.parent / 'ModuleCache.noindex'}", args)
                app = derived / "Build/Products/Debug-iphonesimulator/HabitTracking.app"
                app.mkdir(parents=True)
                (app / "HabitTracking").touch()
                (app / "Info.plist").write_bytes(plistlib.dumps({
                    "CFBundleIdentifier": reference.BUNDLE_ID, "CFBundleExecutable": "HabitTracking",
                }))
            if args[:2] == ["xcodebuild", "build-for-testing"]:
                self.assertEqual(timeout, 900)
                self.assertIn(f"MODULE_CACHE_DIR={derived_dirs[-1].parent / 'ModuleCache.noindex'}", args)
                test_builds.append(args[args.index("-derivedDataPath") + 1])
            if args[:2] in (["xcodebuild", "test"], ["xcodebuild", "test-without-building"]):
                self.assertEqual(args[1], "test-without-building")
                test_runs.append(timeout)
                selectors.append(args[args.index("-resultBundlePath") + 1].parent.name)
                self.assertEqual(args[args.index("-derivedDataPath") + 1], test_builds[0])
                self.assertIn(f"MODULE_CACHE_DIR={derived_dirs[-1].parent / 'ModuleCache.noindex'}", args)
                self.assertNotIn(args[args.index("-derivedDataPath") + 1], derived_dirs)
                bundle = args[args.index("-resultBundlePath") + 1]
                bundle.mkdir()
                (bundle / "Info.plist").touch()
                self.assertIn("-destination", args)
                self.assertIn(f"platform=iOS Simulator,id={installs[-1]}", args)
                self.assertIn(f"-only-testing:CountertopUITests/HabitTrackingUITests/"
                              f"{reference.METHODS[bundle.parent.name]}", args)
            return 0

        runtime = dict(RUNTIME, identifier="iOS-18-6")
        with (TemporaryDirectory() as tmp,
              patch.object(reference.time, "monotonic", side_effect=(0, 1, 101, 102, 103, 104, 105, 106)),
              patch.object(reference.platform, "machine", return_value="x86_64"),
              patch.object(reference.apple, "_destination", return_value=(runtime, "model")),
              patch.object(reference.apple, "_invoke", side_effect=invoke),
              patch.object(reference.external_apple, "_log", side_effect=log),
              patch.object(reference.external, "verify_checkout", return_value=("digest", 21))):
            folder = Path(tmp) / "out"
            result = reference.run(Path(tmp) / "source", folder, 2)
            self.assertEqual(result, collect.read(folder / "result.json"))
            self.assertEqual(result["trial"], 2)
            self.assertFalse(result["paired"])
            self.assertEqual(set(result["journeys"]), {"save", "completion"})
            self.assertEqual(selectors, ["completion", "save"])
            self.assertEqual(collect.read(folder / "journey-order.json"), selectors)
            for arm in result["journeys"].values():
                self.assertEqual(arm["result"], "pass")
        self.assertEqual(installs, [UDID, OTHER])
        self.assertEqual(deletes, installs)
        self.assertEqual(setup, ["create", "boot", "build", "install", "create", "boot", "install"])
        self.assertEqual(build_timeouts, [600])
        self.assertEqual(installed_apps, [derived_dirs[0] / "Build/Products/Debug-iphonesimulator/HabitTracking.app"] * 2)
        self.assertEqual(len(test_builds), 1)
        self.assertEqual(test_runs, [800, 800])

    def test_terminal_migration_failure_stops_before_install(self):
        commands = []

        def invoke(args, **kwargs):
            commands.append(args)
            if args[:3] == ["xcrun", "simctl", "create"]:
                return SimpleNamespace(stdout=UDID)

        def log(args, path, timeout):
            commands.append(args)
            self.assertEqual(args[:3], ["xcrun", "simctl", "bootstatus"])
            self.assertEqual(timeout, 420)
            path.write_text("Status=3, isTerminal=YES, Elapsed=05:55.\n\tData Migration Failed\n")
            return 0

        with (TemporaryDirectory() as tmp,
              patch.object(reference.apple, "_invoke", side_effect=invoke),
              patch.object(reference.external_apple, "_log", side_effect=log)):
            folder = Path(tmp) / "completion"
            with self.assertRaisesRegex(RuntimeError, "HabitTracking simulator data migration failed"):
                reference._journey(lambda _: Path("HabitTracking.app"), lambda *_: self.fail("unexpected XCTest"), folder, "completion",
                                   dict(RUNTIME, identifier="iOS-18-6"), "model")
            self.assertIn("Data Migration Failed", (folder / "boot.log").read_text())
            self.assertFalse((folder / "install.log").exists())
        self.assertEqual([call[2] for call in commands], ["create", "bootstatus", "shutdown", "delete"])

    def test_install_timeout_records_registration_before_cleanup_without_scoring(self):
        commands = []

        def invoke(args, **kwargs):
            commands.append(args)
            if args[:3] == ["xcrun", "simctl", "create"]:
                return SimpleNamespace(stdout=UDID)
            if args[:3] == ["xcrun", "simctl", "get_app_container"]:
                self.assertEqual(args[3:], [UDID, reference.BUNDLE_ID, "app"])
                self.assertEqual(kwargs["timeout"], 20)
                return SimpleNamespace(returncode=0, stdout="/private/synthetic/HabitTracking.app")

        def log(args, path, timeout):
            commands.append(args)
            path.write_text("diagnostic output\n")
            if args[:3] == ["xcrun", "simctl", "install"]:
                self.assertEqual(timeout, 120)
                raise RuntimeError("simctl install timed out")
            self.assertEqual(args[:3], ["xcrun", "simctl", "bootstatus"])
            return 0

        with (TemporaryDirectory() as tmp,
              patch.object(reference.apple, "_invoke", side_effect=invoke),
              patch.object(reference.external_apple, "_log", side_effect=log)):
            folder = Path(tmp) / "save"
            with self.assertRaisesRegex(RuntimeError, "simctl install timed out"):
                reference._journey(lambda _: Path("HabitTracking.app"), lambda *_: self.fail("unexpected XCTest"), folder, "save",
                                   dict(RUNTIME, identifier="iOS-18-6"), "model")
            self.assertTrue((folder / "install.log").is_file())
            self.assertEqual(collect.read(folder / "install-registration.json"), {"lookup_exit": 0})
            self.assertFalse((folder / "tests.json").exists())
        self.assertEqual([call[2] for call in commands],
                         ["create", "bootstatus", "install", "get_app_container", "shutdown", "delete"])

    def test_only_declared_assertion_counts_as_a_red(self):
        method = reference._result
        self.assertEqual(method(sample("save"), "save", UDID, RUNTIME, 0), "pass")
        red = sample("save", failure="XCTAssertEqual failed - habittracking.save")
        self.assertEqual(method(red, "save", UDID, RUNTIME, 65), "fail")
        for wrong in ("XCTAssertTrue failed - selector unavailable", "Failed to start test runner"):
            with self.assertRaises(RuntimeError):
                method(sample("save", failure=wrong), "save", UDID, RUNTIME, 65)
        with self.assertRaises(RuntimeError):
            method(red, "save", UDID, RUNTIME, 0)
        with self.assertRaises(RuntimeError):
            method(sample("completion"), "save", UDID, RUNTIME, 0)
        with self.assertRaises(RuntimeError):
            method(sample("save"), "save", OTHER, RUNTIME, 0)

    def test_caught_observation_error_is_not_a_failed_product_assertion(self):
        for error in ("ambiguous", 'incompleteInput(expected: "SimParity Habit", entered: Optional("SimPari"))'):
            with self.subTest(error=error), self.assertRaisesRegex(RuntimeError, "Non-assertion failure in XCResult"):
                report = sample("completion", failure=f'HabitTrackingUITests.swift:111: failed: caught error: "{error}"')
                reference._result(report, "completion", UDID, RUNTIME, 65)

    def test_attachment_rejects_an_unanchored_or_conflicting_green(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            listing, evidence = root / "manifest.json", root / "obs.json"
            attachment = {
                "deviceId": UDID, "exportedFileName": evidence.name,
                "suggestedHumanReadableName": "HabitTracking_0_export.save",
            }
            row = {"testIdentifier": "HabitTrackingUITests/testSaveThenRelaunch()",
                   "attachments": [attachment]}
            collect.write(listing, [row])
            collect.write(evidence, {"listEntries": [0, 1, 1]})
            reference._replay(root, "save", "pass", UDID)
            for malformed in ({"listEntries": [False, 1, 1]}, {"listEntries": [0, 1]}):
                collect.write(evidence, malformed)
                with self.assertRaises(RuntimeError):
                    reference._replay(root, "save", "pass", UDID)
            collect.write(evidence, {"listEntries": [0, 1, 0]})
            with self.assertRaises(RuntimeError):
                reference._replay(root, "save", "pass", UDID)
            reference._replay(root, "save", "fail", UDID)
            for key, bad in (("deviceId", OTHER), ("exportedFileName", "../obs.json"),
                             ("suggestedHumanReadableName", "HabitTracking_0_export.completion")):
                with self.subTest(key=key):
                    previous = attachment[key]
                    attachment[key] = bad
                    collect.write(listing, [row])
                    with self.assertRaises(RuntimeError):
                        reference._replay(root, "save", "fail", UDID)
                    attachment[key] = previous
            row["attachments"].append(attachment)
            collect.write(listing, [row])
            with self.assertRaises(RuntimeError):
                reference._replay(root, "save", "fail", UDID)

    def test_completion_replays_target_persistence_and_control(self):
        target = reference.probe.TARGET
        control = reference.probe.CONTROL
        result = {"target": [{"title": target, "count": n} for n in (0, 2, 2)],
                  "control": [{"title": control, "count": 0}] * 2}
        self.assertTrue(reference._matches("completion", result))
        result["target"][2] = {"title": control, "count": 2}
        self.assertFalse(reference._matches("completion", result))
        result["target"][2] = {"title": target, "count": 0}
        self.assertFalse(reference._matches("completion", result))
        result["target"][2] = {"title": target, "count": 2}
        result["control"][1] = {"title": control, "count": 1}
        self.assertFalse(reference._matches("completion", result))
