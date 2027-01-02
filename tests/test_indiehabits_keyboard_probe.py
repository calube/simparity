from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import collect, indiehabits_apple as app, indiehabits_journeys_apple as journeys


class IndieHabitsKeyboardProbeTests(unittest.TestCase):
    def test_probe_requires_a_visible_keyboard_and_changes_only_the_preview_path(self):
        fixed = journeys.FIXTURE.read_bytes()
        control = journeys._keyboard_probe(fixed, "control")
        treatment = journeys._keyboard_probe(fixed, "visible")
        anchor = b"            if let keyboardTop"
        press = b'            try onlyVisible(app.buttons.matching(identifier: "Create"),'
        condition = b"            guard keyboardTop != nil else {"
        for modified in (control, treatment):
            self.assertIn(condition, modified)
            self.assertIn(b'"diagnostic-indiehabits-keyboard-at-create"', modified)
            select = modified.index(b'let createButton = try onlyVisible(app.buttons')
            snapshot = modified.index(b'let atCreate = app.debugDescription')
            guard = modified.index(b'guard visibleAtCreate == skipKeyboardPreview')
            trigger = modified.index(b'createButton.press(forDuration: 0.12)')
            self.assertLess(select, snapshot)
            self.assertLess(snapshot, guard)
            self.assertLess(guard, trigger)
            self.assertEqual(modified[modified.index(b'        } catch {', trigger):],
                             fixed[fixed.index(b'        } catch {', fixed.index(press)):])
            self.assertEqual(modified[:fixed.index(anchor)], fixed[:fixed.index(anchor)])
        self.assertIn(b"if let keyboardTop, !skipKeyboardPreview", control)
        self.assertEqual(treatment, control.replace(b"let skipKeyboardPreview = false",
                                                   b"let skipKeyboardPreview = true", 1))
        self.assertEqual(journeys.FIXTURE.read_bytes(), fixed)
        with self.assertRaisesRegex(RuntimeError, "keyboard preview"):
            journeys._keyboard_probe(fixed + fixed, "visible")

    def test_observation_must_belong_to_this_trial_and_test(self):
        with TemporaryDirectory() as scratch:
            folder = Path(scratch)
            snapshot = folder / "keyboard.txt"
            snapshot.write_text("keyboard snapshot")
            device = "C70B5296-E319-4CDF-B9D8-08520B97E0B4"
            item = {"suggestedHumanReadableName": "diagnostic-indiehabits-keyboard-at-create_0.txt",
                    "exportedFileName": snapshot.name, "deviceId": device}
            identifier = f"{journeys.SUITE}/{journeys.METHODS['completion']}()"
            test = {"testIdentifier": identifier, "attachments": [item]}
            collect.write(folder / "manifest.json", [test])
            self.assertEqual(journeys._keyboard_observation(folder, device), snapshot)
            with self.assertRaisesRegex(RuntimeError, "identity"):
                journeys._keyboard_observation(folder, "wrong-device")
            test["attachments"].append(item)
            collect.write(folder / "manifest.json", [test])
            with self.assertRaisesRegex(RuntimeError, "Expected one"):
                journeys._keyboard_observation(folder, device)

    def test_both_arms_reuse_one_unchanged_build_and_retain_incomplete_trials(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            checkout = root / "source"
            checkout.mkdir()
            output = root / "out"
            identity = (app.PIN["source_sha256"], app.PIN["source_file_count"])
            profile = {"architecture": "x86_64", "sdk_version": "18.5"}
            planned = []

            def build(source, work, sdk, arch, log):
                self.assertEqual(source, checkout)
                self.assertEqual((sdk, arch), ("/sdk", "x86_64"))
                product = work / "HabitTracker.app"
                product.mkdir()
                (product / app.TARGET).write_bytes(b"same executable")
                log.write_text("** BUILD SUCCEEDED **\n")
                return "built", 0, [], product

            def collect_trial(product, folder, work, trial, *, keyboard_probe):
                planned.append((trial, keyboard_probe))
                self.assertEqual((product / app.TARGET).read_bytes(), b"same executable")
                self.assertTrue(work.is_dir())
                folder.mkdir(parents=True)
                if (trial, keyboard_probe) == (1, "control"):
                    (folder / "partial.log").write_text("no persistence verdict")
                    raise RuntimeError("native assertion was not reached")
                collect.write(folder / "result.json", {"trial": trial, "diagnostic": keyboard_probe})

            with (patch.object(app.external, "verify_checkout", return_value=identity) as pin,
                  patch.object(app, "_reference_environment", return_value=("/sdk", profile)),
                  patch.object(app, "_build_product", side_effect=build) as compile_app,
                  patch.object(journeys, "run", side_effect=collect_trial)):
                report = app.run_keyboard_preview_diagnostic(checkout, output)
            compile_app.assert_called_once()
            self.assertEqual(pin.call_count, 3)
            self.assertEqual(planned, [(1, "control"), (1, "visible"), (2, "visible"),
                                       (2, "control"), (3, "control"), (3, "visible")])
            self.assertFalse(report["paired"])
            self.assertFalse(report["complete"])
            self.assertEqual(report["samples"]["1"]["control"], {"status": "incomplete"})
            self.assertEqual(report["samples"]["3"]["visible"]["status"], "collected")
            self.assertTrue((output / "1/control/partial.log").is_file())
