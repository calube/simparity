"""Replay the reduced Create gesture fixture on the pinned IndieHabits Linux runtime."""

import argparse
from pathlib import Path
import platform
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from experiments.external.indiehabits import trace_uikit
from . import collect, diagnose_indiehabits_create as fixture, indiehabits_journeys_linux as linux, overlay


SUITE = "CreateGestureUITests"
HOST = "CountertopUITests"
TRACE = re.compile(r"\bcreate\.(action|dismiss) scope=(content|navigation|simultaneous)(?=\s|$)")
ADD_TRACE = re.compile(r"\[org\.simparity\.tap-diagnostic:create\] create\.add$", re.MULTILINE)
FIELD_FAILURE = re.compile(r"^create\.setup field_exists=(true|false) field_hittable=false$", re.MULTILINE)
PROCESS = r"^.*?\bCountertop\[(\d+):[\da-fA-F]+\] "
KEYBOARD = re.compile(PROCESS + r"isim: keyboard (shown \([^\n]+\)|hidden)$", re.MULTILINE)
ROUTING = re.compile(PROCESS + r"simparity\.touch (.+)$", re.MULTILINE)
DELIVERY = re.compile(PROCESS + r"simparity\.delivery notifications=(\d+) cancels=([01]) "
                      r"cancelled=([01]) view_ended=([01])(?: forced=([01]))?$", re.MULTILINE)
ROUTING_BEGIN = re.compile(r"begin x=(-?[0-9.]+) y=(-?[0-9.]+) hit=(\S+) control=(\S+)")
ROUTING_TAP = re.compile(r"(admitted|excluded|overridden) view=(\S+) tap=(\S+) above_control=([01])")
ROUTING_END = re.compile(r"end admitted_recognizers=(\d+)")


def replay(folder: Path, method: str, scope: str, code: int) -> dict:
    root = ET.parse(folder / "xctest.xml").getroot()
    groups = root.findall("./testsuite")
    cases = root.findall("./testsuite/testcase")
    collect.require(root.tag == "testsuites" and root.get("name") == f"{HOST}.xctest"
                    and len(groups) == len(cases) == 1 and groups[0].get("name") == SUITE
                    and cases == root.findall(".//testcase"), "Unexpected Create diagnostic inventory")
    case, = cases
    messages = case.findall("failure")
    collect.require(case.get("classname") == f"{HOST}.{SUITE}" and case.get("name") == method
                    and len(messages) <= 1 and list(case) == messages and root.findall(".//failure") == messages
                    and all(x.get("tests") == "1" and x.get("skipped") == "0"
                            and x.get("failures") == str(len(messages)) for x in (root, groups[0]))
                    and code == len(messages), "Unexpected Create diagnostic inventory or exit status")
    failures = {method: [item.get("message", "") for item in messages]} if messages else {}
    collect.require(not failures or failures[method][0].endswith(fixture.ASSERTION),
                    "Create diagnostic stopped before its button assertion")
    log = (folder / "xctest.log").read_text(errors="replace")
    events = list(linux.TEST_CASE.finditer(log))
    classname = f"{HOST}.{SUITE}"
    verdict = "failed" if failures else "passed"
    collect.require([event.groups() for event in events] ==
                    [(classname, method, "started"), (classname, method, verdict)],
                    "Create diagnostic console disagrees with XCTest")
    started, finished = events
    callbacks = list(TRACE.finditer(log))
    collect.require(all(started.end() < event.start() < finished.start() for event in callbacks),
                    "Create diagnostic callback outside the named XCTest")
    traces = [event.groups() for event in callbacks]
    actions = traces.count(("action", scope))
    dismissals = traces.count(("dismiss", scope))
    collect.require(dismissals >= 1 and not any(other != scope for _, other in traces)
                    and (messages or actions == 1), "Create diagnostic trace disagrees with XCTest")
    return {"result": "fail" if messages else "pass", "dismissals": dismissals, "create_actions": actions}


def incomplete(folder: Path, method: str) -> dict:
    result = {"result": "incomplete"}
    try:
        log = (folder / "xctest.log").read_text(errors="replace")
    except OSError:
        return result
    cases = list(linux.TEST_CASE.finditer(log))
    classname = f"{HOST}.{SUITE}"
    if [event.groups() for event in cases] != [(classname, method, "started"), (classname, method, "failed")]:
        return result
    started, finished = cases
    markers = list(FIELD_FAILURE.finditer(log))
    if len(markers) != 1:
        return result
    marker, = markers
    callbacks = list(ADD_TRACE.finditer(log))
    if (started.end() < marker.start() < finished.start()
            and all(started.end() < callback.start() < finished.start() for callback in callbacks)):
        result["add"] = {"actions": sum(callback.start() < marker.start() for callback in callbacks),
                         "field_exists": marker[1] == "true", "field_hittable": False}
    return result


