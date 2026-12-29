from contextlib import closing
from pathlib import Path
import plistlib
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

from simparity import collect, habittracking_compare as pairing, overlay


class HabitTrackingComparisonTests(unittest.TestCase):
    def test_workflow_downloads_each_journey_into_its_replay_directory(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/compatibility.yml").read_text()
        comparison = workflow.split("\n  compare-habittracking:\n", 1)[1]
        artifacts = ("habittracking-linux-journeys", *(
            f"habittracking-apple-journeys-{trial}" for trial in pairing.TRIALS))
        for name in artifacts:
            with self.subTest(artifact=name):
                self.assertIn(f"          name: {name}\n"
                              f"          path: runs/external/{name}\n", comparison)

    def test_workflow_keeps_collecting_after_a_failed_view_lifecycle_matrix(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/compatibility.yml").read_text()
        views, habits = workflow.split("\n  habittracking-apple-build:\n", 1)
        view_job = views.split("\n  external-view-lifecycle-apple:\n", 1)[1]
        build_job = habits.split("\n  habittracking-apple-journeys:\n", 1)[0]
        trials_job = habits.split("\n  habittracking-apple-journeys:\n", 1)[1].split("\n  compare-habittracking:\n", 1)[0]
        self.assertIn("if: ${{ !cancelled() && needs.habittracking-apple-build.result == 'success' }}", trials_job)
        self.assertNotIn("continue-on-error:", view_job)
        self.assertIn("needs: [external-view-lifecycle-apple]", build_job)
        self.assertIn(
            "if: ${{ !cancelled() && (needs.external-view-lifecycle-apple.result == 'success' "
            "|| needs.external-view-lifecycle-apple.result == 'failure') }}",
            build_job,
        )

    def test_complete_red_keeps_two_pairs_and_reports_false_passes(self):
        green = {"save": "pass", "completion": "pass"}
        red = {"save": "pass", "completion": "fail"}
        with (patch.object(pairing, "_linux", return_value=([green] * 3, [44.0] * 3)),
              patch.object(pairing, "_apple", return_value=([red] * 3, [800.0] * 3))):
            result = pairing.report(Path("linux"), Path("sp002"), [])
        self.assertEqual(result["rows"]["completion"]["result"], "false_pass")
        self.assertEqual(result["planned"], 2)
        self.assertEqual(result["stable_pairs"], 2)
        self.assertEqual(result["false_pass_rate"], 0.5)
        self.assertFalse(result["all_confirmed"])

    def test_one_flaky_trial_does_not_reduce_the_denominator(self):
        green = {"save": "pass", "completion": "pass"}
        red = {"save": "fail", "completion": "pass"}
        with (patch.object(pairing, "_linux", return_value=([green] * 3, [44.0] * 3)),
              patch.object(pairing, "_apple", return_value=([green, red, green], [800.0] * 3))):
            result = pairing.report(Path("linux"), Path("sp002"), [])
        self.assertEqual(result["rows"]["save"]["result"], "flaky")
        self.assertEqual(result["stable_pairs"], 1)
        self.assertEqual(result["planned"], 2)
        self.assertEqual(result["confirmed_fraction"], 0.5)

    def test_missing_or_changed_raw_bytes_invalidate_replay(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            capture = folder / "saved.txt"
            capture.write_text("actual")
            hashes = {capture.name: overlay.sha(capture)}
            pairing._verify_files(folder, hashes)
            capture.write_text("forged")
            with self.assertRaises(ValueError):
                pairing._verify_files(folder, hashes)
            capture.unlink()
            with self.assertRaises(ValueError):
                pairing._verify_files(folder, hashes)

    def test_apple_replay_rejects_an_incomplete_inventory(self):
        with self.assertRaisesRegex(ValueError, "Incomplete HabitTracking Apple trials"):
            pairing._apple([Path("trial-1"), Path("trial-3")])

    def test_apple_replay_requires_the_native_bundles_alongside_portable_exports(self):
        with TemporaryDirectory() as directory:
            folders = [Path(directory) / f"trial-{i}" for i in pairing.TRIALS]
            for trial, folder in zip(pairing.TRIALS, folders, strict=True):
                journeys = {}
                hashes = {}
                for index, journey in enumerate(pairing.JOURNEYS):
                    journeys[journey] = {"result": "pass", "exit": 0,
                                         "device": str(UUID(int=2 * trial + index))}
                    bundle = folder / journey / "HabitTracking.xcresult"
                    data = bundle / "Data"
                    data.mkdir(parents=True)
                    root_id = f"0~{str(2 * trial + index) * 86}=="
                    (bundle / "Info.plist").write_bytes(plistlib.dumps({"rootId": {"hash": root_id}}))
                    with closing(sqlite3.connect(bundle / "database.sqlite3")) as db, db:
                        db.executescript("""
                            CREATE TABLE Devices (identifier TEXT, modelName TEXT,
                                                  operatingSystemVersionWithBuildNumber TEXT);
                            CREATE TABLE RunDestinations (device_fk INTEGER, architecture TEXT);
                            CREATE TABLE TestCases (identifier TEXT);
                            CREATE TABLE TestCaseRuns (testCase_fk INTEGER, result TEXT);
                            INSERT INTO RunDestinations VALUES (1, 'x86_64');
                            INSERT INTO TestCaseRuns VALUES (1, 'Success');
                        """)
                        db.execute("INSERT INTO Devices VALUES (?, 'iPhone 15', '18.6 (22G86)')",
                                   (journeys[journey]["device"].upper(),))
                        db.execute("INSERT INTO TestCases VALUES (?)",
                                   (f"{pairing.apple.CLASS}/{pairing.apple.METHODS[journey]}()",))
                    (data / f"data.{root_id}").write_bytes(b"root object")
                    (data / f"refs.{root_id}").write_bytes(b"root references")
                    export = bundle.parent / "tests.json"
                    collect.write(export, {})
                    hashes[export.relative_to(folder).as_posix()] = overlay.sha(export)
                collect.write(folder / "result.json", {
                    "schema_version": 1, "backend": "apple", "paired": False, "app": pairing.APP,
                    "trial": trial, "collection_seconds": 1.0, "journeys": journeys, "sha256": hashes,
                    "fixture_sha256": overlay.sha(pairing.apple.FIXTURE),
                    "profile": {"device": "iPhone 15", "os": "18.6", "build": "22G86",
                                "architecture": "x86_64", "xcode_version": "16.4", "xcode_build": "16F6"},
                })
            with (patch.object(pairing.apple, "_result", return_value="pass"),
                  patch.object(pairing.apple, "_replay")):
                outcomes, _ = pairing._apple(folders)
                self.assertEqual(outcomes, [{"save": "pass", "completion": "pass"}] * 3)
                bundle = folders[0] / "completion" / "HabitTracking.xcresult"
                refs, = (bundle / "Data").glob("refs.*")
                for missing in (bundle, bundle / "Data", bundle / "database.sqlite3", refs):
                    with self.subTest(missing=missing.name):
                        moved = Path(directory) / "unavailable"
                        missing.rename(moved)
                        try:
                            with self.assertRaisesRegex(ValueError, "Incomplete HabitTracking XCResult"):
                                pairing._apple(folders)
                        finally:
                            moved.rename(missing)
                for name, content in (
                    ("Info.plist", b'<?xml version="1.0"?><plist><dict>'),
                    ("Info.plist", plistlib.dumps({"rootId": {"hash": "../unrelated"}})),
                    ("database.sqlite3", b"invalid header"),
                ):
                    with self.subTest(corrupt=name, payload=content):
                        changed = bundle / name
                        original = changed.read_bytes()
                        changed.write_bytes(content)
                        try:
                            with self.assertRaisesRegex(ValueError, "Incomplete HabitTracking XCResult"):
                                pairing._apple(folders)
                        finally:
                            changed.write_bytes(original)
                database = bundle / "database.sqlite3"
                for update, value in (
                    ("UPDATE TestCaseRuns SET result = ?", "Failure"),
                    ("UPDATE TestCases SET identifier = ?", "HabitTrackingUITests/testDifferentJourney()"),
                    ("UPDATE Devices SET identifier = ?", str(UUID(int=9)).upper()),
                ):
                    with self.subTest(update=update):
                        original_database = database.read_bytes()
                        try:
                            with closing(sqlite3.connect(database)) as db, db:
                                db.execute(update, (value,))
                            with self.assertRaisesRegex(ValueError, "HabitTracking native XCResult disagrees"):
                                pairing._apple(folders)
                        finally:
                            database.write_bytes(original_database)
                duplicate = folders[1] / "completion" / bundle.name
                shutil.rmtree(duplicate)
                shutil.copytree(bundle, duplicate)
                with self.assertRaisesRegex(ValueError, "HabitTracking native XCResult reused"):
                    pairing._apple(folders)

    def test_linux_requires_complete_compiler_evidence(self):
        passing = {"save": "pass", "completion": "pass"}
        with TemporaryDirectory() as directory:
            source = Path(directory)
            completed = "isim build: done: /tmp/sample/build/HabitTracking.app\n"
            for scenario, log, error in (
                ("missing", None, "compiler logs"),
                ("truncated", "isim build: HabitTracking: application -> build/HabitTracking.app\n",
                 "did not complete"),
                ("compiler_error", completed, "missing Foundation declaration"),
                ("completed", completed, None),
            ):
                with self.subTest(scenario=scenario):
                    root = source / scenario
                    samples = []
                    for trial in pairing.TRIALS:
                        folder = root / f"trial-{trial}"
                        for journey, names in pairing.linux.LAUNCHES.items():
                            (folder / journey).mkdir(parents=True)
                            for name in names:
                                (folder / journey / f"{name}.log").write_text(f"{trial} {name}\n")
                        if log is not None:
                            (folder / "compile").mkdir()
                            (folder / "compile/typecheck.log").write_text(
                                pairing.compiler.MISSING_DATA if scenario == "compiler_error" else ""
                            )
                            (folder / "compile/build.log").write_text(log)
                        sample = {
                            "trial": trial, "journeys": passing, "collection_seconds": 1.0,
                            "sha256": {str(p.relative_to(folder)): overlay.sha(p)
                                       for p in folder.rglob("*.log")},
                        }
                        collect.write(folder / "result.json", sample)
                        samples.append(sample)
                    collect.write(root / "result.json", {
                        "schema_version": 1, "backend": "linux", "paired": False, "app": pairing.APP,
                        "profile": {
                            "device": "iphone15", "os_major": 18, "architecture": "x86_64",
                            "overlay": {}, "header_sha256": pairing.compiler.CANDIDATE_HEADER,
                            "patch_sha256": overlay.sha(pairing.compiler.PATCH),
                        },
                        "samples": samples,
                    })
                    with (patch.object(collect, "load", return_value=({}, {"overlay": {}})),
                          patch.object(pairing, "_launch_identity", side_effect=str),
                          patch.object(pairing.linux, "replay", return_value=passing)):
                        if error is None:
                            self.assertEqual(pairing._linux(root, Path("sp002"))[0], [passing] * 3)
                        else:
                            with self.assertRaisesRegex(ValueError, error):
                                pairing._linux(root, Path("sp002"))

    def test_rehashed_launch_keeps_its_process_identity(self):
        started = ("2026-12-24 23:56:36.438 HabitTracking[148:68b400] isim: "
                   "launching HabitTracking (com.bozdemir.HabitTracking) on iPhone 15\n")
        stopped = ("2026-12-24 23:56:42.384 HabitTracking[148:68b400] isim: "
                   "application terminated\n")
        with TemporaryDirectory() as directory:
            original = Path(directory) / "save.log"
            replacement = Path(directory) / "relaunch.log"
            original.write_text(started + stopped)
            replacement.write_text(started + stopped + "unrelated diagnostic\n")
            self.assertNotEqual(overlay.sha(original), overlay.sha(replacement))
            self.assertEqual(pairing._launch_identity(original), pairing._launch_identity(replacement))
            for malformed in (started, stopped + started, started + stopped.replace("[148:", "[306:")):
                with self.subTest(log=malformed):
                    replacement.write_text(malformed)
                    with self.assertRaisesRegex(ValueError, "launch and termination"):
                        pairing._launch_identity(replacement)
