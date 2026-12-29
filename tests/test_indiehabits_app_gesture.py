from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import collect, external, indiehabits_apple as reference, overlay


FORM = Path("HabitTracker/views/AddHabitView.swift")
STOCK = b"        .gesture(TapGesture().onEnded{\n"
CANDIDATE = b"        .simultaneousGesture(TapGesture().onEnded{\n"


class IndieHabitsAppGestureTests(unittest.TestCase):
    def test_diagnostic_keeps_source_fixed_and_retains_later_trials(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout, output = root / "source", root / "out"
            path = checkout / FORM
            path.parent.mkdir(parents=True)
            path.write_bytes(STOCK)
            info = checkout / "HabitTracker/views/Unchanged.swift"
            info.write_text("let untouched = true\n")
            profile = {"architecture": "x86_64", "sdk_version": "18.5", "xcode_version": "16.4",
                       "xcode_build": "16F6"}
            targets = []
            identity = external.source_inventory(checkout, "build")

            def build(source, work, sdk, arch, build_log):
                self.assertNotEqual(source, checkout)
                self.assertEqual((source / FORM).read_bytes(), CANDIDATE)
                self.assertEqual((source / info.relative_to(checkout)).read_bytes(), info.read_bytes())
                self.assertEqual((sdk, arch), ("/tmp/SDK", "x86_64"))
                build_log.write_text("** BUILD SUCCEEDED **\n")
                product = work / "HabitTracker.app"
                product.mkdir()
                (product / "HabitTracker").write_bytes(b"native fixture")
                return "built", 0, [], product

            def collect_trial(product, output, work, trial):
                targets.append(trial)
                self.assertEqual(product.name, "HabitTracker.app")
                self.assertEqual(work.name, f"trial-{trial}")
                output.mkdir()
                if trial == 2:
                    raise RuntimeError("simulator install timed out")
                receipt = {"trial": trial, "journeys": {"save": {"result": "pass"},
                                                       "completion": {"result": "pass"}}}
                collect.write(output / "result.json", receipt)
                return receipt

            with (patch.object(reference, "_reference_environment", return_value=("/tmp/SDK", profile), create=True),
                  patch.object(reference, "_build_product", side_effect=build, create=True),
                  patch.object(reference.external, "verify_checkout", return_value=identity),
                  patch.object(reference.indiehabits_journeys_apple, "run", side_effect=collect_trial)):
                report = reference.run_gesture_diagnostic(checkout, output)

            self.assertEqual(targets, [1, 2, 3])
            self.assertEqual(report["kind"], "indiehabits-app-gesture-diagnostic")
            self.assertEqual(report["changed_source"], FORM.as_posix())
            self.assertFalse(report["paired"])
            self.assertFalse(report["complete"])
            self.assertEqual(report["samples"]["2"], {"status": "incomplete"})
            self.assertEqual(report["samples"]["3"]["receipt_sha256"], overlay.sha(output / "3/result.json"))
            self.assertEqual(collect.read(output / "diagnostic.json"), report)
            self.assertFalse((output / "result.json").exists())
            self.assertEqual(path.read_bytes(), STOCK)
            self.assertEqual(external.source_inventory(checkout, "build"), identity)

    def test_diagnostic_rejects_ambiguous_replacement_before_build(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout, output = root / "source", root / "out"
            form = checkout / FORM
            form.parent.mkdir(parents=True)
            form.write_bytes(STOCK + STOCK)
            identity = external.source_inventory(checkout, "build")
            with (patch.object(reference, "_reference_environment", create=True),
                  patch.object(reference, "_build_product", create=True) as build,
                  patch.object(reference.external, "verify_checkout", return_value=identity)):
                with self.assertRaisesRegex(RuntimeError, "exactly one"):
                    reference.run_gesture_diagnostic(checkout, output)
            build.assert_not_called()
            self.assertEqual(form.read_bytes(), STOCK + STOCK)