def replay_routing(log: str, scope: str) -> dict:
    message = "Missing or ambiguous Create routing trace"
    cases = list(linux.TEST_CASE.finditer(log))
    collect.require(len(cases) == 2, message)
    start, finish = cases
    body = log[start.end():finish.start()]
    bounded = body
    action = next((event for event in TRACE.finditer(body) if event[1] == "action"), None)
    if action:
        action_line = body[body.rfind("\n", 0, action.start()) + 1:action.end()]
        action_process = re.fullmatch(PROCESS + r".*\bcreate\.action scope=" + re.escape(scope), action_line)
        collect.require(action_process is not None, message)
        bounded = body[:action.start()]
    keyboard = list(KEYBOARD.finditer(bounded))
    collect.require(len(keyboard) >= 2, message)
    shown, hidden = keyboard[-2:]
    pid = hidden[1]
    collect.require(shown[2].startswith("shown ") and hidden[2] == "hidden" and shown[1] == pid
                    and (not action or action_process[1] == pid), message)
    dismissals = re.findall(PROCESS + rf".*\bcreate\.dismiss scope={re.escape(scope)}$",
                            body[shown.end():hidden.start()], re.MULTILINE)
    collect.require(dismissals == [pid], message)
    press = bounded[hidden.end():]
    events = list(ROUTING.finditer(press))
    collect.require(len(events) >= 2 and len(events) == press.count("simparity.touch ")
                    and all(event[1] == pid for event in events), message)
    begin = ROUTING_BEGIN.fullmatch(events[0][2])
    end = ROUTING_END.fullmatch(events[-1][2])
    taps = [ROUTING_TAP.fullmatch(event[2]) for event in events[1:-1]]
    collect.require(begin is not None and end is not None and all(taps), message)
    result = {"hit": begin[3], "control": begin[4], "point": [float(begin[1]), float(begin[2])],
              "admitted": [], "excluded": [], "admitted_recognizers": int(end[1])}
    for tap in taps:
        result.setdefault(tap[1], []).append({"view": tap[2], "tap": tap[3], "above_control": tap[4] == "1"})
    collect.require(len(result["admitted"]) <= result["admitted_recognizers"], message)
    if "simparity.delivery " in body:
        delivery = list(DELIVERY.finditer(body))
        collect.require(len(delivery) == body.count("simparity.delivery ") == 1, "Missing or ambiguous delivery trace")
        event, = delivery
        collect.require(event[1] == pid and event.start() >= hidden.end() + events[-1].end()
                        and (event[4], event[5]) != ("1", "1")
                        and (event[6], event[3]) != ("1", "0"), "Inconsistent delivery trace")
        result["delivery"] = {"notifications": int(event[2]), "cancels": event[3] == "1",
                              "cancelled": event[4] == "1", "view_ended": event[5] == "1"}
        if event[6] is not None:
            result["delivery"]["forced"] = event[6] == "1"
    return result


def validate_admission(route: dict, scope: str) -> None:
    message = "Unexpected Create touch or recognizer admission"
    ancestor = {"view": "SwiftUI._SUIGestureView", "tap": "UITapGestureRecognizer", "above_control": True}
    collect.require(route["hit"] == route["control"] == "SwiftUI._SUIControl"
                    and route["point"] == [350.5, 91.0]
                    and route["excluded"] == []
                    and route["admitted"] == ([] if scope == "content" else [ancestor])
                    and route.get("overridden", []) == ([ancestor] if scope == "navigation" else []), message)


def validate_cancellation(delivery: dict, scope: str) -> None:
    forced = scope == "navigation"
    collect.require(delivery.get("forced") is forced and delivery.get("cancels") is forced,
                    "Unexpected Create cancellation assignment")


