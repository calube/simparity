"""Run the two IndieHabits journeys in separate Apple simulator containers."""

from contextlib import closing, suppress
import json
import math
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import stat
import tempfile
import time
from uuid import UUID, uuid4
from xml.parsers.expat import ExpatError

from . import apple, collect, external_apple as reference, overlay


FIXTURE = reference.ROOT / "experiments/external/indiehabits/IndieHabitsUITests.swift"
METHODS = {"save": "testSaveThenRelaunch", "completion": "testCompletionThenRelaunch"}
COUNTS = {"save": [0, 1, 1], "completion": [1, 0, 1, 1]}
TITLES = {"save": "SimParitySave", "completion": "SimParityComplete"}
LAUNCHES = {"save": 2, "completion": 3}
SUITE = "IndieHabitsUITests"
BUNDLE = "IndieHabits.xcresult"
BUNDLE_ID = "com.saikatkumardey.indiehabits"
CREATE_TRACE_SUBSYSTEM = "org.simparity.indiehabits-create"
APP_ACTION = re.compile(
    rf"^ +t = +\d+\.\d+s +(Open|Launch|Terminate) {re.escape(BUNDLE_ID)}(?::\d+)?$",
    re.MULTILINE,
)


def persistence_failure(journey: str, counts: list[int]) -> str:
    return f'XCTAssertEqual failed: ("{counts}") is not equal to ("{COUNTS[journey]}") - indiehabits.{journey}'


def _saved_title_diagnostic(simctl: list[str], device: str, title: str) -> dict:
    try:
        container = Path(apple._invoke(
            [*simctl, "get_app_container", device, BUNDLE_ID, "data"], timeout=20,
        ).stdout.strip())
        parent = (Path.home() / "Library/Developer/CoreSimulator/Devices" / device
                  / "data/Containers/Data/Application").resolve()
        if not container.is_absolute() or container.resolve().parent != parent:
            return {"status": "unexpected_container"}
        preferences = container / "Library/Preferences" / f"{BUNDLE_ID}.plist"
        if not preferences.is_file():
            return {"status": "missing_preferences"}
        if (not preferences.resolve().is_relative_to(container.resolve())
                or preferences.stat().st_size > 1024 * 1024):
            return {"status": "unreadable_preferences"}
        data = plistlib.loads(preferences.read_bytes()).get("habits")
        if data is None:
            return {"status": "missing_habits"}
        habits = json.loads(data)
        if not isinstance(habits, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("title"), str) for row in habits
        ):
            return {"status": "unreadable_preferences"}
        return {"status": "observed", "saved_title_count": sum(row["title"] == title for row in habits)}
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, plistlib.InvalidFileException):
        return {"status": "unreadable_preferences"}


def _registered_executable_matches(path: str, product: Path, device: str) -> bool | None:
    container = Path(path.strip())
    if not container.is_absolute():
        return None
    try:
        parent = (Path.home() / "Library/Developer/CoreSimulator/Devices" / device
                  / "data/Containers/Bundle/Application").resolve()
        container = container.resolve()
        if container.parent.parent != parent or container.name != product.name:
            return None
        executable = plistlib.loads((product / "Info.plist").read_bytes())["CFBundleExecutable"]
        if not isinstance(executable, str) or Path(executable).name != executable:
            return None
        installed = container / executable
        if installed.is_symlink() or not installed.is_file():
            return None
        return overlay.sha(installed) == overlay.sha(product / executable)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, plistlib.InvalidFileException):
        return None


def _install_placement(device: str, product: Path) -> dict:
    receipt = {"device": device, "status": "unavailable", "executable_matches_build": None}
    parent = (Path.home().resolve() / "Library/Developer/CoreSimulator/Devices" / device
              / "data/Containers/Bundle/Application")
    try:
        if parent.resolve() != parent:
            return receipt
        matches = []
        with os.scandir(parent) as containers:
            for index, entry in enumerate(containers):
                if index >= 128:
                    return receipt
                if not entry.is_dir(follow_symlinks=False):
                    continue
                bundle = Path(entry.path) / product.name
                if not bundle.is_symlink() and bundle.is_dir():
                    matches.append(bundle)
        if not matches:
            return {**receipt, "status": "absent"}
        if len(matches) != 1:
            return {**receipt, "status": "ambiguous"}
        bundle, = matches
        info = bundle / "Info.plist"
        if info.is_symlink() or not info.is_file() or info.stat().st_size > 1024 * 1024:
            return receipt
        if plistlib.loads(info.read_bytes()).get("CFBundleIdentifier") != BUNDLE_ID:
            return receipt
        return {**receipt, "status": "present",
                "executable_matches_build": _registered_executable_matches(str(bundle), product, device)}
    except (OSError, RuntimeError, ValueError, AttributeError, plistlib.InvalidFileException, ExpatError):
        return receipt


