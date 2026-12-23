import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from simparity import external


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "experiments/external/view-lifecycle.json"


class ExternalManifestTests(unittest.TestCase):
    def test_pinned_manifest_has_two_journeys(self):
        manifest = external.load_manifest(MANIFEST)
        self.assertEqual(manifest["revision"], "14f55a35db7e3845cd99b159c2d3ee41bcac023c")
        self.assertEqual([x["id"] for x in manifest["journeys"]],
                         ["conditional-content", "elapsed-time"])

    def test_ci_runs_and_retains_the_external_candidate(self):
        workflow = (ROOT / ".github/workflows/compatibility.yml").read_text()
        build = workflow.index("python3 experiments/sp002/build.py")
        external_run = workflow.index("python3 -m simparity.external")
        upload = workflow.index("name: external-view-lifecycle-linux")
        self.assertLess(build, external_run)
        self.assertLess(external_run, upload)
        self.assertIn("if: always() && matrix.backend == 'linux'", workflow[external_run:upload])

    def test_manifest_rejects_moving_revision(self):
        value = json.loads(MANIFEST.read_text())
        value["revision"] = "main"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "not pinned"):
                external.load_manifest(path)

    def test_manifest_rejects_output_traversal(self):
        value = json.loads(MANIFEST.read_text())
        value["journeys"][0]["outputs"][0] = "../source.swift"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "file names"):
                external.load_manifest(path)


class ExternalEvidenceTests(unittest.TestCase):
    def test_ui_assertion_accepts_observed_switch_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "views.txt").write_text("_TtC7SwiftUI10_SUISwitch (0 0; 51 x 31) text=off\n")
            result = external.verify_assertions(path, [{
                "type": "contains_regex", "file": "views.txt",
                "pattern": "_SUISwitch .* text=off$",
            }])
            self.assertEqual(result[0]["matches"], 1)

    def test_ui_assertion_rejects_false_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "views.txt").write_text("_SUISwitch (0 0; 51 x 31) text=on\n")
            with self.assertRaisesRegex(external.JourneyFailure, "did not match"):
                external.verify_assertions(path, [{
                    "type": "contains_regex", "file": "views.txt",
                    "pattern": "_SUISwitch .* text=off$",
                }])

    def test_timer_assertion_requires_every_timer_to_advance(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "before.txt").write_text("text=0:01 ago\ntext=0:01 ago\n")
            (path / "after.txt").write_text("text=0:05 ago\ntext=0:05 ago\n")
            result = external.verify_assertions(path, [{
                "type": "timer_advanced", "before": "before.txt", "after": "after.txt",
                "minimum_count": 2,
            }])
            self.assertEqual(result[0]["after_seconds"], [5, 5])
            (path / "after.txt").write_text("text=0:05 ago\ntext=0:01 ago\n")
            with self.assertRaisesRegex(external.JourneyFailure, "did not advance"):
                external.verify_assertions(path, [{
                    "type": "timer_advanced", "before": "before.txt", "after": "after.txt",
                    "minimum_count": 2,
                }])

    def test_source_inventory_detects_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "App.swift").write_text("let value = 1\n")
            before = external.source_inventory(root, "build")
            (root / "build").mkdir()
            (root / "build/App").write_text("binary")
            self.assertEqual(external.source_inventory(root, "build"), before)
            (root / "App.swift").write_text("let value = 2\n")
            self.assertNotEqual(external.source_inventory(root, "build"), before)

    def test_checkout_control_rejects_modified_source(self):
        manifest = {"revision": "", "source_sha256": "", "build_output": "build",
                    "source_file_count": 1}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", root], check=True)
            subprocess.run(["git", "-C", root, "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", root, "config", "user.email", "test@example.com"], check=True)
            (root / "App.swift").write_text("let value = 1\n")
            subprocess.run(["git", "-C", root, "add", "App.swift"], check=True)
            subprocess.run(["git", "-C", root, "commit", "-qm", "fixture"], check=True)
            manifest["revision"] = subprocess.check_output(
                ["git", "-C", root, "rev-parse", "HEAD"], text=True
            ).strip()
            manifest["source_sha256"] = external.source_inventory(root, "build")[0]
            external.verify_checkout(root, manifest)
            (root / "App.swift").write_text("let value = 2\n")
            with self.assertRaisesRegex(RuntimeError, "not clean"):
                external.verify_checkout(root, manifest)


if __name__ == "__main__":
    unittest.main()
