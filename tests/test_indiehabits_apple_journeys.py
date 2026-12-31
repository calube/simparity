from contextlib import closing
import json
from pathlib import Path
import plistlib
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import collect, indiehabits_journeys_apple as reference, overlay


DEVICE = "00112233-4455-6677-8899-AABBCCDDEEFF"
OTHER = "11223344-5566-7788-99AA-BBCCDDEEFF00"
RUNTIME = {"version": "18.6", "buildversion": "22G86"}


def trial(archive, journey, counts, *, failure=None, device=DEVICE, attachment_device=DEVICE,
          root="0~IndieHabitsTestRoot"):
    method = reference.METHODS[journey]
    identifier = f"IndieHabitsUITests/{method}()"
    case = {"nodeType": "Test Case", "name": f"{method}()", "nodeIdentifier": identifier,
            "result": "Failed" if failure else "Passed"}
    if failure:
        case["children"] = [{"nodeType": "Failure Message", "name": failure}]
    collect.write(archive / "tests.json", {
        "devices": [{"deviceId": device, "platform": "iOS Simulator", "modelName": "iPhone 15",
                     "architecture": "x86_64", "osVersion": "18.6", "osBuildNumber": "22G86"}],
        "testNodes": [case],
    })
    bundle = archive / reference.BUNDLE
    data = bundle / "Data"
    data.mkdir(parents=True, exist_ok=True)
    (bundle / "Info.plist").write_bytes(plistlib.dumps({"rootId": {"hash": root}}))
    for prefix in ("data", "refs"):
        (data / f"{prefix}.{root}").write_bytes(b"test fixture")
    database = bundle / "database.sqlite3"
    database.unlink(missing_ok=True)
    bundle_id = reference.BUNDLE_ID
    events = [f"Open {bundle_id}", f"    Launch {bundle_id}"]
    for pid in range(1 if journey == "save" else 2):
        events += [f"Terminate {bundle_id}:{12345 + pid}", f"Open {bundle_id}", f"    Launch {bundle_id}"]
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE Devices (identifier TEXT, modelName TEXT,
                                  operatingSystemVersionWithBuildNumber TEXT);
            CREATE TABLE RunDestinations (device_fk INTEGER, architecture TEXT);
            CREATE TABLE TestCases (identifier TEXT);
            CREATE TABLE TestCaseRuns (testCase_fk INTEGER, result TEXT);
            CREATE TABLE Activities (title TEXT, startTime REAL, parent_fk INTEGER, testCaseRun_fk INTEGER);
            INSERT INTO RunDestinations VALUES (1, 'x86_64');
        """)
        db.execute("INSERT INTO Devices VALUES (?, 'iPhone 15', '18.6 (22G86)')", (device,))
        db.execute("INSERT INTO TestCases VALUES (?)", (identifier,))
        db.execute("INSERT INTO TestCaseRuns VALUES (1, ?)", ("Failure" if failure else "Success",))
        for index, event in enumerate(events):
            child = event.startswith(" ")
            db.execute("INSERT INTO Activities VALUES (?, ?, ?, ?)",
                       (event.strip(), index, index if child else None, None if child else 1))
    attachments = archive / "attachments"
    attachments.mkdir(exist_ok=True)
    collect.write(attachments / "manifest.json", [{"testIdentifier": identifier, "attachments": [{
        "deviceId": attachment_device, "suggestedHumanReadableName": f"IndieHabits_0_export.{journey}",
        "exportedFileName": "observation.json",
    }]}])
    collect.write(attachments / "observation.json", counts)
    (archive / "xcodebuild.log").write_text(
        "".join(f"    t =    {index}.00s {event}\n" for index, event in enumerate(events))
    )


class IndieHabitsNativeReplayTests(unittest.TestCase):
    def test_saved_title_diagnostic_distinguishes_zero_titles_from_unavailable_preferences(self):
        with TemporaryDirectory() as temporary:
            home = Path(temporary)
            container = (home / "Library/Developer/CoreSimulator/Devices" / DEVICE
                         / "data/Containers/Data/Application" / OTHER)
            preference = container / "Library/Preferences" / f"{reference.BUNDLE_ID}.plist"
            preference.parent.mkdir(parents=True)
            simctl = ["xcrun", "simctl"]
            with (patch.object(reference.Path, "home", return_value=home),
                  patch.object(reference.apple, "_invoke",
                               return_value=SimpleNamespace(stdout=str(container))) as invoke):
                self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParitySave"),
                                 {"status": "missing_preferences"})
                for titles, expected in ((["Other"], 0), (["SimParitySave", "Other", "SimParitySave"], 2)):
                    data = json.dumps([{"title": title} for title in titles]).encode()
                    preference.write_bytes(plistlib.dumps({"habits": data}))
                    self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParitySave"),
                                     {"status": "observed", "saved_title_count": expected})
                self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParityComplete"),
                                 {"status": "observed", "saved_title_count": 0})
                preference.write_bytes(plistlib.dumps({"habits": b'[{"title":"SimParityComplete"}]'}))
                self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParityComplete"),
                                 {"status": "observed", "saved_title_count": 1})
                preference.write_bytes(plistlib.dumps({"habits": b'[{"other":"SimParitySave"}]'}))
                self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParitySave"),
                                 {"status": "unreadable_preferences"})
                invoke.return_value.stdout = str(home / "outside")
                self.assertEqual(reference._saved_title_diagnostic(simctl, DEVICE, "SimParitySave"),
                                 {"status": "unexpected_container"})
                invoke.assert_called_with([*simctl, "get_app_container", DEVICE, reference.BUNDLE_ID, "data"],
                                          timeout=20)

    def test_green_requires_the_same_verdict_in_the_native_bundle(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trial(folder, "save", [0, 1, 1])
            self.assertEqual(reference.replay(folder, "save", DEVICE, RUNTIME, 0), "pass")
            database = folder / reference.BUNDLE / "database.sqlite3"
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("UPDATE TestCaseRuns SET result = 'Failure'")
            with self.assertRaisesRegex(ValueError, "IndieHabits native XCResult disagrees"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 0)
            database.unlink()
            with self.assertRaisesRegex(ValueError, "Incomplete IndieHabits XCResult"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 0)

    def test_green_without_terminating_before_the_next_launch_is_incomplete(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trial(folder, "save", [0, 1, 1])
            path = folder / "xcodebuild.log"
            events = path.read_text().splitlines(keepends=True)
            path.write_text("".join(event for event in events if "Terminate" not in event))
            with self.assertRaisesRegex(RuntimeError, "Incomplete IndieHabits launch and relaunch"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 0)

    def test_green_console_cannot_substitute_for_native_relaunch(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trial(folder, "save", [0, 1, 1])
            self.assertEqual(reference.replay(folder, "save", DEVICE, RUNTIME, 0), "pass")
            with closing(sqlite3.connect(folder / reference.BUNDLE / "database.sqlite3")) as db, db:
                db.execute("DELETE FROM Activities WHERE title LIKE 'Terminate %'")
            with self.assertRaisesRegex(RuntimeError, "IndieHabits native launch"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 0)

    def test_accepts_a_pass_and_a_measured_missing_persistence_failure(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for journey, expected in reference.COUNTS.items():
                trial(folder, journey, expected)
                self.assertEqual(reference.replay(folder, journey, DEVICE, RUNTIME, 0), "pass")
                counts = [*expected[:-1], 0]
                message = f'XCTAssertEqual failed: ("{counts}") is not equal to ("{expected}") - indiehabits.{journey}'
                trial(folder, journey, counts, failure=f"IndieHabitsUITests.swift:25: {message}")
                self.assertEqual(reference.replay(folder, journey, DEVICE, RUNTIME, 65), "fail")

    def test_rejects_assertion_values_from_a_different_observation(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trial(
                folder, "save", [0, 1, 0],
                failure='IndieHabitsUITests.swift:25: XCTAssertEqual failed: '
                        '("[0, 0, 0]") is not equal to ("[0, 1, 1]") - indiehabits.save',
            )
            with self.assertRaisesRegex(RuntimeError, "assertion disagrees with the captured persistence counts"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 65)

    def test_refuses_invalid_green_or_wrong_device(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for counts, device in (([0, 1, 0], DEVICE), ([False, 1, 1], DEVICE), ([0, 1, 1], OTHER)):
                with self.subTest(counts=counts, device=device):
                    trial(folder, "save", counts, attachment_device=device)
                    with self.assertRaises(RuntimeError):
                        reference.replay(folder, "save", DEVICE, RUNTIME, 0)

    def test_run_installs_the_same_unmodified_product_in_two_fresh_devices(self):
        self._assert_two_device_run()

    def test_incomplete_save_replay_preserves_completion_evidence_without_a_receipt(self):
        self._assert_two_device_run(RuntimeError("test stopped before the Save assertion"))

    def test_opt_in_trace_survives_an_incomplete_journey_and_trace_timeout(self):
        self._assert_two_device_run(RuntimeError("test stopped before the Save assertion"), trace_create=True)

    def test_a_missing_trace_baseline_keeps_the_diagnostic_incomplete(self):
        self._assert_two_device_run(trace_create=True)

    def _assert_two_device_run(self, save_error=None, *, trace_create=False):
        devices = iter((DEVICE, OTHER))
        installed, deleted, invocations, startup, test_lifecycle = [], [], [], [], []

        def invoke(args, **kwargs):
            command = args[2:3]
            if command == ["list"]:
                return SimpleNamespace(stdout="{}")
            if command == ["create"]:
                return SimpleNamespace(stdout=next(devices))
            if command == ["listapps"]:
                startup.append(("registry", args[3]))
                self.assertTrue(0 < kwargs["timeout"] <= 420)
                return SimpleNamespace(returncode=0)
            if command == ["delete"]:
                deleted.append(args[3])
                test_lifecycle.append(("delete", args[3]))
                return None
            if args[1] == "xcresulttool":
                if command == ["get"]:
                    return SimpleNamespace(stdout="{}")
                Path(args[-1]).mkdir()
            return None

        def record(args, path, timeout):
            path.write_text("diagnostic output")
            if args[2:3] == ["bootstatus"]:
                startup.append(("boot", args[3]))
            if args[2:3] == ["install"]:
                startup.append(("install", args[3]))
                installed.append((args[3], args[4]))
            if args[1] == "build-for-testing":
                invocations.append((args[1], timeout))
            if args[1] == "test-without-building":
                test_lifecycle.append(("test", args[args.index("-destination") + 1].rsplit("=", 1)[-1]))
                invocations.append((args[1], next(arg for arg in args if str(arg).startswith("-only-testing:"))))
                bundle = Path(args[-1])
                bundle.mkdir()
                (bundle / "Info.plist").touch()
            if args[2:3] == ["spawn"]:
                self.assertEqual(timeout, 30)
                self.assertEqual(args[4:], ["log", "show", "--style", "compact", "--predicate",
                                           'subsystem == "org.simparity.indiehabits-create"'])
                test_lifecycle.append(("trace", args[3]))
                if args[3] == OTHER:
                    if save_error:
                        raise RuntimeError("trace retrieval timed out")
                else:
                    path.write_text("create.preferences-load\n")
            return 0

        with TemporaryDirectory() as temporary:
            scratch = Path(temporary)
            app = scratch / "HabitTracker.app"
            diagnostic = {"status": "observed", "saved_title_count": 0}
            with (patch.object(reference.apple, "_invoke", side_effect=invoke),
                  patch.object(reference.apple, "_destination", return_value=(dict(RUNTIME, identifier="18.6"), "iPhone15")),
                  patch.object(reference.reference, "_log", side_effect=record),
                  patch.object(reference, "_saved_title_diagnostic", return_value=diagnostic) as observe,
                  patch.object(reference, "replay", side_effect=[save_error or "pass", "pass"]) as replay):
                if not trace_create and save_error is None:
                    receipt = reference.run(app, scratch / "proof", scratch, 2)
                else:
                    with self.assertRaises(RuntimeError) as raised:
                        reference.run(app, scratch / "proof", scratch, 2, **(
                            {"trace_create": True} if trace_create else {}
                        ))
                    if save_error is not None:
                        self.assertIs(raised.exception, save_error)
                    else:
                        self.assertIn("missing a simulator launch baseline", str(raised.exception))
                    self.assertFalse((scratch / "proof/result.json").exists())
                    receipt = None
            if receipt is not None:
                self.assertEqual(receipt["trial"], 2)
                self.assertEqual(receipt["journeys"]["save"]["device"], DEVICE)
                self.assertEqual(receipt["journeys"]["completion"]["device"], OTHER)
                self.assertEqual(receipt["journeys"]["save"]["result"], "pass")
            self.assertEqual([call.args for call in observe.call_args_list], [
                (["xcrun", "simctl"], DEVICE, "SimParitySave"),
                (["xcrun", "simctl"], OTHER, "SimParityComplete"),
            ])
            for journey in ("save", "completion"):
                relative = f"{journey}/saved-title-diagnostic.json"
                path = scratch / "proof" / relative
                self.assertEqual(collect.read(path), diagnostic)
                if receipt is not None:
                    self.assertEqual(receipt["sha256"][relative], overlay.sha(path))
            if trace_create:
                for journey, device in (("save", DEVICE), ("completion", OTHER)):
                    folder = scratch / "proof" / journey
                    baseline = journey == "save"
                    exit_code = None if save_error and not baseline else 0
                    self.assertEqual(collect.read(folder / "create-trace.json"),
                                     {"device": device, "exit": exit_code, "baseline": baseline})
                    self.assertTrue((folder / "create-trace.log").is_file())
            self.assertEqual(replay.call_count, 2)
        stages = ("test", "trace", "delete") if trace_create else ("test", "delete")
        self.assertEqual(test_lifecycle, [(step, device) for device in (DEVICE, OTHER) for step in stages])
        self.assertEqual(installed, [(DEVICE, app), (OTHER, app)])
        self.assertEqual(deleted, [DEVICE, OTHER])
        self.assertEqual(startup, [
            (step, device) for device in (DEVICE, OTHER) for step in ("boot", "registry", "install")
        ])
        self.assertEqual(invocations, [
            ("build-for-testing", 900),
            ("test-without-building", "-only-testing:CountertopUITests/IndieHabitsUITests/testSaveThenRelaunch"),
            ("test-without-building", "-only-testing:CountertopUITests/IndieHabitsUITests/testCompletionThenRelaunch"),
        ])

    def test_installer_diagnostic_uses_only_the_exact_simulator_and_product(self):
        with TemporaryDirectory() as temporary:
            home = Path(temporary)
            product = Path("/build/HabitTracker.app")
            root = home / "Library/Logs/CoreSimulator"
            logs = root / DEVICE / "MobileInstallation"
            logs.mkdir(parents=True)
            other = root / OTHER / "MobileInstallation"
            other.mkdir(parents=True)
            (other / "mobile_installation.log.0").write_text(f"Install Successful for (Developer:{reference.BUNDLE_ID})\n")
            first = logs / "mobile_installation.log.0"
            first.write_text('Install of "/private/source/HabitTracker.app" type Developer\n'
                             f"Installing <MIInstallableBundle ID={reference.BUNDLE_ID}; Persona=ignored>\n"
                             f"Added pending LS operation <MILaunchServicesRegisterOperation: 123:1 {reference.BUNDLE_ID}/Domain>\n"
                             "Unrelated hostname and process details\n")
            (logs / "mobile_installation.log.1").symlink_to(other / "mobile_installation.log.0")
            with patch.object(reference.Path, "home", return_value=home):
                result = reference._installer_diagnostic(DEVICE, product)
                self.assertEqual(result, {"device": DEVICE, "status": "observed", "truncated": False,
                                          "events": ["requested", "installing", "registration_queued"]})
                first.write_text(f"Install Successful for (Developer:{reference.BUNDLE_ID}.different)\n")
                self.assertEqual(reference._installer_diagnostic(DEVICE, product)["status"], "no_matching_entries")
                first.unlink()
                self.assertEqual(reference._installer_diagnostic(DEVICE, product)["status"], "unavailable")

    def test_install_timeout_records_registration_without_starting_xctest(self):
        timeout = RuntimeError("simctl install timed out after 120 seconds")

        def invoke(args, **kwargs):
            match args[2:3]:
                case ["list"]:
                    return SimpleNamespace(stdout="{}")
                case ["create"]:
                    return SimpleNamespace(stdout=next(devices))
                case ["listapps"]:
                    return SimpleNamespace(returncode=0)
                case ["get_app_container"]:
                    device = args[3]
                    self.assertIn(device, (DEVICE, OTHER))
                    self.assertEqual(args[4:], [reference.BUNDLE_ID, "app"])
                    self.assertEqual(kwargs["timeout"], 20)
                    journey = "save" if device == DEVICE else "completion"
                    self.assertTrue((output / journey / "install-placement.json").is_file())
                    if not registry_responds:
                        raise RuntimeError("registry lookup timed out")
                    kwargs["log"].write(f"{reported}\n")
                    return SimpleNamespace(returncode=0)

        def record(args, path, budget):
            path.touch()
            if args[2:3] == ["bootstatus"]:
                return 0
            self.assertEqual(args[2:3], ["install"])
            self.assertEqual(budget, 120)
            raise timeout

        cases = ((b"built executable", True, True, True),
                 (b"different executable", True, True, False),
                 (b"built executable", False, True, None),
                 (b"built executable", True, False, True))
        for contents, inside_device, registry_responds, expected in cases:
            with self.subTest(inside_device=inside_device, registry_responds=registry_responds,
                              expected=expected), TemporaryDirectory() as temporary:
                scratch = Path(temporary)
                devices = iter((DEVICE, OTHER))
                output = scratch / "proof"
                product = scratch / "HabitTracker.app"
                product.mkdir()
                (product / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "HabitTracker"}))
                (product / "HabitTracker").write_bytes(b"built executable")
                parent = scratch / "Library/Developer/CoreSimulator/Devices"
                owner = DEVICE if inside_device else OTHER
                reported = (parent / owner / "data/Containers/Bundle/Application" /
                            "00000000-0000-0000-0000-000000000001" / product.name)
                reported.mkdir(parents=True)
                (reported / "HabitTracker").write_bytes(contents)
                (reported / "Info.plist").write_bytes(plistlib.dumps({
                    "CFBundleIdentifier": reference.BUNDLE_ID,
                }))
                if not inside_device:
                    (parent / DEVICE / "data/Containers/Bundle/Application").mkdir(parents=True)
                with (patch.object(reference.Path, "home", return_value=scratch),
                      patch.object(reference.apple, "_invoke", side_effect=invoke),
                      patch.object(reference.apple, "_destination",
                                   return_value=(dict(RUNTIME, identifier="18.6"), "iPhone15")),
                      patch.object(reference.reference, "_log", side_effect=record) as logged):
                    with self.assertRaisesRegex(RuntimeError, "simctl install timed out") as error:
                        reference.run(product, output, scratch, 1)
                self.assertIs(error.exception, timeout)
                self.assertEqual(logged.call_count, 4)
                self.assertFalse((output / "save/tests.json").exists())
                self.assertFalse((output / "completion/tests.json").exists())
                self.assertEqual(collect.read(output / "save/install-placement.json"), {
                    "device": DEVICE, "status": "present" if inside_device else "absent",
                    "executable_matches_build": expected,
                })
                self.assertEqual(collect.read(output / "save/install-registration.json"), {
                    "lookup_exit": 0 if registry_responds else None,
                    "executable_matches_build": expected if registry_responds else None,
                })
                self.assertEqual(collect.read(output / "save/install-stages.json"), {
                    "device": DEVICE, "status": "unavailable", "truncated": False, "events": [],
                })
                self.assertFalse((output / "result.json").exists())

    def test_failed_install_keeps_the_other_planned_journey_without_a_score_receipt(self):
        first_error = RuntimeError("simctl install timed out after 120 seconds")
        devices = iter((DEVICE, OTHER))
        lifecycle = []

        def invoke(args, **kwargs):
            match args[2:3]:
                case ["list"]:
                    return SimpleNamespace(stdout="{}")
                case ["create"]:
                    device = next(devices)
                    lifecycle.append(("create", device))
                    return SimpleNamespace(stdout=device)
                case ["listapps"]:
                    return SimpleNamespace(returncode=0)
                case ["get_app_container"]:
                    raise RuntimeError("registry lookup timed out")
                case ["delete"]:
                    lifecycle.append(("delete", args[3]))
                case ["get"]:
                    return SimpleNamespace(stdout="{}")

        def record(args, path, budget):
            path.touch()
            if args[2:3] == ["install"]:
                self.assertEqual(budget, 120)
                lifecycle.append(("install", args[3]))
                if args[3] == DEVICE:
                    raise first_error
            if args[1] == "test-without-building":
                lifecycle.append(("test", args[args.index("-destination") + 1].rsplit("=", 1)[-1]))
                self.assertIn("-only-testing:CountertopUITests/IndieHabitsUITests/testCompletionThenRelaunch", args)
                bundle = Path(args[-1])
                bundle.mkdir()
                (bundle / "Info.plist").touch()
            return 0

        with TemporaryDirectory() as temporary:
            scratch = Path(temporary)
            output = scratch / "proof"
            with (patch.object(reference.apple, "_invoke", side_effect=invoke),
                  patch.object(reference.apple, "_destination",
                               return_value=(dict(RUNTIME, identifier="18.6"), "iPhone15")),
                  patch.object(reference.reference, "_log", side_effect=record),
                  patch.object(reference, "_saved_title_diagnostic", return_value={"status": "observed"}),
                  patch.object(reference, "replay", return_value="pass") as replay):
                with self.assertRaises(RuntimeError) as error:
                    reference.run(scratch / "HabitTracker.app", output, scratch, 1)
            self.assertIs(error.exception, first_error)
            self.assertTrue((output / "save/install-placement.json").is_file())
            self.assertFalse((output / "save/tests.json").exists())
            self.assertTrue((output / "completion/tests.json").is_file())
            self.assertFalse((output / "result.json").exists())
            self.assertEqual(replay.call_count, 1)
        self.assertEqual(lifecycle, [
            ("create", DEVICE), ("install", DEVICE), ("delete", DEVICE),
            ("create", OTHER), ("install", OTHER), ("test", OTHER), ("delete", OTHER),
        ])

    def test_unresponsive_app_registry_stops_before_install(self):
        for exit_code in (None, 1):
            with self.subTest(exit_code=exit_code), TemporaryDirectory() as temporary:
                scratch = Path(temporary)
                output = scratch / "proof"

                def invoke(args, **kwargs):
                    match args[2:3]:
                        case ["list"]:
                            return SimpleNamespace(stdout="{}")
                        case ["create"]:
                            return SimpleNamespace(stdout=DEVICE)
                        case ["listapps"]:
                            self.assertEqual(args[3:], [DEVICE])
                            self.assertEqual(kwargs["timeout"], 360)
                            if exit_code is None:
                                raise RuntimeError("app registry did not respond")
                            return SimpleNamespace(returncode=exit_code)

                def record(args, path, budget):
                    self.assertEqual(args[2:3], ["bootstatus"])
                    self.assertEqual(budget, 420)
                    path.touch()
                    return 0

                with (patch.object(reference.apple, "_invoke", side_effect=invoke),
                      patch.object(reference.apple, "_destination",
                                   return_value=(dict(RUNTIME, identifier="18.6"), "iPhone15")),
                      patch.object(reference.reference, "_log", side_effect=record) as logged,
                      patch.object(reference.time, "monotonic", side_effect=[100, 160])):
                    with self.assertRaisesRegex(RuntimeError, "app registry"):
                        reference.run(scratch / "HabitTracker.app", output, scratch, 1)
                self.assertEqual(logged.call_count, 1)
                self.assertEqual(collect.read(output / "save/app-registry.json"), {"exit": exit_code})
                self.assertFalse((output / "result.json").exists())

    def test_create_dismisses_the_keyboard_via_the_passive_preview(self):
        fixture = reference.FIXTURE.read_text()
        create = fixture.split("private func create(", 1)[1].split("private static func onscreenKeyboardTop", 1)[0]
        preview = 'app.staticTexts.matching(identifier: "Creativity, inspiration, ideas")'
        geometry = "$0.width > 0 && $0.height > 0 && viewport.contains($0) && $0.maxY <= keyboardTop"
        gesture = "app.coordinate(withNormalizedOffset: offset).tap()"
        check = "guard try Self.onscreenKeyboardTop(in: snapshot, within: app.frame) == nil"
        title = "let entered = field.value as? String, entered == title"
        action = 'description: "Create").press(forDuration: 0.12)'
        self.assertIn(preview, create)
        self.assertNotIn("field.typeText", create[create.index(preview):])
        self.assertIn(geometry, create)
        self.assertIn("guard previews.count == 1", create)
        self.assertEqual(create.count(gesture), 1)
        self.assertEqual(create.count(action), 1)
        self.assertLess(create.index(geometry), create.index(gesture))
        self.assertLess(create.index(gesture), create.index(check))
        self.assertIn(title, create[create.index(check):create.index(action)])
        self.assertIn("let beforeDismissal = app.debugDescription", create)
        self.assertIn("let snapshot = app.debugDescription\n                afterDismissal = snapshot", create)
        self.assertEqual(create.count("app.debugDescription"), 2)
        failure = create.split("} catch {", 1)[1]
        self.assertIn('retainHierarchy(beforeDismissal, named: "diagnostic-indiehabits-before-dismissal")', failure)
        self.assertIn('retainHierarchy(afterDismissal, named: "diagnostic-indiehabits-after-dismissal")', failure)
        self.assertIn("throw error", failure)

    def test_read_waits_for_add_sheet_within_existing_navigation_budget(self):
        fixture = reference.FIXTURE.read_text()
        entries = fixture.split("private func entries(", 1)[1].split("private func rows", 1)[0]
        self.assertIn('app.navigationBars.matching(identifier: "Add Habit").firstMatch', entries)
        self.assertIn("let navigationDeadline = ProcessInfo.processInfo.systemUptime + 3", entries)
        self.assertIn("timeout: max(0, navigationDeadline - ProcessInfo.processInfo.systemUptime)", entries)
        self.assertEqual(entries.count("waitForNonExistence("), 1)
        self.assertLess(entries.index("waitForNonExistence("), entries.index("let bar = try onlyVisible("))

    def test_missing_actual_assertion_is_incomplete(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for message in (
                "XCTAssertTrue failed - fixture did not reach the row",
                "IndieHabitsUITests.swift:25: XCTAssertTrue failed - indiehabits.completion",
                "IndieHabitsUITests.swift:25: XCTAssertEqual failed: mismatch - indiehabits.completion.other",
            ):
                with self.subTest(message=message):
                    trial(folder, "completion", [1, 0, 1, 0], failure=message)
                    with self.assertRaisesRegex(RuntimeError, "before its persistence assertion"):
                        reference.replay(folder, "completion", DEVICE, RUNTIME, 65)

    def test_non_dismissing_create_cannot_score_even_with_a_diagnostic_title(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            trial(folder, "save", [0, 1, 1],
                  failure='IndieHabitsUITests.swift:81: failed: caught error: '
                          '"invalid(\\"Add Habit sheet did not dismiss before reading Current\\")"')
            collect.write(folder / "saved-title-diagnostic.json", {
                "status": "observed", "saved_title_count": 1,
            })
            with self.assertRaisesRegex(RuntimeError, "Non-assertion failure.*Add Habit sheet did not dismiss"):
                reference.replay(folder, "save", DEVICE, RUNTIME, 65)