def _installer_diagnostic(device: str, product: Path) -> dict:
    logs = Path.home().resolve() / "Library/Logs/CoreSimulator" / device / "MobileInstallation"
    bundle = re.compile(rf"(?<![\w.-]){re.escape(BUNDLE_ID)}(?![\w.-])")
    stages = (
        ("Installing <MIInstallableBundle ID=", "installing"),
        ("Added pending LS operation <MILaunchServicesRegisterOperation:", "registration_queued"),
        ("Install Successful for (", "completed"),
        ("Removing operation after LS save: <MILaunchServicesRegisterOperation:", "registration_committed"),
        ("<err>", "error"),
    )
    events = []
    readable = truncated = False
    if logs.resolve() == logs:
        for name in ("mobile_installation.log.1", "mobile_installation.log.0"):
            try:
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(logs / name, flags), "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    limit = 256 * 1024
                    start = max(0, info.st_size - limit)
                    stream.seek(start)
                    lines = stream.read(limit).decode(errors="replace").splitlines()
                readable = True
            except OSError:
                continue
            truncated |= bool(start)
            for line in lines[1 if start else 0:]:
                if "Install of " in line and f'/{product.name}"' in line:
                    events.append("requested")
                elif bundle.search(line):
                    events.extend(stage for marker, stage in stages if marker in line)
    status = "observed" if events else "no_matching_entries" if readable else "unavailable"
    return {"device": device, "status": status, "truncated": truncated or len(events) > 32, "events": events[-32:]}


def _native_actions(bundle: Path, bundle_id: str) -> list[str]:
    database = (bundle / "database.sqlite3").absolute().as_uri()
    titles = tuple(f"{action} {bundle_id}" for action in ("Open", "Launch", "Terminate"))
    try:
        with closing(sqlite3.connect(database + "?mode=ro&immutable=1", uri=True)) as connection:
            connection.execute("PRAGMA trusted_schema = OFF")
            rows = connection.execute("""
                SELECT activity.title, test.rowid
                FROM Activities AS activity
                LEFT JOIN Activities AS parent ON parent.rowid = activity.parent_fk
                LEFT JOIN TestCaseRuns AS test ON test.rowid = COALESCE(activity.testCaseRun_fk, parent.testCaseRun_fk)
                WHERE activity.title IN (?, ?, ?) OR activity.title GLOB ?
                ORDER BY activity.startTime, activity.rowid
            """, (*titles, titles[-1] + ":[0-9]*")).fetchall()
    except sqlite3.DatabaseError as error:
        raise RuntimeError("Cannot read IndieHabits native launch activities") from error
    if any(owner is None for _, owner in rows):
        raise RuntimeError("IndieHabits native launch activity has no XCTest owner")
    return [title.split(" ", 1)[0] for title, _ in rows]


