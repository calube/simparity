from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from simparity import collect, diagnose_indiehabits_create_linux as candidate


class CreateGestureLinuxReplayTests(unittest.TestCase):
    def report(self, folder, failure=None, *, action_count=1, method="testCreateWithNavigationGesture", scope="navigation"):
        count = str(int(failure is not None))
        attrs = {"tests": "1", "failures": count, "skipped": "0"}
        root = ET.Element("testsuites", {"name": "CountertopUITests.xctest", **attrs})
        group = ET.SubElement(root, "testsuite", {"name": "CreateGestureUITests", **attrs})
        case = ET.SubElement(group, "testcase", {
            "classname": "CountertopUITests.CreateGestureUITests",
            "name": method,
        })
        if failure is not None:
            ET.SubElement(case, "failure", {"message": failure})
        ET.ElementTree(root).write(folder / "xctest.xml")
        case = f"Test Case '-[CountertopUITests.CreateGestureUITests {method}]'"
        verdict = "failed" if failure is not None else "passed"
        (folder / "xctest.log").write_text(
            f"{case} started.\ncreate.dismiss scope={scope}\n"
            + f"create.action scope={scope}\n" * action_count
            + f"{case} {verdict} (1.0 seconds).\n"
        )

    def test_replay_distinguishes_button_miss_from_incomplete_collection(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            method = "testCreateWithNavigationGesture"
            self.report(folder)
            self.assertEqual(candidate.replay(folder, method, "navigation", 0),
                             {"result": "pass", "dismissals": 1, "create_actions": 1})
            self.report(folder, "XCTAssertTrue failed - create.navigationButton", action_count=0)
            self.assertEqual(candidate.replay(folder, method, "navigation", 1),
                             {"result": "fail", "dismissals": 1, "create_actions": 0})
            self.report(folder, "failed: caught error: previewUnavailable", action_count=0)
            with self.assertRaisesRegex(ValueError, "button assertion"):
                candidate.replay(folder, method, "navigation", 1)
            self.report(folder, action_count=2)
            with self.assertRaisesRegex(ValueError, "trace"):
                candidate.replay(folder, method, "navigation", 0)
            with self.assertRaisesRegex(ValueError, "inventory"):
                candidate.replay(folder, "testCreateWithContentGesture", "content", 0)

    def test_rejects_callback_outside_the_selected_test(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            method = "testCreateWithNavigationGesture"
            self.report(folder)
            log = folder / "xctest.log"
            action = "create.action scope=navigation\n"
            log.write_text(action + log.read_text().replace(action, ""))
            with self.assertRaisesRegex(ValueError, "outside the named XCTest"):
                candidate.replay(folder, method, "navigation", 0)

    def test_routing_replays_the_create_press_after_keyboard_dismissal(self):
        prefix = "2026-12-30 18:13:07.063 Countertop[8304:bb2400] "
        case = "Test Case '-[CountertopUITests.CreateGestureUITests testCreateWithNavigationGesture]'"
        begin = "simparity.touch begin x=347.7 y=97.2 hit=UIButton control=UIButton"
        excluded = "simparity.touch excluded view=UIView tap=UITapGestureRecognizer above_control=1"
        admitted = "simparity.touch admitted view=UIView tap=UITapGestureRecognizer above_control=1"
        end = "simparity.touch end admitted_recognizers=1"
        dismiss = "[org.simparity.tap-diagnostic:create] create.dismiss scope=navigation"
        create = "[org.simparity.tap-diagnostic:create] create.action scope=navigation"

        shown = "isim: keyboard shown (English (US))"
        hidden = "isim: keyboard hidden"

        def render(after_dismissal, *, during_focus=(), before_press=(dismiss, hidden)):
            return f"{case} started.\n" + "".join(prefix + item + "\n" for item in (
                shown, *during_focus, begin, admitted, end, *before_press, *after_dismissal, create
            )) + f"{case} passed (1.0 seconds).\n"

        self.assertEqual(candidate.replay_routing(render([begin, excluded, end]), "navigation"), {
            "hit": "UIButton", "control": "UIButton", "point": [347.7, 97.2],
            "admitted": [], "excluded": [{"view": "UIView", "tap": "UITapGestureRecognizer", "above_control": True}],
            "admitted_recognizers": 1,
        })
        simultaneous = render([begin, admitted, end, dismiss],
                              during_focus=(dismiss, hidden, shown)).replace("scope=navigation", "scope=simultaneous")
        routed = candidate.replay_routing(simultaneous, "simultaneous")
        self.assertEqual(routed["excluded"], [])
        self.assertEqual(routed["admitted"], [{"view": "UIView", "tap": "UITapGestureRecognizer", "above_control": True}])
        overridden = admitted.replace("admitted", "overridden", 1)
        route = candidate.replay_routing(render([begin, overridden, admitted, end, dismiss]), "navigation")
        self.assertEqual(route["overridden"], route["admitted"])
        delivered = "simparity.delivery notifications=1 cancels=0 cancelled=0 view_ended=1"
        route = candidate.replay_routing(render([begin, overridden, admitted, end, dismiss, delivered]), "navigation")
        self.assertEqual(route["delivery"], {"notifications": 1, "cancels": False, "cancelled": False, "view_ended": True})
        cancelled = "simparity.delivery notifications=1 cancels=1 cancelled=1 view_ended=0"
        route = candidate.replay_routing(render([begin, overridden, admitted, end, dismiss, cancelled]), "navigation")
        self.assertEqual(route["delivery"], {"notifications": 1, "cancels": True, "cancelled": True, "view_ended": False})
        forced = cancelled + " forced=1"
        forced_log = render([begin, overridden, admitted, end, dismiss, forced])
        route = candidate.replay_routing(forced_log, "navigation")
        self.assertEqual(route["delivery"], {
            "notifications": 1, "cancels": True, "cancelled": True, "view_ended": False, "forced": True,
        })
        with self.assertRaisesRegex(ValueError, "delivery trace"):
            candidate.replay_routing(forced_log.replace("cancels=1", "cancels=0"), "navigation")
        for invalid in ([delivered, begin, admitted, end], [begin, admitted, end, delivered, delivered],
                        [begin, admitted, end, delivered.replace("cancelled=0", "cancelled=1")]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "delivery trace"):
                candidate.replay_routing(render(invalid), "navigation")
        with self.assertRaisesRegex(ValueError, "delivery trace"):
            candidate.replay_routing(render([begin, admitted, end, delivered]).replace(
                prefix + delivered, prefix.replace("8304", "8305") + delivered), "navigation")
        for before_press in ((dismiss,), (hidden,), (dismiss, hidden, shown)):
            with self.subTest(before_press=before_press), self.assertRaisesRegex(ValueError, "routing trace"):
                candidate.replay_routing(render([begin, excluded, end], before_press=before_press), "navigation")
        for invalid in ([begin, excluded], [begin, excluded, end, begin, end], [begin, excluded, end.replace("=1", "=0") + "\n" + end]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "routing trace"):
                candidate.replay_routing(render(invalid), "navigation")
        for marker in (shown, hidden, excluded, create):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "routing trace"):
                candidate.replay_routing(render([begin, excluded, end]).replace(
                    prefix + marker, prefix.replace("8304", "8305") + marker), "navigation")

    def test_admission_experiment_requires_the_expected_target_and_controls(self):
        recognizer = {"view": "SwiftUI._SUIGestureView", "tap": "UITapGestureRecognizer", "above_control": True}
        route = {"hit": "SwiftUI._SUIControl", "control": "SwiftUI._SUIControl", "point": [350.5, 91.0],
                 "admitted": [recognizer], "excluded": [], "overridden": [recognizer]}
        candidate.validate_admission(route, "navigation")
        candidate.validate_admission(dict(route, overridden=[]), "simultaneous")
        candidate.validate_admission(dict(route, admitted=[], overridden=[]), "content")
        for scope, changes in (("navigation", {"overridden": []}), ("navigation", {"admitted": []}),
                               ("navigation", {"point": [196.5, 304.5]}), ("navigation", {"control": "none"}),
                               ("navigation", {"excluded": [recognizer]}), ("simultaneous", {}),
                               ("content", {"overridden": []})):
            with self.subTest(scope=scope, changes=changes), self.assertRaisesRegex(ValueError, "admission"):
                candidate.validate_admission(dict(route, **changes), scope)

    def test_cancellation_experiment_requires_proof_of_the_assigned_arm(self):
        for scope in ("content", "navigation", "simultaneous"):
            expected = scope == "navigation"
            with self.subTest(scope=scope):
                candidate.validate_cancellation({"cancels": expected, "forced": expected}, scope)
                for delivery in ({}, {"cancels": expected}, {"cancels": expected, "forced": not expected}):
                    with self.assertRaisesRegex(ValueError, "cancellation assignment"):
                        candidate.validate_cancellation(delivery, scope)

    def test_incomplete_read_keeps_add_evidence_without_scoring_it(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            log = folder / "xctest.log"
            method = "testCreateWithNavigationGesture"
            case = f"Test Case '-[CountertopUITests.CreateGestureUITests {method}]'"
            marker = "create.setup field_exists=true field_hittable=false\n"
            action = "Countertop [org.simparity.tap-diagnostic:create] create.add\n"
            start, finish = f"{case} started.\n", f"{case} failed (1.0 seconds).\n"
            log.write_text(start + action + marker + finish)
            self.assertEqual(candidate.incomplete(folder, method), {
                "result": "incomplete", "add": {"actions": 1, "field_exists": True, "field_hittable": False},
            })
            log.write_text(start + marker + action + finish)
            self.assertEqual(candidate.incomplete(folder, method)["add"]["actions"], 0)
            for lines in (action + start + marker + finish, start + finish + marker, start + marker * 2 + finish):
                with self.subTest(lines=lines):
                    log.write_text(lines)
                    self.assertEqual(candidate.incomplete(folder, method), {"result": "incomplete"})
            log.unlink()
            self.assertEqual(candidate.incomplete(folder, method), {"result": "incomplete"})

    def test_runs_only_fixed_cases_in_fresh_containers_and_preserves_incomplete_arm(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "runtime"
            runtime.mkdir()
            (root / "build.json").write_text("{}")
            output = root / "evidence"
            builds, runs, states = [], [], set()

            def fake_run(command, folder, environment, log, timeout):
                if command[1] == "build":
                    self.assertEqual(timeout, 180)
                    target = command[command.index("-target") + 1]
                    suffix = ".app" if target == "Countertop" else ".xctest"
                    (Path(command[-1]) / (target + suffix)).mkdir(parents=True)
                    builds.append(target)
                    return 0
                self.assertEqual(timeout, 140)
                name = environment["ISIM_XCTEST_ONLY"].rsplit("/", 1)[-1]
                self.assertTrue(Path(environment["ISIM_XCUI_TARGET_APP"]).is_dir())
                self.assertTrue(Path(environment["ISIM_DATA"]).is_dir())
                state = Path(environment["ISIM_DATA"])
                self.assertNotIn(state, states)
                states.add(state)
                ordinal = len(runs)
                runs.append(name)
                failed = ordinal == 1
                self.report(folder, "before assertion" if failed else None,
                            method=name, scope=folder.name)
                return int(failed)

            with (patch.object(candidate.platform, "machine", return_value="x86_64"),
                  patch.object(candidate.platform, "system", return_value="Linux"),
                  patch.object(candidate.linux, "_environment", return_value=({}, {"device": "iphone15"})),
                  patch.object(candidate.linux, "_check_build"),
                  patch.object(candidate.linux, "_run", side_effect=fake_run),
                  patch.object(candidate.overlay, "sha", return_value="consistent")):
                result = candidate.run(runtime, root / "tools", output)

            self.assertEqual(builds, ["Countertop", "CountertopUITests"] * 3)
            self.assertEqual(runs, list(candidate.fixture.METHODS) * 3)
            self.assertEqual(len(states), 9)
            self.assertFalse(result["complete"])
            self.assertFalse(result["paired"])
            self.assertEqual(result["samples"]["1"]["navigation"], {"result": "incomplete"})
            self.assertEqual(result["samples"]["3"]["navigation"]["result"], "pass")
            self.assertEqual(result, collect.read(output / "diagnostic.json"))
            self.assertFalse((output / "result.json").exists())
