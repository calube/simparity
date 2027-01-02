from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simparity import collect, external, indiehabits_apple as reference, overlay


FORM = Path("HabitTracker/views/AddHabitView.swift")
STOCK = b"        .gesture(TapGesture().onEnded{\n"
CANDIDATE = b"        .simultaneousGesture(TapGesture().onEnded{\n"


class IndieHabitsAppGestureTests(unittest.TestCase):
    def test_create_trace_keeps_the_original_gesture_and_operation_order(self):
        form = (b'import SwiftUI\n'
                b'                trailing: Button(isEditing ? "Done" : "Create") {\n'
                b'                    onAdd()\n                    dismiss()\n'
                + STOCK + b'            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)\n')
        preferences = (b'import Foundation\n'
                       b'        if let data = data(forKey: UserDefaults.habitsKey) {\n'
                       b'            set(encodedData, forKey: UserDefaults.habitsKey)\n')
        traced_form, traced_preferences = reference._trace_create(form, preferences)
        self.assertIn(STOCK, traced_form)
        self.assertNotIn(CANDIDATE, traced_form)
        for original, traced in ((form, traced_form), (preferences, traced_preferences)):
            without_logs = b"".join(line for line in traced.splitlines(keepends=True)
                                    if b"import OSLog" not in line and b"Logger(subsystem:" not in line)
            self.assertEqual(without_logs.replace(b"let dismissalHandled = ", b"", 1), original)
        self.assertLess(traced_form.index(b'"create.action"'), traced_form.index(b'onAdd()'))
        self.assertLess(traced_form.index(b'onAdd()'), traced_form.index(b'"create.on-add-returned"'))
        before = traced_form.index(b'"create.keyboard-dismiss"')
        dispatch = traced_form.index(b'let dismissalHandled = UIApplication.shared.sendAction(')
        after = traced_form.index(br'create.responder-action-handled=\(dismissalHandled, privacy: .public)')
        self.assertLess(before, dispatch)
        self.assertLess(dispatch, after)
        self.assertEqual(traced_form.count(b'UIApplication.shared.sendAction('), 1)
        write = traced_preferences.index(b'set(encodedData, forKey: UserDefaults.habitsKey)')
        self.assertLess(traced_preferences.index(b'"create.preferences-set"'), write)
        self.assertLess(write, traced_preferences.index(b'"create.preferences-set-returned"'))
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            reference._trace_create(form, preferences + preferences)

    def test_simultaneous_create_trace_changes_only_the_parent_gesture(self):
        form = (b"import SwiftUI\n"
                b"                    onAdd()\n                    dismiss()\n"
                + STOCK
                + b"            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), "
                  b"to: nil, from: nil, for: nil)\n")
        prefs = (b"import Foundation\n"
                 b"        if let data = data(forKey: UserDefaults.habitsKey) {\n"
                 b"            set(encodedData, forKey: UserDefaults.habitsKey)\n")
        fixed_form, fixed_prefs = reference._trace_create(form, prefs)
        test_form, test_prefs = reference._trace_create(form, prefs, simultaneous=True)
        self.assertEqual(test_form, fixed_form.replace(STOCK, CANDIDATE, 1))
        self.assertEqual(test_prefs, fixed_prefs)

    def test_title_focus_trace_observes_only_title_editing_without_changing_the_field(self):
        field = (b'                TextField(isEditing ? habit.title : '
                 b'"What do you want to get better at?", text: $habit.title)\n')
        form = b"import SwiftUI\nimport OSLog\n" + field + b"                    .padding()\n" + STOCK
        traced = reference._trace_title_focus(form)
        start = traced.index(b"                    .onReceive(")
        end = traced.index(b"                    .padding()")
        observers = traced[start:end]
        self.assertIn(b"UITextField.textDidBeginEditingNotification", observers)
        self.assertIn(b"UITextField.textDidEndEditingNotification", observers)
        self.assertIn(b"create.title-focus-began", observers)
        self.assertIn(b"create.title-focus-ended", observers)
        self.assertEqual(observers.count(b'field.placeholder == "What do you want to get better at?"'), 2)
        self.assertNotIn(b"becomeFirstResponder", observers)
        self.assertEqual((traced[:start] + traced[end:]).replace(b"import UIKit\n", b""), form)
        with self.assertRaisesRegex(RuntimeError, "exactly one title field"):
            reference._trace_title_focus(form + field)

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

            def collect_trial(product, output, work, trial, *, trace_create):
                targets.append(trial)
                self.assertFalse(trace_create)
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
