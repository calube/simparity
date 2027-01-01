from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from simparity import collect, diagnose_indiehabits_create as diagnostic


class IndieHabitsCreateDiagnostic(unittest.TestCase):
    def test_navigation_responder_control_keeps_the_shared_xctest(self):
        with TemporaryDirectory() as scratch:
            normal = Path(scratch) / "normal"
            control = Path(scratch) / "control"
            baseline = diagnostic.prepare(normal)
            variant = diagnostic.prepare(control, suppress_later_resign=True)
            host = "CountertopUITests/CountertopUITests.swift"
            app = "Countertop/CountertopApp.swift"
            self.assertEqual(variant[host], baseline[host])
            self.assertNotEqual(variant[app], baseline[app])
            source = (control / app).read_text()
            self.assertIn("if scope == .navigation && responderControl.didResign", source)
            self.assertIn("if scope == .navigation && handled", source)
            self.assertIn("create.responder-skipped scope=navigation", source)
            self.assertIn("navigation.gesture(keyboardDismissal)", source)
            self.assertNotIn("responderControl", (normal / app).read_text())

    def test_touch_delivery_fixture_keeps_original_probe_and_test_bytes(self):
        with TemporaryDirectory() as tmp:
            stock, touch = (Path(tmp) / name for name in ("stock", "touch"))
            stock_hashes = diagnostic.prepare(stock)
            touch_hashes = diagnostic.prepare(touch, touch_delivery=True)
            app = "Countertop/CountertopApp.swift"
            test = "CountertopUITests/CountertopUITests.swift"
            self.assertEqual(stock_hashes[test], touch_hashes[test])
            self.assertNotEqual(stock_hashes[app], touch_hashes[app])
            self.assertIn(b"trailing: Button(\"Create\")", (stock / app).read_bytes())
            touch_app = (touch / app).read_bytes()
            self.assertIn(b"trailing: CreateTouchProbe(", touch_app)
            for phase in (b"began", b"ended", b"cancelled"):
                self.assertIn(b"create.touch." + phase + rb" scope=\(self.scope.rawValue, privacy: .public)",
                              touch_app)
            self.assertEqual((stock / test).read_bytes(), (touch / test).read_bytes())

    def test_touch_observation_distinguishes_cancelled_ended_and_missing(self):
        trace = (b"create.touch.began scope=navigation\n"
                 b"create.touch.ended scope=content\n"
                 b"create.touch.cancelled scope=navigation\n")
        self.assertEqual(diagnostic.touch_phases(trace, "navigation"), ["began", "cancelled"])
        self.assertEqual(diagnostic.touch_phases(trace.replace(b"cancelled", b"ended"), "navigation"),
                         ["began", "ended"])
        for incomplete in (
            b"create.touch.began scope=navigation\n",
            b"create.touch.cancelled scope=navigation\n",
            trace + b"create.touch.ended scope=navigation\n",
        ):
            with self.subTest(trace=incomplete), self.assertRaisesRegex(ValueError, "Incomplete Create touch delivery"):
                diagnostic.touch_phases(incomplete, "navigation")

    def test_window_relative_touch_geometry_is_only_in_the_uikit_fixture(self):
        with TemporaryDirectory() as temp:
            swiftui = Path(temp) / "swiftui"
            uikit = Path(temp) / "uikit"
            diagnostic.prepare(swiftui)
            diagnostic.prepare(uikit, touch_delivery=True)
            app = "Countertop/CountertopApp.swift"
            self.assertNotIn("create.touch.geometry", (swiftui / app).read_text())
            source = (uikit / app).read_text()
            self.assertIn("create.touch.geometry", source)
            self.assertLess(source.index("super.touchesBegan(touches, with: event)"),
                            source.index("create.touch.geometry"))
            self.assertIn("NSCoder.string(for: touch.location(in: window))", source)
            self.assertIn("NSCoder.string(for: convert(bounds, to: window))", source)
            self.assertIn("NSCoder.string(for: window.frame)", source)

    def test_workflow_collects_the_reduced_apple_probe_only_on_the_draft(self):
        workflow = (collect.ROOT / ".github/workflows/compatibility.yml").read_text()
        _, header, remainder = workflow.partition("\n  indiehabits-reduced-apple:\n")
        self.assertTrue(header, "The reduced fixture needs its own Apple collection")
        job, _, _ = remainder.partition("\n  indiehabits-linux-journeys:\n")
        for condition in (
            "github.event_name == 'pull_request'",
            "github.event.pull_request.head.repo.full_name == github.repository",
            "github.head_ref == 'codex/simparity-indiehabits-native-smoke'",
            "github.event.pull_request.draft",
        ):
            self.assertIn(condition, job)
        self.assertIn("runs-on: macos-15-intel", job)
        self.assertIn("DEVELOPER_DIR: /Applications/Xcode_16.4.app/Contents/Developer", job)
        self.assertIn("python3 -m simparity.diagnose_indiehabits_create", job)
        self.assertIn("if: always()", job)
        self.assertIn("fail-fast: false", job)
        self.assertIn("max-parallel: 1", job)
        self.assertIn("trial: [1, 2, 3]", job)
        self.assertIn('--trial "$TRIAL"', job)
        self.assertIn("name: indiehabits-reduced-apple-${{ matrix.trial }}", job)
        self.assertIn('--touch-delivery --trial "$TRIAL"', job)
        self.assertIn("name: indiehabits-touch-delivery-apple-${{ matrix.trial }}", job)
        self.assertIn('--suppress-later-resign --trial "$TRIAL"', job)
        self.assertIn("name: indiehabits-responder-control-apple-${{ matrix.trial }}", job)
        self.assertEqual(job.count("if: always()"), 3)
        self.assertNotIn("\n  indiehabits-touch-delivery-apple:\n", workflow)
        comparison = workflow.split("\n  compare-indiehabits:\n", 1)[1]
        self.assertNotIn("indiehabits-reduced-apple", comparison)
        self.assertNotIn("indiehabits-touch-delivery-apple", comparison)
        self.assertNotIn("indiehabits-responder-control-apple", comparison)

    def test_replay_distinguishes_create_assertion_from_setup_failure(self):
        control, navigation, simultaneous = diagnostic.METHODS
        results = {control: "pass", navigation: "fail", simultaneous: "pass"}
        diagnostic.validate(results, {navigation: ["Test.swift:42: " + diagnostic.ASSERTION]})
        for invalid in (
            {navigation: ["Test.swift:20: keyboard did not appear"]},
            {navigation: ['Test.swift:47: failed: caught error: "titleUnavailable"']},
            {},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                diagnostic.validate(results, invalid)
        with self.assertRaises(ValueError):
            diagnostic.validate({control: "pass", navigation: "skip", simultaneous: "pass"}, {})
        with self.assertRaisesRegex(ValueError, "Incomplete Create diagnostic inventory"):
            diagnostic.validate({control: "pass", navigation: "pass"}, {})

    def test_reduced_create_attaches_the_readback_before_keyboard_preview(self):
        source = (diagnostic.FIXTURES / "CreateGestureUITests.swift").read_text()
        check = source.index("guard enteredTitle == title else {")
        preview = source.index("guard keyboard.exists, preview.exists")
        self.assertLess(check, preview)
        self.assertIn('XCTAttachment(string: enteredTitle ?? "<unavailable>")', source[check:preview])
        self.assertIn("throw SetupError.titleUnavailable", source[check:preview])

    def test_uses_disposable_source_and_keeps_evidence_outside_the_scored_loader(self):
        original = collect.ROOT / "Countertop/Countertop/CountertopApp.swift"
        scored = original.read_bytes()
        control, navigation, simultaneous = diagnostic.METHODS
        responder_markers = None

        def collect_sample(project, output, device, major, *, only_testing, capture_counter_trace):
            self.assertEqual((device, major), ("iPhone 15", 18))
            self.assertEqual(only_testing, diagnostic.SELECTORS)
            self.assertIn(
                "CountertopUITests/CreateGestureUITests/testCreateWithSimultaneousNavigationGesture",
                only_testing,
            )
            self.assertTrue(capture_counter_trace)
            source = (project / "Countertop/CountertopApp.swift").read_bytes()
            if responder_markers is None:
                self.assertEqual(source, (diagnostic.FIXTURES / "CreateGestureApp.swift").read_bytes())
            else:
                self.assertIn(b"CreateResponderControl", source)
            output.mkdir()
            collect.write(output / "apple.json", {
                "udid": str(uuid4()), "device": device, "runtime_version": "18.6", "runtime_build": "22G86",
                "xcode_version": "16.4", "xcode_build": "16F6", "architecture": "x86_64",
                "failure_messages": {},
            })
            for path in ("tests.json", "xcodebuild.log"):
                (output / path).write_text("fixture")
            (output / "counter-trace.log").write_text(
                "create.dismiss scope=content\ncreate.action scope=content\n"
                "create.dismiss scope=navigation\ncreate.action scope=navigation\n"
                "create.dismiss scope=simultaneous\ncreate.action scope=simultaneous\n"
                + (responder_markers or ""))
            if responder_markers is not None:
                bundle = output / "Countertop.xcresult"
                bundle.mkdir()
                with closing(sqlite3.connect(bundle / "database.sqlite3")) as db:
                    db.executescript("""
                        CREATE TABLE TestCases (identifier TEXT);
                        CREATE TABLE TestCaseRuns (testCase_fk INTEGER);
                        CREATE TABLE Activities (
                            title TEXT, startTime REAL, finishTime REAL, testCaseRun_fk INTEGER
                        );
                        INSERT INTO TestCases VALUES ('CreateGestureUITests/testCreateWithNavigationGesture()');
                        INSERT INTO TestCaseRuns VALUES (1);
                        INSERT INTO Activities VALUES
                          ('Tap Target Application Countertop', 10, 11, 1),
                          ('Press "Create" Button for 0.1 seconds', 20, 21, 1);
                    """)
            return {control: "pass", navigation: "pass", simultaneous: "pass"}

        with TemporaryDirectory() as tmp, patch.object(diagnostic.platform, "system", return_value="Darwin"), \
                patch.object(diagnostic.platform, "machine", return_value="x86_64"), \
                patch.object(diagnostic.apple, "run", side_effect=collect_sample), \
                patch.object(diagnostic.reference, "verify_xcresult", side_effect=lambda _: str(uuid4())):
            output = Path(tmp) / "evidence"
            report = diagnostic.run(output)
            self.assertEqual(set(report["samples"]), {"1", "2", "3"})
            self.assertTrue(report["complete"])
            self.assertEqual(report["samples"]["1"]["gestures"]["simultaneous"],
                             {"dismissals": 1, "create_actions": 1})
            self.assertFalse(report["paired"])
            self.assertEqual(collect.read(output / "diagnostic.json"), report)
            with self.assertRaises(FileNotFoundError):
                collect.load(output, "apple")

            single = Path(tmp) / "single"
            split = diagnostic.run(single, trial=3)
            self.assertEqual(split["kind"], "indiehabits-create-gesture-trial")
            self.assertTrue(split["complete"])
            self.assertFalse(split["paired"])
            self.assertEqual(set(split["samples"]), {"3"})
            self.assertEqual(split["fixture"], report["fixture"])
            self.assertEqual(split["samples"]["3"]["results"], report["samples"]["3"]["results"])
            self.assertEqual(sorted(p.name for p in single.iterdir()), ["3", "diagnostic.json"])

            responder_markers = "2001-01-01 00:00:10.500 Df Countertop create.responder-armed scope=navigation\n"
            unexercised = Path(tmp) / "unexercised"
            with self.assertRaisesRegex(ValueError, "Expected one skipped navigation responder call"):
                diagnostic.run(unexercised, trial=1, suppress_later_resign=True)
            self.assertFalse(collect.read(unexercised / "diagnostic.json")["complete"])
            self.assertTrue((unexercised / "1/counter-trace.log").is_file())

            arm_marker = responder_markers
            responder_markers += "2001-01-01 00:00:10.750 Df Countertop create.responder-skipped scope=navigation\n"
            misplaced = Path(tmp) / "misplaced"
            with self.assertRaisesRegex(ValueError, "outside its native XCTest activity"):
                diagnostic.run(misplaced, trial=1, suppress_later_resign=True)
            self.assertFalse(collect.read(misplaced / "diagnostic.json")["complete"])
            self.assertTrue((misplaced / "1/counter-trace.log").is_file())

            responder_markers = arm_marker + (
                "2001-01-01 00:00:20.500 Df Countertop create.responder-skipped scope=navigation\n"
            )
            treated = diagnostic.run(Path(tmp) / "treated", trial=1, suppress_later_resign=True)
            self.assertEqual(treated["kind"], "indiehabits-create-responder-control")
            self.assertFalse(treated["paired"])
            self.assertTrue(treated["complete"])
            self.assertEqual(treated["samples"]["1"]["gestures"]["navigation"]["resign_skipped"], 1)
        self.assertEqual(original.read_bytes(), scored)

    def test_single_trial_timeout_leaves_incomplete_receipt(self):
        failure = RuntimeError("XCTest collection timed out")
        failure.__cause__ = subprocess.TimeoutExpired("xcodebuild", 900)
        with TemporaryDirectory() as tmp, patch.object(diagnostic.platform, "system", return_value="Darwin"), \
                patch.object(diagnostic.platform, "machine", return_value="x86_64"), \
                patch.object(diagnostic.apple, "run", side_effect=failure) as collect_sample:
            output = Path(tmp) / "evidence"
            with patch.object(diagnostic.sys, "argv",
                              ["diagnostic", "--out", str(output), "--trial", "2"]):
                self.assertEqual(diagnostic.main(), 2)
            collect_sample.assert_called_once()
            self.assertEqual(collect_sample.call_args.args[1], output / "2")
            receipt = collect.read(output / "diagnostic.json")
            self.assertEqual(receipt["kind"], "indiehabits-create-gesture-trial")
            self.assertEqual(receipt["trial"], 2)
            self.assertEqual(receipt["samples"], {})
            self.assertFalse(receipt["complete"])
