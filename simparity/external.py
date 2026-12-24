"""Run pinned, unchanged third-party app journeys on the Linux candidate.

This adapter deliberately stops at a Linux result.  A passing journey remains
an unverified candidate until an Apple collection with the same manifest and
source revision is compared with it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import tempfile
import time

from . import overlay
from .linux import version_line


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
SHA = re.compile(r"[0-9a-f]{40}")
VIEW_LINE = re.compile(r"^( *)\S+ \([^)]*\)(?: (hidden)(?= |$))?")


class JourneyFailure(RuntimeError):
    """A journey ran but its declared observation was not present."""


def load_manifest(path: Path) -> dict:
    value = json.loads(path.read_text())
    required = {
        "schema_version", "id", "upstream", "revision", "source_sha256", "source_file_count",
        "project", "scheme", "app", "build_output", "device", "os_major", "journeys",
    }
    if not isinstance(value, dict) or set(value) != required or value["schema_version"] != 1:
        raise ValueError("Unexpected external-app manifest schema")
    if (not isinstance(value["id"], str) or not value["id"]
            or not isinstance(value["upstream"], str)
            or not value["upstream"].startswith("https://github.com/")
            or not isinstance(value["revision"], str) or not SHA.fullmatch(value["revision"])
            or not isinstance(value["source_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["source_sha256"])
            or not isinstance(value["source_file_count"], int) or value["source_file_count"] < 1
            or value["device"] != "iphone15" or value["os_major"] != 18):
        raise ValueError("External app identity or device profile is not pinned")
    for key in ("project", "scheme", "app", "build_output"):
        item = value[key]
        if (not isinstance(item, str) or not item or Path(item).is_absolute()
                or ".." in Path(item).parts):
            raise ValueError(f"Unsafe manifest path: {key}")
    if Path(value["build_output"]).name != value["build_output"]:
        raise ValueError("Build output must be one top-level directory")
    if Path(value["app"]).parts[0] != value["build_output"]:
        raise ValueError("App bundle must be inside the declared build output")
    journeys = value["journeys"]
    if not isinstance(journeys, list) or len(journeys) < 2:
        raise ValueError("At least two external journeys are required")
    seen = set()
    for journey in journeys:
        if (not isinstance(journey, dict)
                or set(journey) != {"id", "script", "outputs", "assertions"}
                or not isinstance(journey["id"], str) or Path(journey["id"]).name != journey["id"]
                or not journey["id"] or journey["id"] in seen
                or not isinstance(journey["script"], str) or not journey["script"]
                or not isinstance(journey["outputs"], list) or not journey["outputs"]
                or not isinstance(journey["assertions"], list) or not journey["assertions"]):
            raise ValueError("Invalid external journey")
        seen.add(journey["id"])
        outputs = set(journey["outputs"])
        if (len(outputs) != len(journey["outputs"])
                or any(not isinstance(x, str) or Path(x).name != x or not x for x in outputs)):
            raise ValueError("Journey outputs must be unique file names")
        for assertion in journey["assertions"]:
            if not isinstance(assertion, dict) or assertion.get("type") not in {
                "contains_regex", "timer_advanced"
            }:
                raise ValueError("Unknown journey assertion")
            if assertion["type"] == "contains_regex":
                keys = {"type", "file", "pattern"}
                if (set(assertion) not in (keys, keys | {"exclusive_pattern"})
                        or assertion["file"] not in outputs
                        or not isinstance(assertion["pattern"], str)):
                    raise ValueError("Invalid contains assertion")
                re.compile(assertion["pattern"])
                if "exclusive_pattern" in assertion:
                    if not isinstance(assertion["exclusive_pattern"], str):
                        raise ValueError("Invalid exclusive pattern")
                    re.compile(assertion["exclusive_pattern"])
            else:
                if (set(assertion) != {"type", "before", "after", "labels"}
                        or assertion["before"] not in outputs or assertion["after"] not in outputs
                        or not isinstance(assertion["labels"], list)
                        or len(assertion["labels"]) < 2
                        or any(not isinstance(label, str) or not label for label in assertion["labels"])
                        or len(set(assertion["labels"])) != len(assertion["labels"])):
                    raise ValueError("Invalid timer assertion")
    return value


def _git(checkout: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(checkout), *args], text=True, timeout=20,
        stderr=subprocess.STDOUT,
    ).strip()


def source_inventory(checkout: Path, build_output: str) -> tuple[str, int]:
    """Hash every source path, mode and byte while excluding Git and one build directory."""
    digest = hashlib.sha256()
    count = 0
    for path in sorted(checkout.rglob("*")):
        relative = path.relative_to(checkout)
        if relative.parts[0] in {".git", build_output}:
            continue
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise RuntimeError(f"Source symlinks are not accepted: {relative}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise RuntimeError(f"Unsupported source entry: {relative}")
        payload = path.read_bytes()
        digest.update(str(relative).encode() + b"\0")
        digest.update(f"{stat.S_IMODE(mode):04o}".encode() + b"\0")
        digest.update(hashlib.sha256(payload).digest())
        count += 1
    return digest.hexdigest(), count


def verify_checkout(checkout: Path, manifest: dict) -> tuple[str, int]:
    if not checkout.is_dir() or (checkout / manifest["build_output"]).exists():
        raise RuntimeError("Use a fresh external-app checkout without build output")
    head = _git(checkout, "rev-parse", "--verify", "HEAD^{commit}")
    if head != manifest["revision"]:
        raise RuntimeError(f"External revision mismatch: {head}")
    if _git(checkout, "status", "--porcelain=v1", "--untracked-files=all"):
        raise RuntimeError("External source checkout is not clean")
    tracked = _git(checkout, "ls-files", "-z").split("\0")
    tracked = [x for x in tracked if x]
    ignored = _git(checkout, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    if ignored:
        raise RuntimeError("Ignored files are present in the external checkout")
    identity = source_inventory(checkout, manifest["build_output"])
    if (identity[0] != manifest["source_sha256"]
            or identity[1] != manifest["source_file_count"] or len(tracked) != identity[1]):
        raise RuntimeError("External source does not match the pinned manifest")
    return identity


def _timer_values(text: str, labels: list[str]) -> dict[str, int]:
    values = {}
    for label in labels:
        # In this isim view dump, the name and value are at equal depth.
        # A SwiftUI wrapper can precede the nested value label.
        pattern = (rf"^( +)UILabel \([^\n]*\) text={re.escape(label)}\n"
                   r"(?: +_Tt[^\n]*\n)?\1UILabel \([^\n]*\) text=(\d+):([0-5]\d) ago$")
        matches = re.findall(pattern, text, re.MULTILINE)
        if len(matches) != 1:
            raise JourneyFailure(f"Expected one timer for {label!r}, found {len(matches)}")
        _, minutes, seconds = matches[0]
        values[label] = int(minutes) * 60 + int(seconds)
    return values


def _visible_view_dump(text: str) -> str:
    """Mask explicitly hidden views and their descendants in an isim dump."""
    lines = []
    hidden_depth = None
    for line in text.split("\n"):
        view = VIEW_LINE.match(line)
        if view:
            depth = len(view[1])
            if hidden_depth is not None and depth <= hidden_depth:
                hidden_depth = None
            if hidden_depth is None and view[2]:
                hidden_depth = depth
        # Keep a line boundary so filtering cannot join unrelated neighbors.
        lines.append(line if hidden_depth is None else "")
    return "\n".join(lines)


def verify_assertions(directory: Path, assertions: list[dict]) -> list[dict]:
    observations = []
    for assertion in assertions:
        if assertion["type"] == "contains_regex":
            text = (directory / assertion["file"]).read_text(errors="replace")
            matches = len(re.findall(assertion["pattern"], text, re.MULTILINE))
            visible = _visible_view_dump(text)
            expected = re.search(assertion["pattern"], visible, re.MULTILINE)
            if matches < 1 or not expected:
                raise JourneyFailure(
                    f"{assertion['file']} did not match {assertion['pattern']!r} in visible views"
                )
            if "exclusive_pattern" in assertion:
                alternatives = list(re.finditer(assertion["exclusive_pattern"], visible, re.MULTILINE))
                if len(alternatives) != 1 or alternatives[0].span() != expected.span():
                    raise JourneyFailure(f"{assertion['file']} has ambiguous visible state")
            observations.append({"type": "contains_regex", "file": assertion["file"],
                                 "pattern": assertion["pattern"], "matches": matches})
        else:
            labels = assertion["labels"]
            before_text = (directory / assertion["before"]).read_text(errors="replace")
            after_text = (directory / assertion["after"]).read_text(errors="replace")
            before = _timer_values(before_text, labels)
            after = _timer_values(after_text, labels)
            if (before != _timer_values(_visible_view_dump(before_text), labels)
                    or after != _timer_values(_visible_view_dump(after_text), labels)):
                raise JourneyFailure("Timer observations differ in visible views")
            if any(after[label] <= before[label] for label in labels):
                raise JourneyFailure(f"Timers did not advance: {before} -> {after}")
            observations.append({"type": "timer_advanced", "before_seconds": before,
                                 "after_seconds": after})
    return observations


def runtime_environment(runtime: Path) -> dict[str, str]:
    llvm = TOOLS / "llvm/usr/lib/llvm-21/bin"
    env = {key: value for key, value in os.environ.items() if not key.startswith("ISIM_")}
    env.update(
        PATH=f"{llvm}:" + env["PATH"],
        CLANG=str(llvm / "clang"),
        LD_LIBRARY_PATH=str(TOOLS / "llvm/usr/lib/x86_64-linux-gnu"),
        ISIM_SWIFT_TOOLCHAIN=str(TOOLS / "swift"),
    )
    if not (runtime / "isim/bin/isim").is_file():
        raise RuntimeError("Missing external-app runtime")
    return env


def _execute(command: list[Path | str], *, cwd: Path, env: dict[str, str], log: Path,
             timeout: int) -> float:
    started = time.monotonic()
    with log.open("wb") as handle:
        subprocess.run(command, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT,
                       check=True, timeout=timeout)
    return round(time.monotonic() - started, 3)


def run(manifest: dict, checkout: Path, runtime: Path, output: Path) -> dict:
    collection_started = time.monotonic()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("External app adapter requires x86_64 Linux")
    checkout = checkout.resolve()
    runtime = runtime.resolve()
    output = output.resolve()
    if checkout == output or checkout in output.parents:
        raise RuntimeError("Evidence output must be outside the external source checkout")
    output.mkdir(parents=True, exist_ok=False)
    before = verify_checkout(checkout, manifest)
    env = runtime_environment(runtime)
    isim = runtime / "isim/bin/isim"
    overlay_identity = overlay.verify(runtime, sp002=True)
    isim_version = version_line(subprocess.check_output(
        [isim, "version"], env=env, text=True, timeout=20
    ))
    swift_version = version_line(subprocess.check_output(
        [isim, "toolchain", "status"], env=env, text=True, timeout=20
    ))
    if isim_version != "isim 0.36.0" or not swift_version.startswith("Swift 6.2.4"):
        raise RuntimeError("External app toolchain does not match the pinned build")
    build_seconds = _execute(
        [isim, "build", "-project", manifest["project"], "-scheme", manifest["scheme"]],
        cwd=checkout, env=env, log=output / "build.log", timeout=300,
    )
    if source_inventory(checkout, manifest["build_output"]) != before:
        raise RuntimeError("External source changed during build")
    build_root = checkout / manifest["build_output"]
    if not build_root.is_dir() or build_root.is_symlink():
        raise RuntimeError("External build output is not an isolated directory")
    if overlay.verify(runtime, sp002=True) != overlay_identity:
        raise RuntimeError("Measured runtime changed while the external app built")
    app = checkout / manifest["app"]
    if not app.is_dir() or app.is_symlink():
        raise RuntimeError("External app bundle was not produced at the declared path")

    journeys = []
    for journey in manifest["journeys"]:
        destination = output / journey["id"]
        destination.mkdir()
        with tempfile.TemporaryDirectory(prefix="simparity-external-") as state:
            journey_env = dict(env, ISIM_DATA=state)
            elapsed = _execute(
                [isim, "run", app, "--device", manifest["device"], "--os",
                 str(manifest["os_major"]), "--headless", "--script", journey["script"]],
                cwd=destination, env=journey_env, log=destination / "run.log", timeout=90,
            )
        missing = [name for name in journey["outputs"] if not (destination / name).is_file()]
        if missing:
            raise RuntimeError(f"Journey did not produce declared evidence: {missing}")
        observations = verify_assertions(destination, journey["assertions"])
        journeys.append({"id": journey["id"], "status": "pass", "seconds": elapsed,
                         "observations": observations})

    after = source_inventory(checkout, manifest["build_output"])
    if (after != before or _git(checkout, "rev-parse", "HEAD") != manifest["revision"]
            or overlay.verify(runtime, sp002=True) != overlay_identity):
        raise RuntimeError("External source changed while journeys ran")
    result = {
        "schema_version": 1,
        "outcome": "unverified_candidate",
        "paired": False,
        "escalation": "apple_reference_required",
        "backend": "linux",
        "app": {"id": manifest["id"], "upstream": manifest["upstream"],
                "revision": manifest["revision"], "source_sha256": before[0],
                "source_file_count": before[1]},
        "profile": {"device": manifest["device"], "os_major": manifest["os_major"]},
        "runtime": {"isim": isim_version, "swift": swift_version, "overlay": overlay_identity},
        "build_seconds": build_seconds,
        "collection_seconds": round(time.monotonic() - collection_started, 3),
        "journeys": journeys,
    }
    with (output / "result.json").open("x") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    manifest = load_manifest(args.manifest)
    try:
        result = run(manifest, args.checkout, args.runtime, args.out)
    except Exception as error:
        args.out.mkdir(parents=True, exist_ok=True)
        outcome = "linux_red" if isinstance(error, JourneyFailure) else "incomplete"
        failure = {"schema_version": 1, "outcome": outcome, "paired": False,
                   "escalation": "apple_reference_required" if outcome == "linux_red"
                   else "infrastructure_or_integrity_failure",
                   "error": {"type": type(error).__name__, "message": str(error)}}
        result_path = args.out / "result.json"
        if not result_path.exists():
            with result_path.open("x") as handle:
                json.dump(failure, handle, indent=2, sort_keys=True)
                handle.write("\n")
        raise
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
