from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import collect, indiehabits_apple as app, indiehabits_journeys_apple as journeys


class IndieHabitsCreateActivationTests(unittest.TestCase):
    def test_probe_preserves_preview_dismissal_and_changes_only_create_activation(self):
        fixed = journeys.FIXTURE.read_bytes()
        press = journeys._create_activation_probe(fixed, "press")
        tap = journeys._create_activation_probe(fixed, "tap")
        fixed_press = b'            }\n            try onlyVisible(app.buttons.matching(identifier: "Create"),'
        observation = b'"diagnostic-indiehabits-keyboard-at-create"'
        keyboard_hidden = b"guard try Self.onscreenKeyboardTop(in: atCreate, within: app.frame) == nil"
        end = b'            let createButton = try onlyVisible(app.buttons'
        for modified, activation in ((press, b"press(forDuration: 0.12)"), (tap, b"tap()")):
            readback = modified.index(observation)
            guard = modified.index(keyboard_hidden)
            trigger = modified.index(b"createButton." + activation)
            self.assertLess(modified.index(end), readback)
            self.assertLess(readback, guard)
            self.assertLess(guard, trigger)
            self.assertEqual(modified[:fixed.index(fixed_press)], fixed[:fixed.index(fixed_press)])
            self.assertIn(b'} else {\n                throw ObservationError.invalid("The keyboard was not visible before preview")',
                          modified[fixed.index(fixed_press):modified.index(end)])
            self.assertEqual(modified[modified.index(b"        } catch {", trigger):],
                             fixed[fixed.index(b"        } catch {", fixed.index(fixed_press)):])
        self.assertEqual(tap, press.replace(b"createButton.press(forDuration: 0.12)", b"createButton.tap()"))
        with self.assertRaisesRegex(RuntimeError, "Create activation"):
            journeys._create_activation_probe(fixed + fixed, "tap")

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

            def collect_trial(product, folder, work, trial, *, create_activation):
                planned.append((trial, create_activation))
                self.assertEqual((product / app.TARGET).read_bytes(), b"same executable")
                self.assertTrue(work.is_dir())
                folder.mkdir(parents=True)
                if (trial, create_activation) == (1, "press"):
                    (folder / "partial.log").write_text("no persistence verdict")
                    raise RuntimeError("native assertion was not reached")
                collect.write(folder / "result.json", {"trial": trial, "diagnostic": create_activation})

            with (patch.object(app.external, "verify_checkout", return_value=identity) as pin,
                  patch.object(app, "_reference_environment", return_value=("/sdk", profile)),
                  patch.object(app, "_build_product", side_effect=build) as compile_app,
                  patch.object(journeys, "run", side_effect=collect_trial)):
                report = app.run_create_activation_diagnostic(checkout, output)
            compile_app.assert_called_once()
            self.assertEqual(pin.call_count, 3)
            self.assertEqual(planned, [(1, "press"), (1, "tap"), (2, "tap"),
                                       (2, "press"), (3, "press"), (3, "tap")])
            self.assertFalse(report["paired"])
            self.assertFalse(report["complete"])
            self.assertEqual(report["samples"]["1"]["press"], {"status": "incomplete"})
            self.assertEqual(report["samples"]["3"]["tap"]["status"], "collected")
            self.assertTrue((output / "1/press/partial.log").is_file())