def run(runtime: Path, tools: Path, output: Path, *, routing_source: Path | None = None) -> dict:
    collect.require(platform.machine() == "x86_64" and platform.system() == "Linux",
                    "Create diagnostic requires x86_64 Linux")
    runtime, tools, output = (p.resolve() for p in (runtime, tools, output))
    collect.require(not any(output.is_relative_to(p) for p in (runtime, tools, collect.ROOT/"Countertop")),
                    "Evidence must be outside runtime and source directories")
    env, profile = linux._environment(tools, runtime)
    binaries = {name: overlay.sha(runtime/name) for name in linux.RUNTIME_FILES}
    build = collect.read(runtime.parent/"build.json")
    linux._check_build(build, runtime.parent/"abi.log", profile, binaries)
    output.mkdir(parents=True, exist_ok=False)
    report = {"kind": "indiehabits-linux-create-diagnostic", "paired": False,
              "complete": False, "profile": profile, "runtime": build, "samples": {}}
    path = output / "diagnostic.json"
    collect.write(path, report)
    if routing_source is None:
        _collect(runtime, output, env, report)
    else:
        report["kind"] = "indiehabits-linux-create-cancellation"
        collect.write(path, report)
        with TemporaryDirectory(prefix="simparity-linux-routing-") as scratch:
            measured, trace = trace_uikit.instrument(routing_source, runtime, Path(scratch), output, env)
            report["routing"] = trace
            collect.write(path, report)
            _collect(measured, output, env, report)
            expected = dict(binaries)
            expected[trace_uikit.UIKIT_FILE] = trace["instrumented_uikit_sha256"]
            collect.require({k: overlay.sha(measured/k) for k in expected} == expected,
                            "Linux Create routing runtime changed")
    collect.require({k: overlay.sha(runtime/k) for k in binaries} == binaries, "Create diagnostic runtime changed")
    report["complete"] = all(row["result"] != "incomplete" for trial in report["samples"].values() for row in trial.values())
    collect.write(path, report)
    return report


def _collect(runtime: Path, output: Path, env: dict, report: dict) -> None:
    path = output / "diagnostic.json"
    for trial in range(1, 4):
        dest = output / str(trial)
        dest.mkdir()
        with TemporaryDirectory(prefix="simparity-linux-create-") as scratch:
            work = Path(scratch)
            host = work/"Countertop"
            identity = fixture.prepare(host)
            collect.require(report.setdefault("fixture", identity) == identity,
                            "Create diagnostic fixture changed during collection")
            env["XDG_CACHE_HOME"] = str(work/"cache")
            products = work/"products"
            for target in ("Countertop", HOST):
                command = [runtime/"bin/isim", "build", "-project", "Countertop.xcodeproj",
                           "-target", target, "-configuration", "Debug", "-o", products]
                collect.require(linux._run(command, host, env, dest/f"{target}.log", 180) == 0,
                                f"Linux Create diagnostic could not build {target}")
            app = products/"Countertop.app"
            tests = products/f"{HOST}.xctest"
            collect.require(app.is_dir() and tests.is_dir(), "Create diagnostic build products missing")
            sample = {}
            for method, scope in zip(fixture.METHODS, fixture.SCOPES, strict=True):
                folder, state = dest/scope, work/scope
                folder.mkdir()
                state.mkdir()
                command = [runtime/"bin/isim-runtime", "--root", runtime/"sdk",
                           runtime/"sdk/usr/bin/xctest", tests]
                arm = dict(env, ISIM_DATA=str(state), ISIM_XCUI_APPS=str(app), ISIM_XCUI_TARGET_APP=str(app),
                           ISIM_XCTEST_ONLY=f"{HOST}/{SUITE}/{method}", ISIM_XCTEST_JUNIT=str(folder/"xctest.xml"))
                try:
                    code = linux._run(command, folder, arm, folder/"xctest.log", 140)
                    observation = replay(folder, method, scope, code)
                    if "routing" in report:
                        route = replay_routing((folder / "xctest.log").read_text(errors="replace"), scope)
                        validate_admission(route, scope)
                        collect.require("delivery" in route, "Missing Create touch delivery trace")
                        validate_cancellation(route["delivery"], scope)
                        observation["routing"] = route
                    sample[scope] = observation
                except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as error:
                    sample[scope] = incomplete(folder, method)
                    print(f"Incomplete trial {trial} {scope}: {str(error).replace(str(work), 'work')}", file=sys.stderr)
                report["samples"][str(trial)] = sample
                collect.write(path, report)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "tools", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--routing-source", type=Path)
    args = parser.parse_args()
    try:
        return 0 if run(args.runtime, args.tools, args.out, routing_source=args.routing_source)["complete"] else 2
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Incomplete Linux Create diagnostic: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
