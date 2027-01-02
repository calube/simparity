from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

from simparity import collect, indiehabits_journeys_linux as linux, overlay


METHOD = linux.METHODS["save"]
CLASS = f"{linux.HOST}.{linux.SUITE}"
MESSAGE = 'XCTAssertEqual failed: ("[0, 1, 0]") is not equal to ("[0, 1, 1]") - indiehabits.save'


def receipt(folder, counts, *, failure=None):
    totals = {"tests": "1", "failures": str(int(failure is not None)), "skipped": "0"}
    tree = ET.Element("testsuites", {"name": f"{linux.HOST}.xctest", **totals})
    suite = ET.SubElement(tree, "testsuite", {"name": linux.SUITE, **totals})
    case = ET.SubElement(suite, "testcase", {"name": METHOD, "classname": CLASS, "time": "5.3"})
    if failure:
        ET.SubElement(case, "failure", {"message": failure})
    ET.ElementTree(tree).write(folder / "xctest.xml")
    proof = folder / "attachments" / CLASS / METHOD
    proof.mkdir(parents=True, exist_ok=True)
    collect.write(proof / "IndieHabits.save.json", counts)
    outcome = "failed" if failure else "passed"
    (folder / "xctest.log").write_text(
        f"Test Case '-[{CLASS} {METHOD}]' started.\n"
        "2026-12-27 01:00:00.000 HabitTracker[10:abc] isim: launching HabitHub (com.saikatkumardey.indiehabits) on iPhone 15\n"
        "2026-12-27 01:00:01.000 HabitTracker[10:abc] isim: application terminated\n"
        "2026-12-27 01:00:02.000 HabitTracker[11:abc] isim: launching HabitHub (com.saikatkumardey.indiehabits) on iPhone 15\n"
        f"Test Case '-[{CLASS} {METHOD}]' {outcome} (5.300 seconds).\n"
        "2026-12-27 01:00:03.000 HabitTracker[11:abc] isim: application terminated\n"
    )
    return tree


class IndieHabitsLinuxReplayTests(unittest.TestCase):
    def test_actual_assertion_detects_missing_persistence(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt(folder, [0, 1, 1])
            result, launches = linux.replay(folder, "save", 0)
            self.assertEqual(result, "pass")
            self.assertEqual([pid for _, pid in launches], ["10", "11"])
            receipt(folder, [0, 1, 0], failure=MESSAGE)
            self.assertEqual(linux.replay(folder, "save", 1)[0], "fail")

    def test_a_green_xml_cannot_mask_missing_persistence_or_relaunch(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt(folder, [0, 1, 0])
            with self.assertRaisesRegex(RuntimeError, "disagree with XCTest"):
                linux.replay(folder, "save", 0)
            receipt(folder, [0, 1, 1])
            log = folder / "xctest.log"
            log.write_text("".join(line for line in log.read_text().splitlines(keepends=True) if "[11:abc]" not in line))
            with self.assertRaisesRegex(RuntimeError, "Incomplete IndieHabits launch"):
                linux.replay(folder, "save", 0)

    def test_named_failure_must_report_the_captured_counts(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for counts, message in (
                ([0, 2, 0], MESSAGE),
                ([0, 1, 0], MESSAGE.replace("[0, 1, 1]", "[0, 1, 2]")),
            ):
                with self.subTest(counts=counts, message=message):
                    receipt(folder, counts, failure=message)
                    with self.assertRaisesRegex(RuntimeError, "IndieHabits assertion disagrees with"):
                        linux.replay(folder, "save", 1)

    def test_green_xml_requires_the_same_console_case_and_verdict(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt(folder, [0, 1, 1])
            log = folder / "xctest.log"
            original = log.read_text()
            for edited in (
                original.replace("passed (5.300 seconds)", "failed (5.300 seconds)"),
                original.replace(METHOD, "testDifferentJourney"),
                "\n".join(line for line in original.splitlines() if "passed (5.300" not in line),
            ):
                with self.subTest(edited=edited):
                    log.write_text(edited)
                    with self.assertRaisesRegex(RuntimeError, "IndieHabits console disagrees with JUnit"):
                        linux.replay(folder, "save", 0)

    def test_requires_each_app_launch_inside_the_named_xctest(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt(folder, [0, 1, 1])
            log = folder / "xctest.log"
            start, launch, stop, relaunch, verdict, cleanup = log.read_text().splitlines(keepends=True)
            for lines in (
                (launch, start, stop, relaunch, verdict, cleanup),
                (start, launch, stop, verdict, relaunch, cleanup),
            ):
                log.write_text("".join(lines))
                with self.assertRaisesRegex(RuntimeError, "IndieHabits launch outside the named XCTest"):
                    linux.replay(folder, "save", 0)

    def test_runtime_receipt_binds_source_and_actual_binaries(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            log = folder / "abi.log"
            log.write_text("abi check: OK\n")
            files = {name: "1" * 64 for name in linux.RUNTIME_FILES}
            profile = {"device": "iphone15"}
            build = {
                "schema_version": 1, "source_revision": linux.SDK_SOURCE, "source_tree": linux.SDK_TREE,
                "profile": profile, "runtime_files": files, "abi_log_sha256": overlay.sha(log),
                "uikit_recipe_sha256": overlay.sha(linux.external.ROOT / "experiments/sp002/build.py"),
                "build_recipe_sha256": overlay.sha(linux.RECIPE / "build_runtime.py"),
                "patch_sha256": overlay.sha(linux.RECIPE / "sdk.patch"),
            }
            linux._check_build(build, log, profile, files)
            drift = {**files, "bin/isim-runtime": "2" * 64}
            with self.assertRaisesRegex(RuntimeError, "pinned source build receipt"):
                linux._check_build(build, log, profile, drift)
            log.write_text("abi check: failed\n")
            with self.assertRaisesRegex(RuntimeError, "pinned source build receipt"):
                linux._check_build(build, log, profile, files)

    def test_fixture_errors_and_orphan_errors_are_incomplete(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            receipt(folder, [0, 1, 0], failure="caught error: row is missing")
            with self.assertRaisesRegex(RuntimeError, "stopped before"):
                linux.replay(folder, "save", 1)
            tree = receipt(folder, [0, 1, 1])
            ET.SubElement(tree, "error", {"message": "runner failed"})
            ET.ElementTree(tree).write(folder / "xctest.xml")
            with self.assertRaisesRegex(RuntimeError, "Incomplete or ambiguous"):
                linux.replay(folder, "save", 0)
