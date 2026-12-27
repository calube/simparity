from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import indiehabits_apple as reference


class IndieHabitsAppleTests(unittest.TestCase):
    def test_cli_succeeds_for_complete_build_evidence(self):
        with (patch("sys.argv", ["indiehabits_apple", "--checkout", "a", "--out", "b"]),
              patch.object(reference, "run") as run, patch("sys.stderr")):
            run.return_value = {"outcome": "built"}
            self.assertEqual(reference.main(), 0)
            run.return_value = {"outcome": "source_blocked"}
            self.assertEqual(reference.main(), 0)
            run.side_effect = RuntimeError("xcodebuild could not find the target")
            self.assertEqual(reference.main(), 2)

    def test_same_file_both_diagnostics_are_required(self):
        checkout = Path("/tmp/source")
        source = checkout / "HabitTracker/HabitStore.swift"
        diagnostics = [f"{source}:{line}:25: error: assigning a property to itself" for line in (123, 124)]
        self.assertEqual(reference.source_blockers("\n".join(diagnostics), checkout), [123, 124])
        self.assertEqual(reference.source_blockers(diagnostics[0], checkout), [123])
        self.assertEqual(reference.source_blockers(diagnostics[0].replace("error:", "warning:"), checkout), [])
        wrong_file = "\n".join(diagnostics).replace(str(source), str(source.with_name("Other.swift")))
        self.assertEqual(reference.source_blockers(wrong_file, checkout), [])

    def test_native_command_and_evidence(self):
        for mode in ("built", "source-blocked", "setup-error", "missing-product", "dirty"):
            with self.subTest(mode=mode), TemporaryDirectory() as directory:
                root = Path(directory)
                checkout, output = root / "source", root / "out"
                identity = (reference.PIN["source_sha256"], reference.PIN["source_file_count"])

                def invoke(args, **options):
                    if args[:2] == ["xcodebuild", "-version"]:
                        return SimpleNamespace(stdout="Xcode 16.4\nBuild version 16F6\n")
                    if args[-1] == "--show-sdk-path":
                        return SimpleNamespace(stdout="/mock/iPhoneSimulator18.5.sdk")
                    if args[-1] == "--show-sdk-version":
                        return SimpleNamespace(stdout="18.5")
                    self.assertEqual(args[:2], ["xcodebuild", "build"])
                    self.assertEqual(args[args.index("-target") + 1], "HabitTracker")
                    self.assertIn("ARCHS=x86_64", args)
                    self.assertIn("CODE_SIGNING_ALLOWED=NO", args)
                    self.assertEqual(options["timeout"], 600)
                    self.assertNotIn("-scheme", args)
                    if mode == "source-blocked":
                        for line in (123, 124):
                            options["log"].write(
                                f"{checkout}/HabitTracker/HabitStore.swift:{line}:25: error: "
                                "assigning a property to itself\n"
                            )
                        return SimpleNamespace(returncode=65)
                    if mode == "setup-error":
                        return SimpleNamespace(returncode=65)
                    if mode != "missing-product":
                        symroot = next(arg.removeprefix("SYMROOT=") for arg in map(str, args)
                                       if arg.startswith("SYMROOT="))
                        product = Path(symroot) / "Debug-iphonesimulator/HabitTracker.app"
                        product.mkdir(parents=True)
                        (product / "HabitTracker").touch()
                        (product / "Info.plist").write_bytes(plistlib.dumps({
                            "CFBundleIdentifier": reference.BUNDLE_ID,
                            "CFBundleExecutable": "HabitTracker",
                        }))
                    return SimpleNamespace(returncode=0)

                def notification_scope(compiler, output, cache):
                    self.assertEqual(compiler, ["xcrun", "--sdk", "iphonesimulator", "swiftc",
                                                "-sdk", "/mock/iPhoneSimulator18.5.sdk"])
                    self.assertEqual(cache.name, "notification-modules")
                    output.mkdir()
                    (output / "result.json").write_text("{}")

                after = ("changed", 42) if mode == "dirty" else identity
                with (patch.object(reference.apple, "_invoke", side_effect=invoke),
                      patch.object(reference.platform, "machine", return_value="x86_64"),
                      patch.object(reference.notification_scope, "run", side_effect=notification_scope),
                      patch.object(reference.external, "verify_checkout", side_effect=[identity, after])):
                    if mode in ("built", "source-blocked"):
                        result = reference.run(checkout, output)
                        self.assertEqual(result["outcome"], mode.replace("-", "_"))
                        self.assertFalse(result["paired"])
                        self.assertEqual(result["journeys"], [])
                        self.assertTrue((output / "result.json").is_file())
                        self.assertIn("notification-scope/result.json", result["sha256"])
                    else:
                        with self.assertRaises((RuntimeError, FileNotFoundError)):
                            reference.run(checkout, output)
                        self.assertFalse((output / "result.json").exists())
