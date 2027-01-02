"""Check whether the unchanged IndieHabits app builds on the Apple simulator SDK."""
import argparse
from pathlib import Path
import platform
import plistlib
import re
import shutil
import sys
import tempfile
import time

from . import apple, collect, external, external_apple, indiehabits_journeys_apple, notification_scope, overlay

PIN = {
    "revision": "d61cc25b7cc06243ab3b14578cb468c6ccd9847d",
    "source_sha256": "4054cb7f6359f06dfff5cbf36a7fc017eb67a4f10657aa263566ca10fd9d87a2",
    "source_file_count": 42,
    "build_output": "build",
}
TARGET = "HabitTracker"
BUNDLE_ID = "com.saikatkumardey.indiehabits"


def source_blockers(log: str, checkout: Path) -> list[int]:
    source = re.escape(str(checkout / "HabitTracker/HabitStore.swift"))
    return sorted({int(line) for line in re.findall(
        rf"^{source}:(123|124):\d+: error: assigning a property to itself$", log, re.MULTILINE
    )})


def _reference_environment() -> tuple[str, dict]:
    version, build = external_apple.REFERENCE_XCODE
    arch = platform.machine()
    actual = apple._invoke(["xcodebuild", "-version"]).stdout.strip().splitlines()
    if actual != [f"Xcode {version}", f"Build version {build}"] or arch != external_apple.REFERENCE_ARCHITECTURE:
        raise RuntimeError("IndieHabits requires the pinned Intel Xcode build")
    sdk_command = ["xcrun", "--sdk", "iphonesimulator"]
    sdk = apple._invoke([*sdk_command, "--show-sdk-path"]).stdout.strip()
    sdk_version = apple._invoke([*sdk_command, "--show-sdk-version"]).stdout.strip()
    if not Path(sdk).is_absolute() or not sdk_version:
        raise RuntimeError("Missing Apple Simulator SDK")
    return sdk, {"architecture": arch, "sdk_version": sdk_version, "xcode_version": version, "xcode_build": build}


def _build_product(checkout: Path, work: Path, sdk: str, arch: str, log_path: Path) -> tuple[str, int, list[int], Path]:
    products = work / "products"
    with log_path.open("x") as log:
        code = apple._invoke([
            "xcodebuild", "build", "-project", checkout / "HabitTracker.xcodeproj",
            "-target", TARGET, "-sdk", sdk, "-configuration", "Debug",
            f"SYMROOT={products}", f"OBJROOT={work / 'objects'}", "CODE_SIGNING_ALLOWED=NO",
            f"ARCHS={arch}", f"MODULE_CACHE_DIR={work / 'modules'}",
        ], timeout=600, log=log).returncode
    blockers = source_blockers(log_path.read_text(errors="replace"), checkout)
    product = products / "Debug-iphonesimulator" / f"{TARGET}.app"
    if code == 0:
        with (product / "Info.plist").open("rb") as info:
            plist = plistlib.load(info)
        if (blockers or plist.get("CFBundleIdentifier") != BUNDLE_ID
                or plist.get("CFBundleExecutable") != TARGET or not (product / TARGET).is_file()):
            raise RuntimeError("IndieHabits build evidence disagrees with the expected app")
        outcome = "built"
    elif code == 65 and blockers == [123, 124]:
        outcome = "source_blocked"
    else:
        raise RuntimeError(f"IndieHabits build did not establish a result (exit {code})")
    return outcome, code, blockers, product


def run(checkout: Path, output: Path, *, journey_trial: int | None = None) -> dict:
    started = time.monotonic()
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("IndieHabits evidence must be outside the source checkout")
    output.mkdir(parents=True, exist_ok=False)
    identity = external.verify_checkout(checkout, PIN)
    sdk, profile = _reference_environment()
    sdk_command = ["xcrun", "--sdk", "iphonesimulator"]
    log_path = output / "build.log"
    native = None
    with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-") as scratch:
        work = Path(scratch)
        outcome, code, blockers, product = _build_product(checkout, work, sdk, profile["architecture"], log_path)
        notification_scope.run([*sdk_command, "swiftc", "-sdk", sdk],
                               output / "notification-scope", work / "notification-modules")
        if journey_trial is not None:
            if outcome != "built":
                raise RuntimeError("IndieHabits journeys require an unchanged Apple build")
            native = indiehabits_journeys_apple.run(product, output / "journeys", work, journey_trial)

    if external.verify_checkout(checkout, PIN) != identity:
        raise RuntimeError("IndieHabits source changed during the build")
    result = {
        "schema_version": 1, "kind": "apple-build-reference", "outcome": outcome,
        "paired": False, "journeys": [], "build_exit": code, "self_assignment_lines": blockers,
        "source": {key: PIN[key] for key in ("revision", "source_sha256", "source_file_count")},
        "profile": profile,
        "collection_seconds": round(time.monotonic() - started, 3),
        "sha256": {name: collect.digest((output / name).read_bytes())
                   for name in ("build.log", "notification-scope/result.json")},
    }
    if native is not None:
        result["journeys"] = native["journeys"]
        result["sha256"]["journeys/result.json"] = collect.digest((output / "journeys/result.json").read_bytes())
    collect.write(output / "result.json", result)
    return result


