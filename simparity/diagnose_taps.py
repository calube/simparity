"""Isolate cohort-2 taps without producing a score."""
import argparse
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
import uuid

from . import apple, collect


SELECTORS = {
    "order.distinct": "CountertopTests/CountertopTests/testDifferentOrdersAreNotCollapsed",
    "order.retry": "CountertopTests/CountertopTests/testLostResponseAndRetry",
    "ui.retry": "CountertopUITests/CountertopUITests/testRetryKeepsOneOrder",
    "state.reinsert": "CountertopUITests/CountertopUITests/testConditionalStateResets",
    "presentation.dismissal": "CountertopUITests/CountertopUITests/testSheetDismissal",
    "text.unicodeLabel": "CountertopUITests/CountertopUITests/testUnicodeLabel",
}
TAP_PROBES = ("state.reinsert", "presentation.dismissal", "text.unicodeLabel")
REMOUNT_PROBE = "lifecycle.appearanceOnRemount"
REMOUNT_SELECTOR = "CountertopUITests/CountertopUITests/testAppearanceOnRemount"
COUNTER_SOURCE = "Countertop/SwiftUIProbes.swift"


def instrument_counter(source: bytes) -> bytes:
    declaration = b"private struct LocalCounter: View {\n"
    button = (b'            Button("Increment") { count += 1 }\n'
              b'                .accessibilityIdentifier("increment")\n        }')
    collect.require(source.count(declaration) == source.count(button) == 1
                    and source.startswith(b"import Foundation\n"), "Counter instrumentation site changed")
    logger = b'    private let trace = Logger(subsystem: "org.simparity.tap-diagnostic", category: "counter")\n'
    traced = (
        b'            Button("Increment") {\n'
        b'                count += 1\n'
        b'                trace.notice("simparity.counter.increment count=\\(count, privacy: .public)")\n'
        b'            }\n'
        b'            .accessibilityIdentifier("increment")\n'
        b'        }\n'
        b'        .onAppear {\n'
        b'            trace.notice("simparity.counter.appear count=\\(count, privacy: .public)")\n'
        b'        }'
    )
    return (source.replace(b"import Foundation\n", b"import Foundation\nimport OSLog\n", 1)
            .replace(declaration, declaration + logger)
            .replace(button, traced))


def instrument_remount(source: bytes) -> bytes:
    declaration = b"private struct WorkItem: View {\n"
    appearance = b"            .onAppear { appearances += 1 }"
    button = b'            Button("Mount") { mounted.toggle() }.accessibilityIdentifier("mount")'
    collect.require(all(source.count(site) == 1 for site in (declaration, appearance, button))
                    and source.startswith(b"import Foundation\nimport OSLog\n"),
                    "Remount instrumentation site changed")
    logger = (b'private let remountTrace = Logger(subsystem: "org.simparity.tap-diagnostic", '
              b'category: "remount")\n\n')
    traced_appearance = (
        b'            .onAppear {\n'
        b'                appearances += 1\n'
        b'                remountTrace.notice("simparity.remount.appear count=\\(appearances, privacy: .public)")\n'
        b'            }'
    )
    traced_button = (
        b'            Button("Mount") {\n'
        b'                mounted.toggle()\n'
        b'                remountTrace.notice("simparity.remount.toggle mounted=\\(String(mounted), privacy: .public)")\n'
        b'            }.accessibilityIdentifier("mount")'
    )
    return (source.replace(declaration, logger + declaration)
            .replace(appearance, traced_appearance)
            .replace(button, traced_button))


def selectors(trace_remount):
    return {**SELECTORS, REMOUNT_PROBE: REMOUNT_SELECTOR} if trace_remount else SELECTORS


def validate(results, messages, variant, *, trace_remount=False):
    methods = {key: path.rsplit("/", 1)[-1] for key, path in selectors(trace_remount).items()}
    collect.require(set(results) == set(methods.values()) and set(results.values()) <= {"pass", "fail"},
                    "Incomplete tap diagnostic test inventory")
    named = {key: results[method] for key, method in methods.items()}
    collect.require(named["order.distinct"] == "pass", "Independent order control failed")
    for name in collect.MUTATION["must_fail"]:
        if variant == "duplicate":
            collect.require(named[name] == "fail" and collect.retry_control(
                "apple", name, messages.get(methods[name], [])), f"Negative control missed: {name}")
        else:
            collect.require(named[name] == "pass", f"Original order assertion failed: {name}")
    return named


