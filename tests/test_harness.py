"""Exercise the evidence gate with Linux measurements and synthetic Apple JSON."""
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree

from simparity import collect
from simparity.__main__ import main
from simparity.compare import compare, report

ARCHIVE = collect.ROOT / "evidence/linux-v1"


def all_pass():
    return {key: ["pass"] * collect.SUITE["trials"] for key in collect.CASES}


class Metrics(unittest.TestCase):
    def test_only_every_pass_on_both_is_green(self):
        self.assertTrue(compare(all_pass(), all_pass())["all_confirmed"])
        for left, right, label in [
            ("pass", "fail", "false_pass"), ("fail", "pass", "linux_gap"),
            ("fail", "fail", "both_fail"), ("skip", "pass", "skipped"),
        ]:
            with self.subTest(label=label):
                linux, apple = all_pass(), all_pass()
                linux["timer.stack"] = [left] * 3
                apple["timer.stack"] = [right] * 3
                data = compare(linux, apple)
                self.assertFalse(data["all_confirmed"])
                self.assertEqual(data["rows"]["timer.stack"]["result"], label)
                self.assertEqual(data["confirmed_fraction"], 6 / 7)

    def test_flaky_has_no_vote_and_rate_uses_only_stable_linux_passes(self):
        linux, apple = all_pass(), all_pass()
        apple["ui.retry"] = ["fail"] * 3
        linux["state.reinsert"] = ["fail"] * 3
        linux["timer.stack"][1] = "fail"
        data = compare(linux, apple)
        self.assertEqual(data["stable_pairs"], 6)
        self.assertEqual(data["false_pass_rate"], 1 / 5)
        self.assertEqual(data["counts"]["flaky"], 1)
        self.assertFalse(data["all_confirmed"])

    def test_no_stable_pair_has_no_percentage(self):
        data = compare(all_pass(), None)
        self.assertEqual(data["stable_pairs"], 0)
        self.assertIsNone(data["confirmed_fraction"])
        self.assertIsNone(data["false_pass_rate"])
        self.assertFalse(data["all_confirmed"])

    def test_unknown_and_absent_probes_rejected(self):
        for invalid in [["pass"], ["pass", "pass", "maybe"]]:
            with self.assertRaises(ValueError):
                compare({**all_pass(), "ui.retry": invalid}, all_pass())
        with self.assertRaises(ValueError):
            compare({}, all_pass())