def _simultaneous_dismissal(form: bytes) -> bytes:
    original = b"        .gesture(TapGesture().onEnded{\n"
    if form.count(original) != 1:
        raise RuntimeError("Expected exactly one IndieHabits navigation dismissal gesture")
    return form.replace(original, b"        .simultaneousGesture(TapGesture().onEnded{\n", 1)


def _trace_create(form: bytes, preferences: bytes, *, simultaneous: bool = False) -> tuple[bytes, bytes]:
    def insert_log(source: bytes, anchor: bytes, marker: str, *, before: bool = False) -> bytes:
        if source.count(anchor) != 1:
            raise RuntimeError(f"Expected exactly one IndieHabits trace point for {marker}")
        indent = anchor[:len(anchor) - len(anchor.lstrip())]
        subsystem = indiehabits_journeys_apple.CREATE_TRACE_SUBSYSTEM
        line = indent + f'Logger(subsystem: "{subsystem}", category: "create").notice("{marker}")\n'.encode()
        return source.replace(anchor, line + anchor if before else anchor + line, 1)

    if (form.count(b"import SwiftUI\n") != 1 or preferences.count(b"import Foundation\n") != 1
            or form.count(b"        .gesture(TapGesture().onEnded{\n") != 1):
        raise RuntimeError("Expected exactly one original IndieHabits gesture and set of imports")
    form = form.replace(b"import SwiftUI\n", b"import SwiftUI\nimport OSLog\n", 1)
    form = insert_log(form, b"                    onAdd()\n", "create.action", before=True)
    form = insert_log(form, b"                    dismiss()\n", "create.on-add-returned", before=True)
    dismiss_action = (b"            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), "
                      b"to: nil, from: nil, for: nil)\n")
    form = insert_log(form, dismiss_action, "create.keyboard-dismiss", before=True)
    logged_action = dismiss_action.replace(b"UIApplication.shared", b"let dismissalHandled = UIApplication.shared", 1)
    form = form.replace(dismiss_action, logged_action, 1)
    form = insert_log(form, logged_action, r"create.responder-action-handled=\(dismissalHandled, privacy: .public)")
    preferences = preferences.replace(b"import Foundation\n", b"import Foundation\nimport OSLog\n", 1)
    preferences = insert_log(preferences, b"        if let data = data(forKey: UserDefaults.habitsKey) {\n",
                             "create.preferences-load", before=True)
    set_habits = b"            set(encodedData, forKey: UserDefaults.habitsKey)\n"
    preferences = insert_log(preferences, set_habits, "create.preferences-set", before=True)
    preferences = insert_log(preferences, set_habits, "create.preferences-set-returned")
    return (_simultaneous_dismissal(form) if simultaneous else form), preferences


def _trace_title_focus(form: bytes) -> bytes:
    title = b'"What do you want to get better at?"'
    field = (b'                TextField(isEditing ? habit.title : ' + title
             + b', text: $habit.title)\n')
    if form.count(field) != 1 or form.count(b"import OSLog\n") != 1:
        raise RuntimeError("Expected exactly one title field in the IndieHabits trace")
    trace = indiehabits_journeys_apple.CREATE_TRACE_SUBSYSTEM.encode()
    observers = b""
    for phase, notification in ((b"began", b"textDidBeginEditingNotification"),
                                (b"ended", b"textDidEndEditingNotification")):
        observers += (
            b"                    .onReceive(NotificationCenter.default.publisher(for: UITextField."
            + notification + b")) { event in\n"
            b"                        guard let field = event.object as? UITextField, "
            b"field.placeholder == " + title + b" else { return }\n"
            b'                        Logger(subsystem: "' + trace + b'", category: "create")'
            b'.notice("create.title-focus-' + phase + b'")\n'
            b"                    }\n"
        )
    return form.replace(b"import OSLog\n", b"import OSLog\nimport UIKit\n", 1).replace(
        field, field + observers, 1
    )


