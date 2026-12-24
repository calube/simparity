"""Capture measurements without conflating test failures with infrastructure failures."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import re
import tempfile
import time
import uuid

from . import apple, linux, overlay

ROOT = Path(__file__).resolve().parents[1]
SUITE = json.loads((ROOT / "suite.json").read_text())
CASES = SUITE["probes"]
MUTATION = SUITE["mutation"]
VARIANTS = ("original", "duplicate")
IGNORE = {"build", "DerivedData", "xcuserdata", ".DS_Store"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fixture(broken):
    project = ROOT / "Countertop"
    files = {}
    for path in sorted(project.rglob("*")):
        name = path.relative_to(project)
        if IGNORE.intersection(name.parts):
            continue
        require(not path.is_symlink(), f"Unexpected symlink: {name}")
        if path.is_file():
            files[name.as_posix()] = path.read_bytes()
    if broken:
        name = MUTATION["file"]
        old, new = MUTATION["before"].encode(), MUTATION["after"].encode()
        require(files[name].count(old) == 1 and new != old, "Mutation site changed")
        files[name] = files[name].replace(old, new)
    return files


def fingerprint(files):
    entries = {name: digest(data) for name, data in files.items()}
    return digest(json.dumps(entries, sort_keys=True).encode())


def contract():
    require(len(set(CASES.values())) == len(CASES) and CASES, "Duplicate or empty test inventory")
    require(set(MUTATION["must_fail"]) < set(CASES) and MUTATION["must_fail"]
            and MUTATION["message"], "Invalid negative control")
    return {
        "schema": 1,
        "suite_sha256": digest((ROOT / "suite.json").read_bytes()),
        "lock_sha256": digest((ROOT / "toolchain.lock.json").read_bytes()),
        "device": SUITE["device"], "os_major": SUITE["os_major"], "trials": SUITE["trials"],
        "fixtures": {k: fingerprint(fixture(k == "duplicate")) for k in VARIANTS},
    }


def read(path):
    def unique(items):
        require(len(dict(items)) == len(items), f"Duplicate key in {path}")
        return dict(items)
    return json.loads(path.read_text(), object_pairs_hook=unique)


def write(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def raw_files(backend):
    if backend == "linux":
        return ["linux.json", "CountertopTests.junit.xml", "CountertopUITests.junit.xml", "isim.log"]
    return ["apple.json", "tests.json", "xcodebuild.log"]


def raw_hashes(path, backend):
    return {f: digest((path / f).read_bytes()) for f in raw_files(backend)}


def retry_control(backend, probe, messages):
    # The same marker on a different assertion (or zero orders) cannot
    # demonstrate that retrying created a second order.
    expected = {
        "order.retry": 'XCTAssertEqual failed: ("2") is not equal to ("1")',
        "ui.retry": "XCTAssertTrue failed",
    }[probe]
    suffix = " - " + MUTATION["message"]
    marked = [msg.rstrip() for msg in messages if msg.rstrip().endswith(suffix)]
    if backend == "apple":
        marked = [re.sub(r"^\w+\.swift:\d+: ", "", msg) for msg in marked]
    return marked == [expected + suffix]


def inspect(path, backend):
    meta = read(path / f"{backend}.json")
    require(meta.get("device") == SUITE["device"], "Model mismatch")
    if backend == "linux":
        require(meta.get("os_major") == SUITE["os_major"] and meta.get("isim") == "isim 0.36.0"
                and meta.get("swift") == "Swift 6.2.4" and "21.1.8" in meta.get("clang", ""),
                "Incorrect Linux toolchain or profile")
        results, messages = linux.parse_results(path)
    else:
        raw = read(path / "tests.json")
        results, messages = apple.parse_results(raw)
        device, = raw["devices"]
        require(meta["runtime_version"].split(".")[0] == str(SUITE["os_major"])
                and all(meta.get(k) for k in ("xcode_version", "xcode_build", "runtime_identifier",
                                              "runtime_build", "architecture", "udid"))
                and device["platform"] == "iOS Simulator" and device["modelName"] == meta["device"]
                and device["deviceId"].upper() == meta["udid"]
                and device.get("osVersion") == meta["runtime_version"]
                and device["osBuildNumber"] == meta["runtime_build"]
                and device["architecture"] == meta["architecture"]
                and meta["failure_messages"] == messages, "Invalid Apple destination or failures")
    require(meta.get("test_exit") == (65 if "fail" in results.values() else 0), "Unexpected test exit")
    require(set(results) == set(CASES.values()), f"Wrong test inventory: {set(results) ^ set(CASES.values())}")
    version = {k: v for k, v in meta.items() if k not in ("test_exit", "udid", "failure_messages")}
    return {key: results[name] for key, name in CASES.items()}, messages, version


def check_backend(backend, sp001, sp002):
    require(backend in {"linux", "apple"}, "Unknown backend")
    require(not (sp001 and sp002), "Choose one Linux build")
    require(not (sp001 or sp002) or backend == "linux", "Overlays require Linux")


def apple_test_timeout():
    """Keep the larger cohort's process watchdog separate from XCTest deadlines."""
    return 1200 if SUITE.get("version") == "2-exploratory" else 900


