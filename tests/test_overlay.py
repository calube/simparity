"""Overlay selection must be explicit at collection and replay."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from simparity import collect, overlay
from simparity.compare import report


class OverlayIdentity(unittest.TestCase):
    def test_replay_candidate_requires_opt_in_and_stays_unpaired(self):
        archive = collect.ROOT / "evidence/sp001-linux"
        with self.assertRaisesRegex(ValueError, "overlay"):
            report(archive, None)
        result = report(archive, None, sp001=True)
        self.assertEqual(result["counts"], {"unpaired": 7})
        self.assertIsNone(result["confirmed_fraction"])
        self.assertFalse(result["all_confirmed"])
        self.assertEqual(result["observations"]["linux"], {
            key: ["pass"] * 3 for key in collect.CASES
        })

    def test_no_silent_fallback_to_stock(self):
        with self.assertRaisesRegex(ValueError, "overlay"):
            report(collect.ROOT / "evidence/linux-v1", None, sp001=True)

    def test_mislabelled_transcript_rejected_even_after_rehash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "linux"
            shutil.copytree(collect.ROOT / "evidence/linux-v1", path)
            run = collect.read(path / "run.json")
            for name, sample in run["samples"].items():
                meta = path / name / "linux.json"
                collect.write(meta, {**collect.read(meta), "overlay": {"library": "unreviewed"}})
                sample["files"] = collect.raw_hashes(path / name, "linux")
            collect.write(path / "run.json", run)
            for candidate in (True, False):
                with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, "overlay"):
                    report(path, None, sp001=candidate)

    def test_wrong_binaries_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            sdk = runtime / "isim/sdk/usr/lib/swift"
            for file in (overlay.MODULE, overlay.LIBRARY):
                (sdk / file).parent.mkdir(parents=True, exist_ok=True)
                (sdk / file).write_bytes(b"broken")
            with self.assertRaisesRegex(ValueError, "overlay module"):
                overlay.measured(runtime)
            with patch.object(overlay, "MODULE_SHA", overlay.sha(sdk / overlay.MODULE)):
                build = overlay.measured(runtime)
                collect.write(runtime / "build.json", build)
                self.assertEqual(overlay.verify(runtime), build)
                (sdk / overlay.LIBRARY).write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "overlay changed"):
                    overlay.verify(runtime)

    def test_recipe_is_required_for_replay(self):
        record = overlay.identity("a" * 64)
        overlay.check_record(record)
        for key in record:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "overlay"):
                overlay.check_record({**record, key: "unknown"})
