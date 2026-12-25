from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import collect, habittracking_apple as probe


class HabitTrackingAppleTests(unittest.TestCase):
    def test_cli_distinguishes_compiler_failure_from_incomplete_collection(self):
        args = ["habittracking_apple", "--checkout", "source", "--out", "out"]
        with patch("sys.argv", args), patch.object(probe, "run") as run, patch("sys.stderr"):
            run.return_value = {"typecheck_exit": 0, "build_exit": 0}
            self.assertEqual(probe.main(), 0)
            run.return_value = {"typecheck_exit": 0, "build_exit": 65}
            self.assertEqual(probe.main(), 1)
            run.side_effect = RuntimeError("Missing compiler SDK")
            self.assertEqual(probe.main(), 2)

    def test_preserves_both_command_outcomes_and_requires_unchanged_source(self):
        for typecheck_exit, build_exit, changed in ((0, 0, False), (1, 65, False), (0, 0, True)):
            with self.subTest(typecheck_exit=typecheck_exit, build_exit=build_exit, changed=changed):
                commands = []

                def invoke(args, **kwargs):
                    commands.append(args)
                    if args[:2] == ["xcodebuild", "-version"]:
                        return SimpleNamespace(stdout="Xcode 16.4\nBuild version 16F6\n")
                    if args[-1] == "--show-sdk-path":
                        return SimpleNamespace(stdout="/mock/Simulator.sdk\n")
                    if args[-1] == "--show-sdk-version":
                        return SimpleNamespace(stdout="18.5\n")
                    if args[:2] == ["xcrun", "swiftc"]:
                        return SimpleNamespace(returncode=typecheck_exit)
                    self.assertEqual(args[:2], ["xcodebuild", "build"])
                    self.assertIn("CODE_SIGNING_ALLOWED=NO", args)
                    self.assertIn("ARCHS=x86_64", args)
                    self.assertIn("generic/platform=iOS Simulator", args)
                    if build_exit == 0:
                        derived = Path(args[args.index("-derivedDataPath") + 1])
                        app = derived / "Build/Products/Debug-iphonesimulator/HabitTracking.app"
                        app.mkdir(parents=True)
                        (app / "Info.plist").write_bytes(plistlib.dumps({
                            "CFBundleIdentifier": probe.BUNDLE_ID,
                            "CFBundleExecutable": "HabitTracking",
                        }))
                        (app / "HabitTracking").touch()
                    return SimpleNamespace(returncode=build_exit)

                inventory = (probe.SOURCE_SHA256, probe.SOURCE_FILES)
                with (tempfile.TemporaryDirectory() as directory,
                      patch.object(probe.platform, "machine", return_value="x86_64"),
                      patch.object(probe.apple, "_invoke", side_effect=invoke),
                      patch.object(probe.external, "verify_checkout",
                                   side_effect=[inventory, ("modified", 21) if changed else inventory])):
                    root = Path(directory)
                    output = root / "out"
                    if changed:
                        with self.assertRaisesRegex(RuntimeError, "sources changed"):
                            probe.run(root / "source", output)
                        self.assertFalse((output / "result.json").exists())
                    else:
                        result = probe.run(root / "source", output)
                        self.assertEqual(result, collect.read(output / "result.json"))
                        self.assertEqual((result["typecheck_exit"], result["build_exit"]),
                                         (typecheck_exit, build_exit))
                        self.assertEqual(result["fixture_sha256"],
                                         collect.digest(probe.FIXTURE.read_bytes()))
                        self.assertFalse(result["paired"])
                        self.assertEqual(result["journeys"], [])
                    self.assertEqual([cmd[:2] for cmd in commands[-2:]],
                                     [["xcrun", "swiftc"], ["xcodebuild", "build"]])