def run(out: Path, *, require_arm64: bool = False, trace_remount: bool = False):
    collect.require(collect.SUITE.get("version") == "2-exploratory", "Materialize the expanded cohort first")
    collect.require(platform.system() == "Darwin", "tap diagnostic requires macOS and Xcode")
    if require_arm64:
        collect.require_arm64_host()
    selected = selectors(trace_remount)
    collect.require(all(collect.CASES.get(k) == v.rsplit("/", 1)[-1] for k, v in selected.items()),
                    "Diagnostic selector no longer matches the fixed suite")
    out = out.resolve()
    collect.require(not out.is_relative_to(collect.ROOT / "Countertop"),
                    "Evidence output must be outside the fixture")
    identity = collect.contract()
    out.mkdir(parents=True, exist_ok=False)
    ledger = out / "diagnostic.json"
    kind = "tap-remount-isolation" if trace_remount else "tap-isolation"
    report = {"kind": kind, "backend": "apple", "paired": False,
              "contract": identity, "complete": False, "samples": {}}
    collect.write(ledger, report)
    seen = set()
    profile = None
    for trial in range(1, collect.SUITE["trials"] + 1):
        for variant in collect.VARIANTS:
            dest = out / f"{trial}-{variant}"
            files = collect.fixture(variant == "duplicate")
            collect.require(collect.fingerprint(files) == identity["fixtures"][variant],
                            "Diagnostic source changed mid-run")
            files[COUNTER_SOURCE] = instrument_counter(files[COUNTER_SOURCE])
            if trace_remount:
                files[COUNTER_SOURCE] = instrument_remount(files[COUNTER_SOURCE])
            instrumented = collect.fingerprint(files)
            started = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="simparity-tap-") as tmp:
                project = Path(tmp) / "Countertop"
                for name, content in files.items():
                    path = project / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                results = apple.run(project, dest, collect.SUITE["device"], collect.SUITE["os_major"],
                                    test_timeout=collect.apple_test_timeout(),
                                    only_testing=tuple(selected.values()), capture_counter_trace=True)
            meta = collect.read(dest / "apple.json")
            udid = uuid.UUID(meta["udid"])
            version = {k: v for k, v in meta.items() if k not in ("test_exit", "udid", "failure_messages")}
            if require_arm64:
                collect.validate_arm64_reference(version)
            collect.require(udid not in seen and (profile is None or version == profile),
                            "Diagnostic simulator reused or profile changed")
            seen.add(udid)
            profile = version
            trace = (dest / "counter-trace.log").read_bytes()
            collect.require(b"simparity.counter.appear count=0" in trace,
                            "Counter trace is missing its launch marker")
            report["samples"][dest.name] = {
                "results": validate(results, meta["failure_messages"], variant, trace_remount=trace_remount),
                "files": {**collect.raw_hashes(dest, "apple"), "counter-trace.log": collect.digest(trace)},
                "instrumented_fixture": instrumented,
                "seconds": round(time.monotonic() - started, 3),
            }
            collect.write(ledger, report)
    report["complete"] = True
    collect.write(ledger, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-arm64", action="store_true",
                        help="Require ARM64 with the iOS and Xcode builds from the Intel diagnostic")
    parser.add_argument("--trace-remount", action="store_true",
                        help="Trace the Mount action and appearance callback in the unscored fixture")
    args = parser.parse_args()
    try:
        report = run(args.out, require_arm64=args.require_arm64, trace_remount=args.trace_remount)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"Incomplete tap diagnostic: {exc}", file=sys.stderr)
        return 2
    probes = (*TAP_PROBES, REMOUNT_PROBE) if args.trace_remount else TAP_PROBES
    for key, sample in report["samples"].items():
        print(key, *(sample["results"][name] for name in probes))
    return int(any(sample["results"][name] != "pass" for sample in report["samples"].values()
                   for name in probes))


if __name__ == "__main__":
    sys.exit(main())
