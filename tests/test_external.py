import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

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
        upload = workflow.index("name: external-view-lifecycle-linux-trials")
        step = workflow[build:upload]
        self.assertIn("for trial in 1 2 3", step)
        self.assertIn('worktree add -q --detach "$checkout" "$VIEW_LIFECYCLE_REVISION"', step)
        self.assertIn('--out "runs/external/ViewLifecycle-linux/trial-$trial" || status=1', step)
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
    def test_linux_collection_time_includes_overhead_around_build_and_journeys(self):
        manifest = external.load_manifest(MANIFEST)
        states = set()

        def execute(command, *, cwd, env, **options):
            if command[1] == "build":
                (cwd / manifest["app"]).mkdir(parents=True)
                return 2.0
            states.add(env["ISIM_DATA"])
            journey = next(item for item in manifest["journeys"] if item["id"] == cwd.name)
            for filename in journey["outputs"]:
                (cwd / filename).touch()
            return 3.0

        with (tempfile.TemporaryDirectory() as directory,
              patch.object(external.platform, "system", return_value="Linux"),
              patch.object(external.platform, "machine", return_value="x86_64"),
              patch.object(external, "verify_checkout", return_value=("source", 33)),
              patch.object(external, "source_inventory", return_value=("source", 33)),
              patch.object(external, "_git", return_value=manifest["revision"]),
              patch.object(external, "runtime_environment", return_value={}),
              patch.object(external.overlay, "verify", return_value={}),
              patch.object(external.subprocess, "check_output", side_effect=["isim 0.36.0", "Swift 6.2.4"]),
              patch.object(external, "_execute", side_effect=execute),
              patch.object(external, "verify_assertions", return_value=[]),
              patch.object(external.time, "monotonic", side_effect=[100.0, 114.0])):
            root = Path(directory)
            result = external.run(manifest, root / "source", root / "runtime", root / "out")
            self.assertEqual(result, json.loads((root / "out/result.json").read_text()))
        self.assertEqual(result["collection_seconds"], 14.0)
        self.assertEqual(result["build_seconds"], 2.0)
        self.assertEqual([journey["seconds"] for journey in result["journeys"]], [3.0, 3.0])
        self.assertEqual(len(states), 2)
        self.assertFalse(result["paired"])

    def test_conditional_content_rejects_stale_branch_even_when_switch_changes(self):
        assertions = external.load_manifest(MANIFEST)["journeys"][0]["assertions"]
        archived = ROOT / "evidence/ViewLifecycle"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            before = (archived / "on.txt").read_text()
            after = (archived / "off.txt").read_text()
            (output / "on.txt").write_text(before)
            (output / "off.txt").write_text(after)
            external.verify_assertions(output, assertions)
            # Leave the switch on and the explanatory text intact, but show
            # the wrong branch in the initial lifecycle card.
            stale = before.replace("UILabel (78.5 0; 24 x 25) text=on\n",
                                   "UILabel (78.5 0; 24 x 25) text=off\n", 1)
            self.assertNotEqual(stale, before)
            (output / "on.txt").write_text(stale)
            with self.assertRaises(external.JourneyFailure):
                external.verify_assertions(output, assertions)

    def test_pinned_multiline_version_reaches_the_build(self):
        manifest = external.load_manifest(MANIFEST)

        class BuildReached(Exception):
            pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for version, error in (("0.36.0", BuildReached), ("0.36.1", RuntimeError)):
                with (self.subTest(version=version),
                      patch.object(external.platform, "system", return_value="Linux"),
                      patch.object(external.platform, "machine", return_value="x86_64"),
                      patch.object(external, "verify_checkout", return_value=("source", 33)),
                      patch.object(external, "runtime_environment", return_value={}),
                      patch.object(external.overlay, "verify", return_value={}),
                      patch.object(external.subprocess, "check_output", side_effect=[
                          f"isim {version}\niOS versions: 17, 18 (default)\n",
                          "Swift 6.2.4: /opt/swift\n",
                      ]),
                      patch.object(external, "_execute", side_effect=BuildReached) as build):
                    with self.assertRaises(error) as failure:
                        external.run(manifest, root / "source", root / "runtime", root / version)
                    if error is BuildReached:
                        self.assertEqual(build.call_args.args[0][1], "build")
                    else:
                        self.assertIn("pinned build", str(failure.exception))
                        build.assert_not_called()

    def test_conditional_journey_requires_switch_state_from_the_switch_row(self):
        assertions = external.load_manifest(MANIFEST)["journeys"][0]["assertions"]
        archived = ROOT / "evidence/ViewLifecycle"
        before = (archived / "on.txt").read_text()
        after = (archived / "off.txt").read_text()
        switch = "_TtC7SwiftUI10_SUISwitch (310 0; 51 x 31) text=on"
        decorative = "UILabel (0 0; 361 x 31) text=Example _SUISwitch illustration text=on"
        self.assertEqual(before.count(switch), 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "off.txt").write_text(after)
            (path / "on.txt").write_text(before + decorative + "\n")
            external.verify_assertions(path, assertions)
            (path / "on.txt").write_text(before.replace(switch, decorative))
            with self.assertRaises(external.JourneyFailure):
                external.verify_assertions(path, assertions)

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

    def test_hidden_view_and_ancestor_cannot_satisfy_conditional_journey(self):
        assertions = external.load_manifest(MANIFEST)["journeys"][0]["assertions"]
        archived = ROOT / "evidence/ViewLifecycle"
        before = (archived / "on.txt").read_text()
        after = (archived / "off.txt").read_text()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "on.txt").write_text(before)
            (path / "off.txt").write_text(after)
            external.verify_assertions(path, assertions)
            for original, hidden in (
                ("_SUISwitch (310 0; 51 x 31) text=off",
                 "_SUISwitch (310 0; 51 x 31) hidden text=off"),
                ("_PassthroughView (16 16; 181 x 117)\n",
                 "_PassthroughView (16 16; 181 x 117) hidden\n"),
            ):
                with self.subTest(original=original):
                    self.assertEqual(after.count(original), 1)
                    (path / "off.txt").write_text(after.replace(original, hidden))
                    with self.assertRaises(external.JourneyFailure):
                        external.verify_assertions(path, assertions)

    def test_hidden_timers_cannot_satisfy_advancement(self):
        timers = ("  UILabel (0 0; 53 x 20) text=@State\n"
                  "  UILabel (112 0; 69 x 20) text=0:01 ago\n"
                  "  UILabel (0 0; 74 x 20) text=onAppear\n"
                  "  UILabel (112 0; 69 x 20) text=0:01 ago\n")
        root = "UIView (0 0; 181 x 117)"
        assertion = {"type": "timer_advanced", "before": "before.txt",
                     "after": "after.txt", "labels": ["@State", "onAppear"]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "before.txt").write_text(root + "\n" + timers)
            (path / "after.txt").write_text(root + " hidden\n" + timers.replace("0:01", "0:05"))
            with self.assertRaisesRegex(external.JourneyFailure, "Expected one timer"):
                external.verify_assertions(path, [assertion])

    def test_conditional_journey_rejects_conflicting_visible_states(self):
        assertions = external.load_manifest(MANIFEST)["journeys"][0]["assertions"]
        archived = ROOT / "evidence/ViewLifecycle"
        before = (archived / "on.txt").read_text()
        after = (archived / "off.txt").read_text()
        stale_views = {
            "switch": "  _TtC7SwiftUI10_SUISwitch (310 0; 51 x 31) text=on\n",
            "branch": ("  UILabel (78.5 0; 24 x 25) text=on\n"
                       "  _TtC7SwiftUI16_PassthroughView (0 41; 181 x 76)\n"
                       "    UILabel (0 0; 53 x 20) text=@State\n"),
            "duplicate": "  _TtC7SwiftUI10_SUISwitch (310 0; 51 x 31) text=off\n",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "on.txt").write_text(before)
            (path / "off.txt").write_text(after)
            external.verify_assertions(path, assertions)
            for name, stale in stale_views.items():
                with self.subTest(name=name):
                    (path / "off.txt").write_text(after + "UIWindow (0 0; 393 x 852)\n" + stale)
                    with self.assertRaises(external.JourneyFailure):
                        external.verify_assertions(path, assertions)
                    (path / "off.txt").write_text(after + "UIWindow (0 0; 393 x 852) hidden\n" + stale)
                    external.verify_assertions(path, assertions)

    def test_timer_assertion_requires_every_timer_to_advance(self):
        def dump(state, appear):
            return ("  UILabel (0 0; 53 x 20) text=@State\n"
                    f"  UILabel (112 0; 69 x 20) text=0:{state:02d} ago\n"
                    "  UILabel (0 0; 74 x 20) text=onAppear\n"
                    f"  UILabel (112 0; 69 x 20) text=0:{appear:02d} ago\n")

        assertion = {
            "type": "timer_advanced", "before": "before.txt", "after": "after.txt",
            "labels": ["@State", "onAppear"],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "before.txt").write_text(dump(1, 1))
            (path / "after.txt").write_text(dump(5, 5))
            result = external.verify_assertions(path, [assertion])
            self.assertEqual(result[0]["after_seconds"], {"@State": 5, "onAppear": 5})
            (path / "after.txt").write_text(dump(5, 1))
            with self.assertRaisesRegex(external.JourneyFailure, "did not advance"):
                external.verify_assertions(path, [assertion])

    def test_unrelated_clocks_cannot_substitute_for_lifecycle_timers(self):
        assertions = external.load_manifest(MANIFEST)["journeys"][1]["assertions"]
        captures = ROOT / "evidence/ViewLifecycle"
        before = (captures / "before-delay2.txt").read_text()
        after = (captures / "after-delay2.txt").read_text()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "before.txt").write_text(before)
            (path / "after.txt").write_text(after)
            with self.assertRaisesRegex(external.JourneyFailure, "did not advance"):
                external.verify_assertions(path, assertions)
            (path / "after.txt").write_text(after.replace("0:00 ago", "0:04 ago"))
            external.verify_assertions(path, assertions)
            # Substitute a trailing unrelated clock for the onAppear value.
            advanced = after.replace("0:00 ago", "0:04 ago", 1)
            substituted = advanced.replace("text=0:00 ago", "text=never", 1)
            substituted += "  UILabel (0 0; 72 x 20) text=0:04 ago\n"
            (path / "after.txt").write_text(substituted)
            with self.assertRaises(external.JourneyFailure):
                external.verify_assertions(path, assertions)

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
