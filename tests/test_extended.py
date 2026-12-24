"""The exploratory inventory is additive and must not couple storage tests."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from experiments.cohort2.prepare import prepare
from simparity import collect


class Extended(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.out = Path(workspace.name) / "extended"
        subprocess.run([sys.executable, "experiments/cohort2/extend.py", self.out],
                       cwd=collect.ROOT, timeout=15, check=True)

    def test_twenty_five_new_cases_keep_v1_and_the_pilot(self):
        pilot = self.out.with_name("pilot")
        prepare(pilot)
        original = collect.read(pilot / "suite.json")
        suite = collect.read(self.out / "suite.json")
        measured = collect.read(collect.ROOT / "experiments/cohort2/extended-linux.json")
        replay = subprocess.run(
            [sys.executable, "-c",
             "import json; from simparity.collect import contract, apple_test_timeout; "
             "print(json.dumps({'contract': contract(), 'timeout': apple_test_timeout()}))"],
            cwd=self.out, capture_output=True, text=True, timeout=15, check=True)
        generated = json.loads(replay.stdout)
        self.assertEqual(generated["contract"], measured["isolated_keys"]["contract"])
        self.assertEqual(generated["timeout"], 1200)
        self.assertEqual(suite["version"], "2-exploratory")
        for key in ("device", "os_major", "trials", "mutation"):
            self.assertEqual(suite[key], original[key])
        probes = suite["probes"]
        self.assertTrue(original["probes"].items() <= probes.items())
        new = probes.keys() - collect.CASES.keys()
        self.assertEqual(Counter(key.split(".")[0] for key in new),
                         dict(state=5, text=5, lifecycle=5, presentation=5, storage=5))
        methods = []
        for path in (self.out / "Countertop").glob("*Tests/*.swift"):
            methods.extend(re.findall(r"func (test\w+)\(", path.read_text()))
        self.assertEqual(len(set(methods)), 32)
        self.assertCountEqual(methods, probes.values())

    def test_independent_keys_never_writes_the_last_write_wins_key(self):
        # The same installed app persists preferences across test methods.
        project = self.out / "Countertop"
        ui = (project / "CountertopUITests/CountertopUITests.swift").read_text()
        case = ui.split("func testIndependentKeys() {", 1)[1].split("\n    }", 1)[0]
        self.assertIn('see(app, "Guests 0")', case)
        self.assertEqual(re.findall(r'tap\(app, "(\w+)"\)', case), ["move", "addGuests"])
        app = (project / "Countertop/SwiftUIProbes.swift").read_text()
        self.assertIn('@AppStorage("guests") private var guests = 0', app)
        self.assertIn('@AppStorage("quantity") private var quantity = 0', app)
        self.assertIn('guests = 2; edited = true }.accessibilityIdentifier("addGuests")', app)

    def test_ci_collects_the_expanded_cohort_once_per_backend(self):
        workflow = (collect.ROOT / ".github/workflows/compatibility.yml").read_text()
        apple_job = workflow.split("  cohort2-apple:\n", 1)[1].split(
            "\n  compare-cohort2:\n", 1)[0]
        self.assertIn("timeout-minutes: 135", apple_job)
        self.assertEqual(workflow.count("experiments/cohort2/extend.py runs/cohort2"), 3)
        self.assertEqual(
            workflow.count("python3 -m simparity run apple --require-arm64-reference --out runs/cohort2-apple"),
            1,
        )
        self.assertEqual(workflow.count("python3 -m simparity run linux --sp001 --out runs/cohort2-linux"), 1)
        self.assertEqual(workflow.count("python3 -m simparity run linux --sp002 --out runs/cohort2-sp002"), 1)
        self.assertIn("--apple runs/cohort2-apple --out runs/cohort2-comparison", workflow)
        self.assertNotIn("name: pilot-apple", workflow)
