"""Run Countertop on a disposable Apple Simulator using Xcode 16+."""

from contextlib import suppress
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
from uuid import UUID, uuid4


def _destination(catalog: dict, device: str, major: int, *,
                 runtime_pin: tuple[str, str] | None = None) -> tuple[dict, str]:
    """Select the newest compatible runtime, or the requested version and build."""
    matches = []
    for runtime in catalog["runtimes"]:
        if runtime.get("isAvailable") is not True:
            continue
        if not runtime["identifier"].startswith("com.apple.CoreSimulator.SimRuntime.iOS-"):
            continue
        version = tuple(map(int, runtime["version"].split(".")))
        if version[0] != major:
            continue
        if runtime_pin is not None and (runtime["version"], runtime["buildversion"]) != runtime_pin:
            continue
        models = runtime.get("supportedDeviceTypes", catalog.get("devicetypes", []))
        for model in models:
            if model["name"] == device:
                matches.append((version, runtime, model["identifier"]))
    if not matches:
        target = f"{runtime_pin[0]} ({runtime_pin[1]})" if runtime_pin else str(major)
        raise RuntimeError(f"No available simulator for {device} on iOS {target}")
    _, runtime, model_id = max(matches, key=lambda row: row[0])
    return runtime, model_id


def parse_results(data: dict) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Parse xcresulttool get test-results tests JSON, preserving assertion messages."""
    try:
        return _parse_tree(data["testNodes"])
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
        raise RuntimeError(f"Malformed XCResult tests: {exc}") from exc


def _parse_tree(nodes):
    """A runner crash is never a failed assertion."""
    statuses = {"Passed": "pass", "Failed": "fail", "Skipped": "skip"}
    outcomes, failures = {}, {}

    def visit(node, owner=None):
        subtree = set()
        kind = node["nodeType"]
        if kind == "Test Case":
            name = node["nodeIdentifier"].rsplit("/", 1)[-1].removesuffix("()")
            if node.get("result") == "Failed" and re.fullmatch(r"[\w.-]+-Runner \(\d+\) encountered an error", name):
                detail = next((child["name"] for child in node.get("children", [])
                               if child["nodeType"] == "Failure Message"), name)
                raise RuntimeError(f"XCTest runner error: {detail[:200]}")
            if not re.fullmatch(r"test\w+", name) or name in outcomes or owner:
                raise RuntimeError(f"Invalid or repeated test method {name!r}")
            if node.get("result") not in statuses:
                raise RuntimeError(f"Indeterminate result for {name}")
            outcomes[name] = statuses[node["result"]]
            subtree.add(outcomes[name])
            owner = name
        elif kind in ("Repetition", "Test Case Run"):
            raise RuntimeError("Ambiguous XCResult with multiple executions")
        elif kind == "Failure Message":
            message = node["name"]
            if (outcomes.get(owner) != "fail" or
                    not re.search(r"\bXCT(?:Assert\w*|Fail) failed\b", message)):
                raise RuntimeError(f"Non-assertion failure in XCResult: {message[:200]}")
            failures.setdefault(owner, []).append(message)
        for child in node.get("children", []):
            subtree.update(visit(child, owner))
        if kind in ("Test Plan", "Unit test bundle", "UI test bundle", "Test Suite"):
            # Check only this subtree. A failed sibling can already account
            # for exit 65, masking a suite error or a stale aggregate result.
            if "result" in node:
                expected = "Failed" if "fail" in subtree else "Passed"
                if subtree == {"skip"}:
                    expected = "Skipped"
                if not subtree or node["result"] != expected:
                    raise RuntimeError(f"XCResult group disagrees with its test cases: {kind}")
        return subtree

    for node in nodes:
        visit(node)
    if not outcomes:
        raise RuntimeError("XCResult contains no tests")
    failed = {name for name, result in outcomes.items() if result == "fail"}
    if failed != failures.keys():
        raise RuntimeError("Missing assertion message for a failing XCTest")
    return outcomes, failures


def _invoke(args, *, timeout=60, log=None):
    try:
        completed = subprocess.run(args, stdout=log or subprocess.PIPE,
                                   stderr=subprocess.STDOUT if log else subprocess.PIPE,
                                   text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Could not complete {args[0]}: {exc}") from exc
    if log is None and completed.returncode:
        raise RuntimeError(f"{args[0]} exited {completed.returncode}: {completed.stderr[-1000:]}")
    return completed


def _capture_counter_trace(simctl, udid, output):
    with (output / "counter-trace.log").open("x") as log:
        trace = _invoke([
            *simctl, "spawn", udid, "log", "show", "--style", "compact",
            "--predicate", 'subsystem == "org.simparity.tap-diagnostic"',
        ], timeout=30, log=log)
    if trace.returncode:
        raise RuntimeError("Could not read the diagnostic simulator counter log")


def run(project: Path, output: Path, device: str, os_major: int,
        *, test_timeout: int = 900, only_testing: tuple[str, ...] = (),
        capture_counter_trace: bool = False) -> dict[str, str]:
    """Collect named test outcomes. Callers check the exact inventory against the manifest."""
    if not isinstance(test_timeout, int) or not 900 <= test_timeout <= 1800:
        raise RuntimeError("Apple test watchdog must be between 900 and 1800 seconds")
    project, output = project.resolve(), output.resolve()
    try:
        output.mkdir(parents=True, exist_ok=True)
        if any(output.iterdir()):
            raise RuntimeError("Use a fresh Apple evidence directory")
        return _run(project, output, device, os_major, test_timeout, only_testing,
                    capture_counter_trace)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError) as exc:
        raise RuntimeError(f"Invalid or unavailable Apple Simulator evidence: {exc}") from exc


def _run(project, output, device, os_major, test_timeout, only_testing, capture_counter_trace):
    version = _invoke(["xcodebuild", "-version"]).stdout.strip()
    match = re.fullmatch(r"Xcode (\S+)\s+Build version (\S+)", version)
    if not match or int(match[1].split(".")[0]) < 16:
        raise RuntimeError("Xcode 16 or newer is required")
    simctl = ["xcrun", "simctl"]
    # First contact with CoreSimulator can cold-start its services. Keep this
    # budget separate from simulator boot and all XCTest deadlines.
    started = time.monotonic()
    diagnostics = {"timeout_seconds": 240}
    try:
        listing = _invoke([*simctl, "list", "--json"], timeout=diagnostics["timeout_seconds"])
        diagnostics["stderr_bytes"] = len(listing.stderr.encode())
        catalog = json.loads(listing.stdout)
    except RuntimeError as exc:
        if isinstance(exc.__cause__, subprocess.TimeoutExpired):
            # Avoid publishing arbitrary host paths from partial stderr.
            diagnostics["stderr_bytes"] = len(exc.__cause__.stderr or b"")
            diagnostics["timed_out"] = True
        raise
    finally:
        diagnostics["seconds"] = round(time.monotonic() - started, 3)
        (output / "discovery.json").write_text(json.dumps(diagnostics, indent=2) + "\n")
    runtime, model_id = _destination(catalog, device, os_major)
    metadata = {
        "device": device,
        "runtime_identifier": runtime["identifier"],
        "runtime_version": runtime["version"],
        "runtime_build": runtime["buildversion"],
        "xcode_version": match[1],
        "xcode_build": match[2],
        "test_timeout_seconds": test_timeout,
    }
    created = _invoke([*simctl, "create", f"SimParity-{uuid4().hex[:12]}",
                       model_id, runtime["identifier"]])
    # simctl delete accepts broad selectors. Only target our newly returned UUID.
    udid = str(UUID(created.stdout.strip())).upper()
    try:
        metadata["udid"] = udid
        meta_path = output / "apple.json"
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n")
        # A cold hosted simulator can spend several minutes starting services.
        # Keep boot diagnostics even when the subprocess times out.
        with (output / "bootstatus.log").open("w") as log:
            boot = _invoke([*simctl, "bootstatus", udid, "-b"], timeout=420, log=log)
        if boot.returncode:
            raise RuntimeError(f"simctl bootstatus exited {boot.returncode}, see bootstatus.log")
        bundle = output / "Countertop.xcresult"
        with tempfile.TemporaryDirectory(prefix="simparity-dd-") as derived:
            args = [
                "xcodebuild", "test", "-project", str(project / "Countertop.xcodeproj"),
                "-scheme", "Countertop", "-destination", f"platform=iOS Simulator,id={udid}",
                "-parallel-testing-enabled", "NO", "-derivedDataPath", derived,
                *(f"-only-testing:{selector}" for selector in only_testing),
                "-resultBundlePath", str(bundle),
            ]
            with (output / "xcodebuild.log").open("w") as log:
                code = _invoke(args, timeout=test_timeout, log=log).returncode
        metadata["test_exit"] = code
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n")
        if code not in (0, 65) or not (bundle / "Info.plist").is_file():
            raise RuntimeError(f"No usable XCResult (xcodebuild exit {code}), see xcodebuild.log")

        raw = _invoke(["xcrun", "xcresulttool", "get", "test-results", "tests",
                       "--path", str(bundle)]).stdout
        (output / "tests.json").write_text(raw)
        report = json.loads(raw)
        actual, = report["devices"]
        if (actual["platform"] != "iOS Simulator" or actual["deviceId"].upper() != udid
                or actual["modelName"] != device or actual.get("osVersion") != runtime["version"]
                or actual["osBuildNumber"] != runtime["buildversion"]):
            raise RuntimeError("XCResult device does not match the requested simulator")
        try:
            results, failures = parse_results(report)
        except RuntimeError:
            if capture_counter_trace:
                with suppress(OSError, RuntimeError):
                    _capture_counter_trace(simctl, udid, output)
            raise
        if code != (65 if failures else 0):
            raise RuntimeError("XCResult assertions and xcodebuild exit status disagree")
        metadata["failure_messages"] = failures
        metadata["architecture"] = actual["architecture"]
        meta_path.write_text(json.dumps(metadata, indent=2) + "\n")
        if capture_counter_trace:
            _capture_counter_trace(simctl, udid, output)
        return results
    finally:
        # Deletion must succeed. A failed boot can leave the device already shut down.
        with suppress(RuntimeError):
            _invoke([*simctl, "shutdown", udid])
        _invoke([*simctl, "delete", udid])