def replay(archive: Path, journey: str, device: str, runtime: dict, exit_code: int) -> str:
    report = collect.read(archive / "tests.json")
    profile = {"platform": "iOS Simulator", "modelName": reference.DEVICE,
               "osVersion": runtime["version"], "osBuildNumber": runtime["buildversion"],
               "architecture": reference.REFERENCE_ARCHITECTURE}
    devices = report["devices"]
    if (len(devices) != 1 or devices[0]["deviceId"].upper() != device
            or any(devices[0].get(key) != value for key, value in profile.items())):
        raise RuntimeError("Unexpected IndieHabits XCResult device")
    method = METHODS[journey]
    identifier = f"{SUITE}/{method}"
    identities = list(reference._test_identifiers(report["testNodes"]))
    outcomes, failures = apple.parse_results(report)
    if identities != [identifier] or set(outcomes) != {method} or outcomes[method] not in ("pass", "fail"):
        raise RuntimeError("Incomplete IndieHabits XCTest inventory")
    if exit_code != (65 if failures else 0):
        raise RuntimeError("IndieHabits XCTest disagrees with xcodebuild exit status")
    if failures:
        messages = [re.sub(r"^\w+\.swift:\d+: ", "", message.rstrip()) for message in failures[method]]
        if (len(messages) != 1 or not messages[0].startswith("XCTAssertEqual failed: ")
                or not messages[0].endswith(f" - indiehabits.{journey}")):
            raise RuntimeError("IndieHabits test stopped before its persistence assertion")

    attachments = archive / "attachments"
    observations = []
    for test in collect.read(attachments / "manifest.json"):
        for item in test["attachments"]:
            name = item["suggestedHumanReadableName"]
            if not name.startswith("IndieHabits_"):
                continue
            filename = item["exportedFileName"]
            if (test["testIdentifier"].removesuffix("()") != identifier
                    or not name.endswith(f".{journey}") or item["deviceId"].upper() != device
                    or Path(filename).name != filename or Path(filename).suffix != ".json"):
                raise RuntimeError("Unexpected IndieHabits observation identity")
            path = attachments / filename
            if path.is_symlink() or not path.is_file():
                raise RuntimeError("Missing regular IndieHabits observation")
            observations.append(collect.read(path))
    if len(observations) != 1:
        raise RuntimeError("Expected one IndieHabits observation")
    counts, = observations
    expected = COUNTS[journey]
    if (not isinstance(counts, list) or len(counts) != len(expected)
            or any(type(count) is not int or count < 0 for count in counts)):
        raise RuntimeError("Invalid IndieHabits persistence observations")
    if (counts == expected) != (outcomes[method] == "pass"):
        raise RuntimeError("IndieHabits observations disagree with XCTest")
    if failures and messages[0] != persistence_failure(journey, counts):
        raise RuntimeError("IndieHabits assertion disagrees with the captured persistence counts")
    actions = APP_ACTION.findall((archive / "xcodebuild.log").read_text(errors="replace"))
    if actions != ["Open", "Launch"] + ["Terminate", "Open", "Launch"] * (LAUNCHES[journey] - 1):
        raise RuntimeError("Incomplete IndieHabits launch and relaunch evidence")
    bundle = archive / BUNDLE
    reference.verify_xcresult(bundle)
    native_profile = {"device": reference.DEVICE, "architecture": reference.REFERENCE_ARCHITECTURE,
                      "os": runtime["version"], "build": runtime["buildversion"]}
    reference.verify_native_outcome(bundle, f"{identifier}()", device, native_profile, outcomes[method])
    if _native_actions(bundle, BUNDLE_ID) != actions:
        raise RuntimeError("IndieHabits native launch activities disagree with the XCTest console")
    return outcomes[method]


def _capture_create_trace(simctl: list[str], device: str, folder: Path) -> bool:
    path = folder / "create-trace.log"
    code = None
    baseline = False
    with suppress(OSError, RuntimeError):
        code = reference._log([
            *simctl, "spawn", device, "log", "show", "--style", "compact",
            "--predicate", f'subsystem == "{CREATE_TRACE_SUBSYSTEM}"',
        ], path, 30)
        baseline = code == 0 and b"create.preferences-load" in path.read_bytes()
    with suppress(OSError):
        collect.write(folder / "create-trace.json", {"device": device, "exit": code, "baseline": baseline})
    return baseline


