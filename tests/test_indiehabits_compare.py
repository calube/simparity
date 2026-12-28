from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

from simparity import collect, indiehabits_compare as compare, overlay
from tests.test_indiehabits_apple_journeys import trial


PASS = {"save": "pass", "completion": "pass"}


def native_archive(folder, index, *, repeated=None):
    proof = folder / "journeys"
    proof.mkdir(parents=True)
    outcomes = {}
    for sequence, (name, counts) in enumerate(compare.apple.COUNTS.items(), 1):
        archive = proof / name
        archive.mkdir()
        device = str(UUID(int=index * 10 + sequence)).upper()
        root = f"0~{index}_{sequence}" if repeated is None else f"0~{repeated}_{sequence}"
        trial(archive, name, counts, device=device, attachment_device=device, root=root)
        outcomes[name] = {"device": device, "exit": 0, "result": "pass"}
    files = {file.relative_to(proof).as_posix(): overlay.sha(file)
             for file in proof.rglob("*") if file.is_file() and compare.apple.BUNDLE not in file.parts}
    collect.write(proof / "result.json", {
        "trial": index, "profile": {"device": "iPhone 15", "os": "18.6", "build": "22G86"},
        "fixture_sha256": overlay.sha(compare.apple.FIXTURE), "journeys": outcomes, "sha256": files,
    })
    (folder / "build.log").write_text(
        "Validate /tmp/products/Debug-iphonesimulator/HabitTracker.app "
        "(in target 'HabitTracker' from project 'HabitTracker')\n"
        "** BUILD SUCCEEDED **\n"
    )
    (folder / "notification-scope").mkdir()
    collect.write(folder / "notification-scope/result.json", {})
    collect.write(folder / "result.json", {
        "schema_version": 1, "kind": "apple-build-reference", "outcome": "built", "paired": False,
        "source": compare.SOURCE, "build_exit": 0, "collection_seconds": 50,
        "profile": {"architecture": "x86_64", "sdk_version": "18.5", "xcode_version": "16.4", "xcode_build": "16F6"},
        "journeys": outcomes, "sha256": {name: overlay.sha(folder / name)
                                      for name in ("build.log", "notification-scope/result.json", "journeys/result.json")},
    })


class IndieHabitsComparisonTests(unittest.TestCase):
    def test_workflow_replays_the_full_collection_from_this_run(self):
        workflow = (compare.reference.ROOT / ".github/workflows/compatibility.yml").read_text()
        _, apple_header, remainder = workflow.partition("\n  indiehabits-apple-journeys:\n")
        self.assertTrue(apple_header, "Independent Apple trial job is required")
        apple_job, linux_header, remainder = remainder.partition("\n  indiehabits-linux-journeys:\n")
        self.assertTrue(linux_header, "Independent Linux collection is required")
        linux_job, compare_header, comparison = remainder.partition("\n  compare-indiehabits:\n")
        self.assertTrue(compare_header, "Paired comparison is required")
        self.assertIn(f"trial: {list(compare.TRIALS)}", apple_job)
        self.assertIn("fail-fast: false", apple_job)
        self.assertIn('python3 -m simparity.indiehabits_apple --journey-trial "$TRIAL"', apple_job)
        for collector in (apple_job, linux_job):
            self.assertIn('test -s "$output/result.json"', collector)
        self.assertIn("needs: [indiehabits-linux-journeys, indiehabits-apple-journeys]", comparison)
        self.assertIn("if: always()", comparison)
        incomplete = ("if: needs.indiehabits-linux-journeys.result != 'success' || "
                      "needs.indiehabits-apple-journeys.result != 'success'")
        self.assertIn(incomplete, comparison)
        self.assertLess(comparison.index(incomplete), comparison.index("uses: actions/download-artifact"))
        artifacts = ("indiehabits-linux-journeys", *(
            f"indiehabits-apple-journeys-{trial}" for trial in compare.TRIALS))
        for name in artifacts:
            with self.subTest(artifact=name):
                self.assertIn(f"          name: {name}\n"
                              f"          path: runs/external/{name}\n", comparison)
        self.assertIn("python3 -m simparity.indiehabits_compare", comparison)

    def test_a_native_failure_is_a_false_pass(self):
        apple = {"save": "pass", "completion": "fail"}
        result = compare.classify([PASS] * 3, [apple] * 3)
        self.assertEqual(result["counts"], {"both_pass": 1, "false_pass": 1})
        self.assertEqual((result["stable_pairs"], result["planned"]), (2, 2))
        self.assertEqual(result["false_pass_rate"], .5)
        self.assertFalse(result["all_confirmed"])

    def test_a_flaky_journey_stays_in_the_denominator(self):
        apple = {"save": "pass", "completion": "fail"}
        result = compare.classify([PASS] * 3, [PASS, apple, PASS])
        self.assertEqual((result["stable_pairs"], result["planned"]), (1, 2))
        self.assertEqual(result["confirmed_fraction"], .5)
        self.assertEqual(result["rows"]["completion"]["result"], "flaky")

    def test_native_evidence_rejects_reused_result_with_fresh_device_ids(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archives = [folder / str(i) for i in (1, 2, 3)]
            for index, archive in enumerate(archives, 1):
                native_archive(archive, index)
            self.assertEqual(compare.native_trials(archives), ([PASS] * 3, [50] * 3))
            duplicate = folder / "duplicate"
            native_archive(duplicate, 2, repeated=1)
            with self.assertRaisesRegex(RuntimeError, "Reused IndieHabits simulator or native result"):
                compare.native_trials([archives[0], duplicate, archives[2]])

    def test_native_receipt_requires_a_validated_simulator_app_build(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            archives = [folder / str(i) for i in (1, 2, 3)]
            for index, archive in enumerate(archives, 1):
                native_archive(archive, index)
            build = archives[0] / "build.log"
            identity = collect.read(archives[0] / "result.json")
            original = build.read_text()
            for log in ("** BUILD SUCCEEDED **\n", original.replace("SUCCEEDED", "FAILED"),
                        original.replace("HabitTracker.app", "Different.app")):
                with self.subTest(log=log):
                    build.write_text(log)
                    identity["sha256"]["build.log"] = overlay.sha(build)
                    collect.write(archives[0] / "result.json", identity)
                    with self.assertRaisesRegex(RuntimeError, "Missing verified IndieHabits simulator build"):
                        compare.native_trials(archives)

    def test_missing_or_skipped_native_evidence_blocks_scoring(self):
        for apple in ([PASS] * 2, [dict(PASS, completion="skip")] * 3):
            with self.subTest(apple=apple), self.assertRaises(RuntimeError):
                compare.classify([PASS] * 3, apple)
