from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from simparity import collect, habittracking_linux as probe


class HabitTrackingLinuxTests(unittest.TestCase):
    def test_two_isolated_arms_require_the_diagnostic_and_real_app_product(self):
        for diagnostic, app_product, expected in (
            (probe.MISSING_DATA, True, True),
            ("some unrelated compiler failure", True, False),
            (probe.MISSING_DATA, False, None),
        ):
            with self.subTest(diagnostic=diagnostic, app_product=app_product):
                self.check_arms(diagnostic, app_product, expected)

    def check_arms(self, diagnostic, app_product, expected):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = root / "original"
            runtime = root / "stock"
            output = root / "evidence"
            checkout.mkdir()
            (checkout / "Example.swift").write_text("let count = 0\n")
            git = ["git", "-C", checkout]
            subprocess.run([*git, "init", "--quiet"], check=True)
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "-c", "user.name=SimParity", "-c",
                            "user.email=test@example.invalid", "commit", "--quiet", "-m", "test"],
                           check=True)
            revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            source_digest, count = probe.external.source_inventory(checkout, "build")
            pin = {"revision": revision, "source_sha256": source_digest,
                   "source_file_count": count, "build_output": "build"}
            header = runtime / probe.HEADER
            header.parent.mkdir(parents=True)
            header.write_bytes(b"stock\n")
            patch_file = root / "header.patch"
            patch_file.write_text(
                f"--- a/{probe.HEADER}\n+++ b/{probe.HEADER}\n@@ -1 +1 @@\n-stock\n+candidate\n"
            )
            calls = []

            def execute(args, *, checkout, env, log, timeout):
                phase = args[1]
                sdk = args[0].parents[2]
                candidate = (sdk / probe.HEADER).read_bytes() == b"candidate\n"
                calls.append((phase, sdk, checkout, Path(env["XDG_CACHE_HOME"])))
                log.write_text("" if candidate else diagnostic)
                if candidate and phase == "build" and app_product:
                    app = checkout / "build/HabitTracking.app"
                    app.mkdir(parents=True)
                    (app / "Info.plist").write_bytes(plistlib.dumps({
                        "CFBundleIdentifier": probe.BUNDLE_ID,
                        "CFBundleExecutable": "HabitTracking",
                    }))
                    (app / "HabitTracking").touch()
                return 0 if candidate else 1

            def versions(args, **kwargs):
                if args[0] == "git":
                    return original_check_output(args, **kwargs)
                return "isim 0.36.0" if args[1] == "version" else "Swift 6.2.4"

            original_check_output = subprocess.check_output
            with (patch.multiple(probe, PIN=pin, REVISION=revision, PATCH=patch_file,
                                 BASELINE_HEADER=collect.digest(b"stock\n"),
                                 CANDIDATE_HEADER=collect.digest(b"candidate\n")),
                  patch("platform.system", return_value="Linux"),
                  patch("platform.machine", return_value="x86_64"),
                  patch.object(probe.overlay, "verify", return_value={"name": "SP-002"}),
                  patch.object(probe.external, "runtime_environment", side_effect=lambda _: {}),
                  patch.object(probe.subprocess, "check_output", side_effect=versions),
                  patch.object(probe, "_execute", side_effect=execute)):
                if expected is None:
                    with self.assertRaises(FileNotFoundError):
                        probe.run(checkout, runtime, output)
                    self.assertFalse((output / "result.json").exists())
                else:
                    result = probe.run(checkout, runtime, output)
                    self.assertEqual(result, collect.read(output / "result.json"))
                    self.assertIs(result["hypothesis_matched"], expected)
                    self.assertFalse(result["paired"])
                    self.assertEqual(result["journeys"], [])
            self.assertEqual([call[0] for call in calls], ["swiftc", "build", "swiftc", "build"])
            self.assertEqual(calls[0][1:], calls[1][1:])
            self.assertEqual(calls[2][1:], calls[3][1:])
            for original, candidate in zip(calls[0][1:], calls[2][1:]):
                self.assertNotEqual(original, candidate)
            self.assertFalse((checkout / "build").exists())
            self.assertEqual(header.read_bytes(), b"stock\n")
            self.assertTrue((output / "baseline/build.log").is_file())
            self.assertTrue((output / "candidate/build.log").is_file())

    def test_patch_refuses_to_follow_a_link_outside_the_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original.h"
            original.write_bytes(b"stock\n")
            runtime = root / "runtime"
            header = runtime / probe.HEADER
            header.parent.mkdir(parents=True)
            header.symlink_to(original)
            with self.assertRaisesRegex(RuntimeError, "Unexpected SP-002 Foundation header"):
                probe.patch_header(runtime)
            self.assertEqual(original.read_bytes(), b"stock\n")
