from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiments.external.indiehabits import trace_uikit
from experiments.external.indiehabits.build_runtime import foundation_aliases
from simparity import overlay


class IndieHabitsRuntimeBuildTests(unittest.TestCase):
    def test_legacy_objc_class_and_metaclass_keep_the_full_mangled_name(self):
        recipe = 'OBJC_NAMES["Foundation"] = {"URLSession": "NSURLSession"}'
        self.assertEqual(foundation_aliases(recipe), [
            "-alias", "_OBJC_CLASS_$_NSURLSession", "_OBJC_CLASS_$__TtC10Foundation10URLSession",
            "-alias", "_OBJC_METACLASS_$_NSURLSession", "_OBJC_METACLASS_$__TtC10Foundation10URLSession",
        ])

    def test_routing_build_replaces_uikit_only_in_a_disposable_copy(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            runtime, work, output = (root / name for name in ("runtime", "work", "evidence"))
            work.mkdir()
            output.mkdir()
            stock = runtime / trace_uikit.UIKIT_FILE
            stock.parent.mkdir(parents=True)
            stock.write_bytes(b"stock UIKit")
            (runtime / "tool").write_bytes(b"stock tool")

            def complete(command, cwd, environment, log, timeout):
                if command[0] == "bash":
                    (work / "UIKit").write_bytes(b"instrumented UIKit")
                    log.write_text("UIKit built\n")
                else:
                    self.assertEqual(command[-1], work / "runtime/sdk")
                    log.write_text("abi check: OK\n")

            base = trace_uikit.build_runtime.TREE
            with (patch.object(trace_uikit.subprocess, "run"),
                  patch.object(trace_uikit.subprocess, "check_output",
                               side_effect=[base + "\n", trace_uikit.ROUTING_SOURCE_FILE + "\n", "trace-tree\n"]),
                  patch.object(trace_uikit.build_runtime, "_require", side_effect=complete)):
                measured, receipt = trace_uikit.instrument(root / "source", runtime, work, output, {})

            self.assertEqual(stock.read_bytes(), b"stock UIKit")
            self.assertEqual((measured / trace_uikit.UIKIT_FILE).read_bytes(), b"instrumented UIKit")
            self.assertEqual((measured / "tool").read_bytes(), (runtime / "tool").read_bytes())
            self.assertEqual(receipt["original_uikit_sha256"], overlay.sha(stock))
            self.assertEqual(receipt["instrumented_uikit_sha256"], overlay.sha(measured / trace_uikit.UIKIT_FILE))
            self.assertEqual({p.name for p in output.iterdir()}, {"routing-uikit-build.log", "routing-abi.log"})
