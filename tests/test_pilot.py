"""Pilot inputs stay separate from the immutable v1 fixture."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from experiments.cohort2.prepare import prepare
from simparity import collect


class Pilot(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.out = Path(workspace.name) / "pilot"

    def test_preserves_v1_probes_and_adds_five_distinct_methods(self):
        before = collect.contract()
        prepare(self.out)
        self.assertEqual(before, collect.contract())
        suite = collect.read(self.out / "suite.json")
        self.assertEqual(suite["version"], "2-pilot")
        for key in ("device", "os_major", "trials", "mutation"):
            self.assertEqual(suite[key], collect.SUITE[key])
        self.assertTrue(collect.CASES.items() <= suite["probes"].items())
        new = suite["probes"].keys() - collect.CASES.keys()
        self.assertEqual(len(new), 5)
        self.assertEqual({k.split(".")[0] for k in new},
                         {"state", "text", "presentation", "lifecycle", "storage"})
        methods = []
        for path in (self.out / "Countertop").glob("*Tests/*.swift"):
            methods.extend(re.findall(r"func (test\w+)\(", path.read_text()))
        self.assertCountEqual(methods, suite["probes"].values())

    def test_pilot_rejects_unmodified_v1_evidence(self):
        prepare(self.out)
        result = subprocess.run(
            [sys.executable, "-m", "simparity", "compare", "--linux",
             collect.ROOT / "evidence/linux-v1", "--out", "invalid"],
            cwd=self.out, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Suite, source, profile or toolchain pin mismatch", result.stderr)
        self.assertFalse((self.out / "invalid/report.json").exists())

    def test_ci_pilot_matches_the_measured_linux_fixture(self):
        prepare(self.out)
        reference = collect.read(collect.ROOT / "experiments/sp002/linux-pilot.json")
        result = subprocess.run(
            [sys.executable, "-c",
             "import json; from simparity.collect import contract; print(json.dumps(contract()))"],
            cwd=self.out, capture_output=True, text=True, timeout=15, check=True)
        self.assertEqual(json.loads(result.stdout), reference["fixture"])

    def test_v1_overlay_run_cannot_substitute_for_pilot(self):
        prepare(self.out)
        result = subprocess.run(
            [sys.executable, "-m", "simparity", "compare", "--sp001", "--linux",
             collect.ROOT / "evidence/sp001-linux", "--out", "invalid"],
            cwd=self.out, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Suite, source, profile or toolchain pin mismatch", result.stderr)
        self.assertFalse((self.out / "invalid/summary.md").exists())

    def test_deterministic_and_no_overwrite(self):
        prepare(self.out)
        with self.assertRaises(FileExistsError):
            prepare(self.out)
        other = self.out.with_name("second")
        prepare(other)
        def fingerprint(root):
            return collect.fingerprint({str(p.relative_to(root)): p.read_bytes()
                                        for p in root.rglob("*") if p.is_file()})
        self.assertEqual(fingerprint(self.out), fingerprint(other))

    def test_never_materializes_in_input_tree(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            prepare(collect.ROOT / "Countertop" / "nested")

    def test_control_injects_five_faults_and_preserves_every_assertion(self):
        prepare(self.out)
        bad = self.out.with_name("injected")
        prepare(bad, inject=True)
        self.assertEqual(collect.read(bad / "suite.json")["version"], "2-pilot-injected")
        changed = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*")
                   if p.is_file() and p.read_bytes() != (bad / p.relative_to(self.out)).read_bytes()}
        self.assertEqual(changed, {"suite.json", "Countertop/Countertop/SwiftUIProbes.swift"})
        def lines(root):
            return (root / "Countertop/Countertop/SwiftUIProbes.swift").read_text().splitlines()
        self.assertEqual(sum(a != b for a, b in zip(lines(self.out), lines(bad), strict=True)), 5)
