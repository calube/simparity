from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from simparity import collect, notification_scope as scope


class NotificationScopeTests(unittest.TestCase):
    @staticmethod
    def compiler(args, *, timeout, log):
        source = args[-1]
        imports = source.read_text().splitlines()
        if "import UserNotifications" in imports or "import UIKit" in imports:
            return SimpleNamespace(returncode=0)
        for index, symbol in enumerate(scope.SYMBOLS, 1 + sum(line.startswith("import ") for line in imports)):
            log.write(f"{source}:{index}:8: error: cannot find type '{symbol}' in scope\n")
        return SimpleNamespace(returncode=1)

    def test_collect_distinguishes_visibility_and_binds_raw_evidence(self):
        with TemporaryDirectory() as temporary, patch.object(scope.apple, "_invoke", side_effect=self.compiler) as invoke:
            root = Path(temporary)
            result = scope.run(["swiftc"], root / "evidence", root / "cache")
            self.assertEqual(result["rows"]["no-import"]["outcome"], "missing")
            self.assertEqual(result["rows"]["UserNotifications"]["outcome"], "visible")
            self.assertEqual(result["rows"]["SwiftUI"]["outcome"], "missing")
            self.assertEqual(result["rows"]["UIKit"]["outcome"], "visible")
            self.assertEqual(result["rows"]["SwiftUI+Foundation"]["outcome"], "missing")
            self.assertEqual(result["rows"]["SwiftUI+StoreKit"]["outcome"], "missing")
            self.assertEqual(len(result["rows"]), 17)
            self.assertEqual(invoke.call_count, 17)
            raw = root / "evidence" / "SwiftUI"
            self.assertEqual(result["rows"]["SwiftUI"]["sha256"]["compiler.log"],
                             collect.digest((raw / "compiler.log").read_bytes()))

    def test_rejects_a_visible_negative_control(self):
        with TemporaryDirectory() as temporary, patch.object(scope.apple, "_invoke", return_value=SimpleNamespace(returncode=0)):
            root = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, "no-import control"):
                scope.run(["swiftc"], root / "evidence", root / "cache")
            self.assertFalse((root / "evidence" / "result.json").exists())

    def test_expected_errors_cannot_mask_a_driver_failure(self):
        def compiler(args, *, timeout, log):
            result = self.compiler(args, timeout=timeout, log=log)
            if "import SwiftUI" in args[-1].read_text():
                log.write("swiftc: error: compiler could not use the module cache\n")
            return result

        with TemporaryDirectory() as temporary, patch.object(scope.apple, "_invoke", side_effect=compiler):
            root = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, "Incomplete.*SwiftUI"):
                scope.run(["swiftc"], root / "evidence", root / "cache")
            self.assertFalse((root / "evidence" / "result.json").exists())
            self.assertIn("error: compiler could not use", (root / "evidence/SwiftUI/compiler.log").read_text())