class Evidence(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "linux"
        shutil.copytree(ARCHIVE, self.data)
        self.run = collect.read(self.data / "run.json")

    def check(self):
        collect.write(self.data / "run.json", self.run)
        return collect.load(self.data, "linux")

    def test_real_linux_evidence_has_repeatable_stack_failure_and_no_apple_score(self):
        # Replays the pinned v1 fixture. Update this test explicitly when publishing a new cohort.
        results, _ = self.check()
        self.assertEqual(results["timer.stack"], ["fail"] * 3)
        self.assertEqual(results["timer.directStack"], ["pass"] * 3)
        self.assertEqual(report(self.data, None)["counts"], {"unpaired": 7})

    def test_wrong_source_hash(self):
        self.run["contract"]["fixtures"]["original"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.check()

    def test_missing_or_tampered_evidence(self):
        path = self.data / "1-original/isim.log"
        path.write_text("overwritten")
        with self.assertRaisesRegex(ValueError, "Evidence changed"):
            self.check()
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.check()

    def test_summary_cannot_override_raw_failure(self):
        self.run["samples"]["1-original"]["results"]["timer.stack"] = "pass"
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            self.check()

    def test_copying_a_trial_with_a_new_id_is_rejected(self):
        shutil.copytree(self.data / "1-original", self.data / "2-original", dirs_exist_ok=True)
        self.run["samples"]["2-original"]["files"] = self.run["samples"]["1-original"]["files"]
        with self.assertRaisesRegex(ValueError, "Repeated raw"):
            self.check()

    def test_failure_at_wrong_assertion_cannot_satisfy_control(self):
        sample = self.data / "2-duplicate"
        for probe, suite in (("order.retry", "CountertopTests"), ("ui.retry", "CountertopUITests")):
            xml = sample / f"{suite}.junit.xml"
            original = xml.read_text()
            for wrong in ("unrelated", "retry.orderCountExtra", "other.retry.orderCount",
                          "expected &quot;retry.orderCount&quot;"):
                with self.subTest(probe=probe, wrong=wrong):
                    xml.write_text(original.replace("retry.orderCount", wrong))
                    self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "linux")
                    with self.assertRaisesRegex(ValueError, f"Negative control missed: {probe}"):
                        self.check()
            xml.write_text(original)

    def test_control_marker_on_another_assertion_is_invalid(self):
        sample = self.data / "1-duplicate"
        for probe, suite, old, new in (
            ("order.retry", "CountertopTests", "&quot;2&quot;", "&quot;0&quot;"),
            ("ui.retry", "CountertopUITests", "XCTAssertTrue failed - ", "XCTFail failed - "),
        ):
            with self.subTest(probe=probe):
                path = sample / f"{suite}.junit.xml"
                original = path.read_text()
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "linux")
                with self.assertRaisesRegex(ValueError, f"Negative control missed: {probe}"):
                    self.check()
                path.write_text(original)

    def test_control_drift_is_not_a_valid_pair(self):
        sample = self.data / "2-duplicate"
        xml = sample / "CountertopUITests.junit.xml"
        xml.write_text(xml.read_text().replace("testTimerAdvances", "x")
                       .replace("testTimerInStack", "testTimerAdvances").replace('name="x"', 'name="testTimerInStack"'))
        row = self.run["samples"][sample.name]
        row["files"] = collect.raw_hashes(sample, "linux")
        row["results"].update({"timer.text": "fail", "timer.stack": "pass"})
        with self.assertRaisesRegex(ValueError, "control drift"):
            self.check()

    def test_duplicate_and_missing_trials(self):
        samples = self.run["samples"]
        samples["2-original"]["id"] = samples["1-original"]["id"]
        with self.assertRaisesRegex(ValueError, "Repeated sample"):
            self.check()
        del samples["2-original"]
        with self.assertRaisesRegex(ValueError, "inventory"):
            self.check()

    def test_wrong_backend_and_incomplete_collection(self):
        self.run["backend"] = "apple"
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.check()
        self.run.update(backend="linux", complete=False)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.check()

    def test_json_duplicate_keys(self):
        path = self.root / "invalid.json"
        path.write_text('{"ok":false,"ok":true}')
        with self.assertRaisesRegex(ValueError, "Duplicate key"):
            collect.read(path)

    def test_cli_fails_closed_without_real_apple_evidence(self):
        for suffix, extra, expected in [("single", [], 1), ("bad", ["--apple", str(self.data)], 2)]:
            out = self.root / suffix
            args = ["simparity", "compare", "--linux", str(self.data), "--out", str(out), *extra]
            with patch.object(sys, "argv", args), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(), expected)
            self.assertEqual((out / "report.json").exists(), expected == 1)

    def test_arm64_collection_rejects_profile_drift_in_the_sixth_sample(self):
        expected = {"architecture": "arm64", "runtime_version": "18.6",
                    "runtime_build": "22G86", "xcode_build": "16F6"}
        correct = ({}, {}, expected)
        wrong = ({}, {}, dict(expected, runtime_build="22G90"))
        with patch.object(collect.platform, "system", return_value="Darwin"), \
                patch.object(collect.platform, "machine", return_value="arm64"), \
                patch.object(collect.apple, "run") as run, \
                patch.object(collect, "inspect", side_effect=[correct] * 5 + [wrong]), \
                patch.object(collect, "raw_hashes", return_value={}), \
                redirect_stdout(io.StringIO()):
            target = self.root / "wrong-apple-profile"
            with self.assertRaisesRegex(ValueError, "ARM64 reference profile changed"):
                collect.collect("apple", target, require_arm64_reference=True)
        self.assertEqual(run.call_count, 6)
        self.assertTrue(all(call.kwargs == {"test_timeout": 900} for call in run.call_args_list))
        self.assertFalse(collect.read(target / "run.json")["complete"])

    def test_compare_pipeline_with_synthetic_xcresult_export(self):
        # Simulated transcripts exist only in this temporary directory.
        target = self.root / "apple"
        self.run["backend"] = "apple"
        for key, row in self.run["samples"].items():
            dest = target / key
            dest.mkdir(parents=True)
            identity = str(uuid4()).upper()
            info = {"modelName": "iPhone 15", "osBuildNumber": "TEST", "architecture": "arm64",
                    "platform": "iOS Simulator", "deviceId": identity, "osVersion": "18.5"}
            errors, nodes = {}, []
            row["id"] = str(uuid4())
            for probe, method in collect.CASES.items():
                broken = key.endswith("-duplicate") and probe in collect.MUTATION["must_fail"]
                node = {"nodeType": "Test Case", "nodeIdentifier": f"T/{method}()",
                        "result": "Failed" if broken else "Passed"}
                if broken:
                    message = ('CountertopTests.swift:20: XCTAssertEqual failed: '
                               '("2") is not equal to ("1") - retry.orderCount'
                               if probe == "order.retry" else
                               "CountertopUITests.swift:16: XCTAssertTrue failed - retry.orderCount")
                    node["children"] = [{"nodeType": "Failure Message", "name": message}]
                    errors[method] = [message]
                nodes.append(node)
                row["results"][probe] = "fail" if broken else "pass"
            collect.write(dest / "tests.json", {"devices": [info], "testNodes": nodes})
            collect.write(dest / "apple.json", {"udid": identity, "device": "iPhone 15",
                          "runtime_version": "18.5", "runtime_identifier": "TEST",
                          "xcode_build": "TEST", "xcode_version": "16.4", "runtime_build": "TEST",
                          "architecture": "arm64", "failure_messages": errors, "test_exit": 65 if errors else 0})
            (dest / "xcodebuild.log").write_text("synthetic")
            row["files"] = collect.raw_hashes(dest, "apple")
        collect.write(target / "run.json", self.run)
        data = report(self.data, target)
        self.assertEqual(data["counts"], {"both_pass": 6, "linux_gap": 1})
        self.assertFalse(data["all_confirmed"])

        # Verify the strict CI path, including stock/candidate separation.
        candidate = collect.ROOT / "evidence/sp001-linux"

        def gate(out, stock, patched):
            directory = self.root / out
            argv = ["simparity", "compare", "--sp001", "--linux", str(patched),
                    "--stock", str(stock), "--apple", str(target), "--out", str(directory)]
            with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                return main()

        self.assertEqual(gate("valid", self.data, candidate), 0)
        before = collect.read(self.root / "valid/stock.json")
        after = collect.read(self.root / "valid/report.json")
        self.assertEqual(before["counts"], {"both_pass": 6, "linux_gap": 1})
        self.assertEqual(after["counts"], {"both_pass": 7})
        self.assertEqual(after["versions"]["linux"]["overlay"]["name"], "SP-001")
        self.assertEqual(gate("no-patch", self.data, self.data), 2)
        self.assertEqual(gate("no-stock", candidate, candidate), 2)

        # Keep the marker and consistent Apple hashes, but swap the failed assertion.
        sample = target / "1-duplicate"
        saved = {p: p.read_text() for p in (sample / "tests.json", sample / "apple.json")}
        for old in ("XCTAssertTrue", "XCTAssertEqual"):
            with self.subTest(assertion=old):
                for path, content in saved.items():
                    path.write_text(content.replace(old, "XCTFail"))
                self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "apple")
                collect.write(target / "run.json", self.run)
                self.assertEqual(gate("wrong-" + old, self.data, candidate), 2)
        for path, content in saved.items():
            path.write_text(content)
        self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "apple")
        collect.write(target / "run.json", self.run)

        # A matching build number cannot excuse an inconsistent OS version.
        sample = target / "2-original"
        exported = sample / "tests.json"
        saved = exported.read_bytes()
        devices = collect.read(exported)
        devices["devices"][0]["osVersion"] = "26.0"
        collect.write(exported, devices)
        self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "apple")
        collect.write(target / "run.json", self.run)
        self.assertEqual(gate("wrong-os", self.data, candidate), 2)
        self.assertFalse((self.root / "wrong-os/report.json").exists())
        exported.write_bytes(saved)
        self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "apple")
        collect.write(target / "run.json", self.run)

        # A producer can report a suite-level failure or skip even when all
        # expected methods are present. Never lose it when scoring the cases.
        for tag in ("failure", "skipped"):
            with self.subTest(tag=tag):
                invalid = self.root / ("orphan-" + tag)
                shutil.copytree(candidate, invalid)
                sample = invalid / "1-original"
                junit = sample / "CountertopTests.junit.xml"
                tree = ElementTree.parse(junit)
                root = tree.getroot()
                suite = root.find("testsuite")
                count = "failures" if tag == "failure" else "skipped"
                for node in (root, suite):
                    node.set(count, "1")
                ElementTree.SubElement(suite, tag, message="fixture setup")
                tree.write(junit)
                manifest = collect.read(invalid / "run.json")
                manifest["samples"][sample.name]["files"] = collect.raw_hashes(sample, "linux")
                collect.write(invalid / "run.json", manifest)
                self.assertEqual(gate("bad-" + tag, self.data, invalid), 2)
                self.assertFalse((self.root / ("bad-" + tag) / "report.json").exists())

        # A missing label still scores as a Linux gap, but cannot reproduce
        # the specific stock timer stall that SP-001 is meant to fix.
        for key, message in (
            ("1-original", "failed - timer.missingAtStart"),
            ("2-original", "XCTAssertNotEqual failed: value - timer.didNotAdvanceExtra"),
            ("3-duplicate", "failed - timer.didNotAdvance"),
        ):
            with self.subTest(key=key):
                drift = self.root / ("stock-" + key)
                shutil.copytree(self.data, drift)
                junit = drift / key / "CountertopUITests.junit.xml"
                tree = ElementTree.parse(junit)
                failure = tree.find(".//testcase[@name='testTimerInStack']/failure")
                failure.set("message", message)
                tree.write(junit)
                manifest = collect.read(drift / "run.json")
                manifest["samples"][key]["files"] = collect.raw_hashes(drift / key, "linux")
                collect.write(drift / "run.json", manifest)
                self.assertEqual(report(drift, target)["counts"], before["counts"])
                self.assertEqual(gate("drift-" + key, drift, candidate), 2)

        # Keep both the exported failure and its metadata consistent.
        sample = target / "1-duplicate"
        for filename in ("tests.json", "apple.json"):
            path = sample / filename
            path.write_text(path.read_text().replace("retry.orderCount", "retry.orderCountExtra"))
        self.run["samples"][sample.name]["files"] = collect.raw_hashes(sample, "apple")
        collect.write(target / "run.json", self.run)
        with self.assertRaisesRegex(ValueError, "Negative control missed"):
            report(self.data, target)
        self.assertEqual(gate("missing-marker", self.data, candidate), 2)