def require_arm64_host():
    require(platform.machine() == "arm64", "ARM64 reference requires an ARM64 host")


def validate_arm64_reference(profile):
    expected = {"architecture": "arm64", "runtime_version": "18.6",
                "runtime_build": "22G86", "xcode_build": "16F6"}
    require(all(profile.get(key) == value for key, value in expected.items()),
            f"ARM64 reference profile changed: {profile}")


def collect(backend, out, *, sp001=False, sp002=False, require_arm64_reference=False):
    check_backend(backend, sp001, sp002)
    if require_arm64_reference:
        require(backend == "apple", "ARM64 reference requires Apple collection")
        require_arm64_host()
    adapter = linux if backend == "linux" else apple
    identity = contract()
    if backend == "linux":
        require((linux.TOOLS / "lock").read_text().strip() == identity["lock_sha256"],
                "Toolchain changed. Run setup.py.")
    else:
        require(platform.system() == "Darwin", "Apple collection requires macOS and Xcode")
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"backend": backend, "contract": identity, "samples": {}, "complete": False}
    for trial in range(1, SUITE["trials"] + 1):
        for variant in VARIANTS:
            key = f"{trial}-{variant}"
            dest = out / key
            dest.mkdir()
            row = {"id": str(uuid.uuid4()), "start": datetime.now(timezone.utc).isoformat()}
            report["samples"][key] = row
            write(out / "run.json", report)
            files = fixture(variant == "duplicate")
            require(fingerprint(files) == identity["fixtures"][variant], "Input changed mid-run")
            print(f"{backend} {key}", flush=True)
            with tempfile.TemporaryDirectory(prefix="simparity-") as tmp:
                project = Path(tmp) / "Countertop"
                for name, data in files.items():
                    file = project / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(data)
                start = time.monotonic()
                # The expanded 32-method suite completed 26 methods under the
                # v1 watchdog. Probe and assertion deadlines remain unchanged.
                options = ({"sp001": sp001, "sp002": sp002} if backend == "linux" else
                           {"test_timeout": apple_test_timeout()})
                adapter.run(project, dest, SUITE["device"], SUITE["os_major"], **options)
                row["seconds"] = round(time.monotonic() - start, 3)
            statuses, _, profile = inspect(dest, backend)
            if require_arm64_reference:
                validate_arm64_reference(profile)
            row.update(results=statuses, files=raw_hashes(dest, backend))
            print(statuses, flush=True)
    report["complete"] = True
    write(out / "run.json", report)
    return report


def load(out, backend, *, sp001=False, sp002=False):
    """Re-read raw evidence and verify source, environment, identity and completeness."""
    check_backend(backend, sp001, sp002)
    report = read(out / "run.json")
    require(report["complete"] is True and report["backend"] == backend, "Wrong or incomplete run")
    require(report["contract"] == contract(), "Suite, source, profile or toolchain pin mismatch")
    n = SUITE["trials"]
    require(set(report["samples"]) == {f"{i}-{v}" for i in range(1, n + 1) for v in VARIANTS},
            "Trial inventory mismatch")
    seen, versions, observations = set(), [], {key: [] for key in CASES}
    evidence_ids, simulators, per_trial = set(), set(), {}
    for key, sample in report["samples"].items():
        dest = out / key
        require(sample["files"] == raw_hashes(dest, backend), f"Evidence changed: {key}")
        raw_id = tuple(sorted(sample["files"].items()))
        require(raw_id not in evidence_ids, "Repeated raw evidence")
        evidence_ids.add(raw_id)
        if backend == "apple":
            sim = uuid.UUID(read(dest / "apple.json")["udid"])
            require(sim not in simulators, "Simulator reused")
            simulators.add(sim)
        identity = uuid.UUID(sample["id"])
        require(identity not in seen, "Repeated sample")
        seen.add(identity)
        statuses, messages, version = inspect(dest, backend)
        if backend == "linux":
            if sp001 or sp002:
                overlay.check_record(version.get("overlay"), sp002=sp002)
            else:
                require("overlay" not in version, "Unexpected Linux overlay")
        require(statuses == sample["results"], f"Inconsistent outcomes: {key}")
        versions.append(version)
        per_trial[key] = statuses
        if key.endswith("-duplicate"):
            for probe in MUTATION["must_fail"]:
                matched = retry_control(backend, probe, messages.get(CASES[probe], []))
                require(statuses[probe] == "fail" and matched, f"Negative control missed: {probe}")
            require(statuses["order.distinct"] == "pass", "Independent control failed")
        else:
            for probe, status in statuses.items():
                observations[probe].append(status)
    for trial in range(1, n + 1):
        measured, control = per_trial[f"{trial}-original"], per_trial[f"{trial}-duplicate"]
        for probe in set(CASES) - set(MUTATION["must_fail"]):
            require(control[probe] == measured[probe], f"Unexpected control drift: {probe}")
    require(all(v == versions[0] for v in versions), "Runtime changed between trials")
    return observations, versions[0]