def _keyboard_probe(source: bytes, arm: str) -> bytes:
    preview = (b"            if let keyboardTop = try Self.onscreenKeyboardTop("
               b"in: beforeDismissal, within: viewport) {\n")
    press = (b'            try onlyVisible(app.buttons.matching(identifier: "Create"),\n'
             b'                                description: "Create").press(forDuration: 0.12)\n')
    if arm not in ("control", "visible") or source.count(preview) != 1 or source.count(press) != 1:
        raise RuntimeError("Expected one IndieHabits keyboard preview site and a known arm")
    skip_preview = b"true" if arm == "visible" else b"false"
    observation = (
        b"            let skipKeyboardPreview = " + skip_preview + b"\n"
        b"            let keyboardTop = try Self.onscreenKeyboardTop(in: beforeDismissal, within: viewport)\n"
        b"            guard keyboardTop != nil else {\n"
        b'                throw ObservationError.invalid("The keyboard was not visible before Create")\n'
        b"            }\n"
        b"            if let keyboardTop, !skipKeyboardPreview {\n"
    )
    observed_press = (
        b'            let createButton = try onlyVisible(app.buttons.matching(identifier: "Create"),\n'
        b'                                               description: "Create")\n'
        b"            let atCreate = app.debugDescription\n"
        b'            defer { retainHierarchy(atCreate, named: "diagnostic-indiehabits-keyboard-at-create") }\n'
        b"            let visibleAtCreate = try Self.onscreenKeyboardTop(in: atCreate, within: app.frame) != nil\n"
        b"            guard visibleAtCreate == skipKeyboardPreview else {\n"
        b'                throw ObservationError.invalid("The keyboard state changed before Create")\n'
        b"            }\n"
        b"            createButton.press(forDuration: 0.12)\n"
    )
    return source.replace(preview, observation, 1).replace(press, observed_press, 1)


def _keyboard_observation(attachments: Path, device: str) -> Path:
    matches = []
    identifier = f"{SUITE}/{METHODS['completion']}"
    for test in collect.read(attachments / "manifest.json"):
        for item in test["attachments"]:
            if not item["suggestedHumanReadableName"].startswith("diagnostic-indiehabits-keyboard-at-create_"):
                continue
            filename = item["exportedFileName"]
            if (test["testIdentifier"].removesuffix("()") != identifier
                    or item["deviceId"].upper() != device
                    or Path(filename).name != filename or Path(filename).suffix != ".txt"):
                raise RuntimeError("Unexpected IndieHabits keyboard observation identity")
            path = attachments / filename
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                raise RuntimeError("Missing regular IndieHabits keyboard observation")
            matches.append(path)
    if len(matches) != 1:
        raise RuntimeError("Expected one IndieHabits keyboard observation before Create")
    return matches[0]