def run_gesture_diagnostic(checkout: Path, output: Path, *, trace_create: bool = False,
                           trace_title_focus: bool = False, simultaneous_title_focus: bool = False) -> dict:
    trace_title_focus = trace_title_focus or simultaneous_title_focus
    trace_create = trace_create or trace_title_focus
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("IndieHabits evidence must be outside the source checkout")
    identity = external.verify_checkout(checkout, PIN)
    output.mkdir(parents=True, exist_ok=False)
    ledger = output / "diagnostic.json"
    report = {"kind": "indiehabits-app-gesture-diagnostic", "paired": False, "complete": False,
              "source": PIN["revision"], "source_sha256": identity[0], "samples": {}}
    if simultaneous_title_focus:
        report["kind"] = "indiehabits-simultaneous-title-focus-trace"
    elif trace_title_focus:
        report["kind"] = "indiehabits-title-focus-trace"
    elif trace_create:
        report["kind"] = "indiehabits-original-create-trace"
    collect.write(ledger, report)
    inventory = PIN["build_output"]
    with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-gesture-") as scratch:
        work = Path(scratch)
        source = work / "source"
        shutil.copytree(checkout, source, ignore=shutil.ignore_patterns(".git"))
        if external.source_inventory(source, inventory) != identity:
            raise RuntimeError("IndieHabits diagnostic copy disagrees with the pinned source")
        form = Path("HabitTracker/views/AddHabitView.swift")
        path = source / form
        before = path.read_bytes()
        if trace_create:
            preferences = Path("HabitTracker/Habit.swift")
            original_preferences = (source / preferences).read_bytes()
            modified, traced_preferences = _trace_create(
                before, original_preferences, simultaneous=simultaneous_title_focus,
            )
            if trace_title_focus:
                modified = _trace_title_focus(modified)
            (source / preferences).write_bytes(traced_preferences)
            report["traced_preferences"] = {"path": preferences.as_posix(),
                                            "before_sha256": collect.digest(original_preferences),
                                            "after_sha256": collect.digest(traced_preferences)}
        else:
            modified = _simultaneous_dismissal(before)
        path.write_bytes(modified)
        patched = external.source_inventory(source, inventory)

        sdk, profile = _reference_environment()
        if profile["sdk_version"] != "18.5":
            raise RuntimeError("IndieHabits gesture diagnostic requires the pinned simulator SDK")
        build_log = output / "build.log"
        outcome, _, _, product = _build_product(source, work, sdk, profile["architecture"], build_log)
        if outcome != "built":
            raise RuntimeError("IndieHabits gesture diagnostic requires a built app")
        if external.source_inventory(source, inventory) != patched:
            raise RuntimeError("IndieHabits diagnostic source changed during build")
        report.update(changed_source=form.as_posix(), before_sha256=collect.digest(before),
                      after_sha256=collect.digest(modified), modified_source_sha256=patched[0],
                      executable_sha256=overlay.sha(product / TARGET), build_log_sha256=overlay.sha(build_log),
                      fixture_sha256=overlay.sha(indiehabits_journeys_apple.FIXTURE), profile=profile)
        collect.write(ledger, report)
        for trial in (1, 2, 3):
            folder, trial_work = output / str(trial), work / f"trial-{trial}"
            trial_work.mkdir()
            try:
                indiehabits_journeys_apple.run(product, folder, trial_work, trial, trace_create=trace_create)
            except RuntimeError as error:
                message = str(error).replace(str(work), "<work>").replace(str(output), "<output>")
                print(f"Incomplete IndieHabits gesture trial {trial}: {message[:320]}", file=sys.stderr)
                sample = {"status": "incomplete"}
            else:
                sample = {"status": "collected", "receipt_sha256": overlay.sha(folder / "result.json")}
            report["samples"][str(trial)] = sample
            collect.write(ledger, report)
        if external.source_inventory(source, inventory) != patched:
            raise RuntimeError("IndieHabits diagnostic source changed during collection")
        if overlay.sha(product / TARGET) != report["executable_sha256"]:
            raise RuntimeError("IndieHabits diagnostic product changed during collection")
    if external.verify_checkout(checkout, PIN) != identity:
        raise RuntimeError("Pinned IndieHabits checkout changed during the diagnostic")
    report["complete"] = all(sample["status"] == "collected" for sample in report["samples"].values())
    collect.write(ledger, report)
    return report