def run(product: Path, output: Path, work: Path, trial: int, *, trace_create: bool = False,
        keyboard_probe: str | None = None) -> dict:
    """Collect unpaired XCTest evidence for an already verified application build."""
    fixture = FIXTURE.read_bytes()
    methods = METHODS
    if keyboard_probe is not None:
        fixture = _keyboard_probe(fixture, keyboard_probe)
        methods = {"completion": METHODS["completion"]}
    output.mkdir()
    host = work / "host"
    shutil.copytree(reference.ROOT / "Countertop", host)
    (host / "CountertopUITests" / FIXTURE.name).write_bytes(fixture)
    simctl = ["xcrun", "simctl"]
    listing = apple._invoke([*simctl, "list", "--json"], timeout=240)
    runtime, model = apple._destination(
        json.loads(listing.stdout), reference.DEVICE, 18, runtime_pin=reference.REFERENCE_RUNTIME,
    )
    outcomes = {}
    journey_error = None
    traced_journeys = set()
    compiled = False
    for journey, method in methods.items():
        folder = output / journey
        folder.mkdir()
        sim = apple._invoke([*simctl, "create", f"IndieHabits-{uuid4().hex[:12]}", model, runtime["identifier"]])
        device = str(UUID(sim.stdout.strip())).upper()
        try:
            boot_log = folder / "boot.log"
            boot_timeout = 420
            boot_started = time.monotonic()
            boot = reference._log([*simctl, "bootstatus", device, "-b"], boot_log, boot_timeout)
            if boot or "Data Migration Failed" in boot_log.read_text(errors="replace"):
                raise RuntimeError("IndieHabits simulator failed to boot")
            registry_exit = None
            try:
                remaining = boot_timeout - (time.monotonic() - boot_started)
                if remaining <= 0:
                    raise RuntimeError("IndieHabits boot budget expired before the app registry check")
                with tempfile.TemporaryFile(mode="w+") as capture:
                    registry_exit = apple._invoke(
                        [*simctl, "listapps", device], timeout=remaining, log=capture,
                    ).returncode
                if registry_exit:
                    raise RuntimeError("IndieHabits simulator app registry check failed")
            finally:
                collect.write(folder / "app-registry.json", {"exit": registry_exit})
            try:
                if reference._log([*simctl, "install", device, product], folder / "install.log", 120):
                    raise RuntimeError("IndieHabits simulator install failed")
            except RuntimeError as error:
                with suppress(OSError, RuntimeError):
                    collect.write(folder / "install-placement.json", _install_placement(device, product))
                registration = {"lookup_exit": None, "executable_matches_build": None}
                with suppress(RuntimeError), tempfile.TemporaryFile(mode="w+") as capture:
                    registration["lookup_exit"] = apple._invoke(
                        [*simctl, "get_app_container", device, BUNDLE_ID, "app"], timeout=20, log=capture,
                    ).returncode
                    if registration["lookup_exit"] == 0:
                        capture.seek(0)
                        registration["executable_matches_build"] = _registered_executable_matches(
                            capture.read(4096), product, device,
                        )
                collect.write(folder / "install-registration.json", registration)
                with suppress(OSError, RuntimeError):
                    collect.write(folder / "install-stages.json", _installer_diagnostic(device, product))
                if journey_error is None:
                    journey_error = error
                continue
            command = [
                "-project", host / "Countertop.xcodeproj", "-scheme", "Countertop",
                "-destination", f"platform=iOS Simulator,id={device}", "-parallel-testing-enabled", "NO",
                "-derivedDataPath", work / "test-derived", f"MODULE_CACHE_DIR={work / 'test-modules'}",
            ]
            remaining = 900
            if not compiled:
                started = time.monotonic()
                if reference._log(["xcodebuild", "build-for-testing", *command], folder / "test-build.log", remaining):
                    raise RuntimeError("IndieHabits test host did not build")
                remaining -= math.ceil(time.monotonic() - started)
                if remaining <= 0:
                    raise RuntimeError("IndieHabits test host exhausted the XCTest budget")
                compiled = True
            bundle = folder / BUNDLE
            try:
                code = reference._log([
                    "xcodebuild", "test-without-building", *command,
                    f"-only-testing:CountertopUITests/{SUITE}/{method}", "-resultBundlePath", bundle,
                ], folder / "xcodebuild.log", remaining)
            finally:
                if trace_create and _capture_create_trace(simctl, device, folder):
                    traced_journeys.add(journey)
            if code not in (0, 65) or not (bundle / "Info.plist").is_file():
                raise RuntimeError(f"No usable IndieHabits XCResult (xcodebuild exit {code})")
            (folder / "tests.json").write_text(apple._invoke([
                "xcrun", "xcresulttool", "get", "test-results", "tests", "--path", bundle,
            ]).stdout)
            apple._invoke(["xcrun", "xcresulttool", "export", "attachments",
                           "--path", bundle, "--output-path", folder / "attachments"])
            collect.write(folder / "saved-title-diagnostic.json",
                          _saved_title_diagnostic(simctl, device, TITLES[journey]))
            if keyboard_probe is not None:
                snapshot = _keyboard_observation(folder / "attachments", device)
                collect.write(folder / "keyboard-probe.json", {
                    "arm": keyboard_probe, "device": device, "filename": snapshot.name,
                    "sha256": overlay.sha(snapshot),
                })
            try:
                result = replay(folder, journey, device, runtime, code)
            except RuntimeError as error:
                if journey_error is None:
                    journey_error = error
            else:
                outcomes[journey] = {"device": device, "exit": code, "result": result}
        finally:
            with suppress(RuntimeError):
                apple._invoke([*simctl, "shutdown", device])
            apple._invoke([*simctl, "delete", device])
    if journey_error is not None:
        raise journey_error
    if trace_create and traced_journeys != set(methods):
        raise RuntimeError("IndieHabits Create trace is missing a simulator launch baseline")
    if len({outcome["device"] for outcome in outcomes.values()}) != len(methods):
        raise RuntimeError("Reused IndieHabits simulator")
    receipt = {
        "trial": trial, "profile": {"device": reference.DEVICE, "os": runtime["version"],
                                    "build": runtime["buildversion"]},
        "fixture_sha256": collect.digest(fixture), "journeys": outcomes,
        "sha256": {file.relative_to(output).as_posix(): overlay.sha(file)
                   for file in sorted(output.rglob("*"))
                   if file.is_file() and BUNDLE not in file.relative_to(output).parts},
    }
    if keyboard_probe is not None:
        receipt["diagnostic"] = keyboard_probe
    collect.write(output / "result.json", receipt)
    return receipt