def run_create_activation_diagnostic(checkout: Path, output: Path) -> dict:
    """Compare a tap and the fixed press after the same preview dismissal on the unchanged app."""
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("IndieHabits evidence must be outside the source checkout")
    identity = external.verify_checkout(checkout, PIN)
    sdk, profile = _reference_environment()
    if profile["sdk_version"] != "18.5":
        raise RuntimeError("IndieHabits Create activation diagnostic requires the pinned simulator SDK")
    output.mkdir(parents=True, exist_ok=False)
    ledger = output / "diagnostic.json"
    report = {"kind": "indiehabits-create-activation", "paired": False, "complete": False,
              "source": PIN["revision"], "source_sha256": identity[0], "profile": profile, "samples": {}}
    collect.write(ledger, report)
    with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-activation-") as scratch:
        work = Path(scratch)
        log = output / "build.log"
        build, _, _, product = _build_product(checkout, work, sdk, profile["architecture"], log)
        if build != "built" or external.verify_checkout(checkout, PIN) != identity:
            raise RuntimeError("IndieHabits Create activation diagnostic requires the unchanged built app")
        executable = product / TARGET
        report.update(executable_sha256=overlay.sha(executable), build_log_sha256=overlay.sha(log),
                      base_fixture_sha256=overlay.sha(indiehabits_journeys_apple.FIXTURE))
        collect.write(ledger, report)
        for trial, order in enumerate((("press", "tap"), ("tap", "press"), ("press", "tap")), 1):
            trial_output = output / str(trial)
            trial_output.mkdir()
            samples = report["samples"][str(trial)] = {}
            for arm in order:
                folder = trial_output / arm
                arm_work = work / f"trial-{trial}-{arm}"
                arm_work.mkdir()
                try:
                    indiehabits_journeys_apple.run(product, folder, arm_work, trial, create_activation=arm)
                except RuntimeError as error:
                    message = str(error).replace(str(work), "<work>").replace(str(output), "<output>")
                    print(f"Incomplete IndieHabits Create activation trial {trial}, {arm}: {message[:320]}", file=sys.stderr)
                    samples[arm] = {"status": "incomplete"}
                else:
                    samples[arm] = {"status": "collected", "receipt_sha256": overlay.sha(folder / "result.json")}
                collect.write(ledger, report)
        if overlay.sha(executable) != report["executable_sha256"]:
            raise RuntimeError("IndieHabits Create activation diagnostic product changed during collection")
    if external.verify_checkout(checkout, PIN) != identity:
        raise RuntimeError("Pinned IndieHabits checkout changed during the keyboard diagnostic")
    report["complete"] = all(sample["status"] == "collected"
                             for trial in report["samples"].values() for sample in trial.values())
    collect.write(ledger, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--journey-trial", type=int, choices=(1, 2, 3))
    mode.add_argument("--gesture-diagnostic", action="store_true")
    mode.add_argument("--create-trace-diagnostic", action="store_true")
    mode.add_argument("--title-focus-diagnostic", action="store_true")
    mode.add_argument("--simultaneous-title-focus-diagnostic", action="store_true")
    mode.add_argument("--create-activation-diagnostic", action="store_true")
    args = parser.parse_args()
    try:
        if args.create_activation_diagnostic:
            return 0 if run_create_activation_diagnostic(args.checkout, args.out)["complete"] else 2
        if (args.gesture_diagnostic or args.create_trace_diagnostic or args.title_focus_diagnostic
                or args.simultaneous_title_focus_diagnostic):
            result = run_gesture_diagnostic(
                args.checkout, args.out, trace_create=args.create_trace_diagnostic,
                trace_title_focus=args.title_focus_diagnostic,
                simultaneous_title_focus=args.simultaneous_title_focus_diagnostic,
            )
            return 0 if result["complete"] else 2
        result = run(args.checkout, args.out, journey_trial=args.journey_trial)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Incomplete IndieHabits build reference: {error}", file=sys.stderr)
        return 2
    return int(args.journey_trial is not None and any(
        journey["result"] != "pass" for journey in result["journeys"].values()
    ))


if __name__ == "__main__":
    sys.exit(main())
