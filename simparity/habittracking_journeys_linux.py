"""Collect three unpaired HabitTracking UI samples on the Linux header candidate."""
import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

from . import collect, external, habittracking_linux as compiler, habittracking_observations as probe, overlay


LAUNCHES = {
    "save": ("save", "relaunch"),
    "completion": ("seed-control", "seed-target", "observe-control-before",
                   "advance", "relaunch", "observe-control-after"),
}


def _create(label: str) -> str:
    return ("tap 367 140; wait 1; tap 140 209; "
            f"type {label}; wait 0.5; taptext Save; wait 1; ")


def _detail(label: str) -> str:
    return f"wait 2; taptext {label}; wait 1; "


def _drive(app: Path, runtime: Path, env: dict, output: Path, scripts: dict) -> None:
    output.mkdir()
    with tempfile.TemporaryDirectory(prefix="simparity-habit-state-") as state:
        launch = [runtime / "isim/bin/isim", "run", app, "--device", "iphone15",
                  "--os", "18", "--headless", "--script"]
        for name, script in scripts.items():
            external._execute([*launch, script], cwd=output, env=dict(env, ISIM_DATA=state),
                              log=output / f"{name}.log", timeout=90)


def _snapshots(directory: Path, names: tuple[str, ...]) -> list[str]:
    observations = [(directory / f"{name}.txt").read_text() for name in names]
    if any(not any(line.startswith("UIWindow (") for line in observation.splitlines())
           for observation in observations):
        raise RuntimeError("Missing HabitTracking window evidence")
    return observations


def _measure(app: Path, runtime: Path, env: dict, output: Path) -> dict[str, str]:
    save, completion = output / "save", output / "completion"
    _drive(app, runtime, env, save, {
        "save": "wait 2; dump views empty.txt; " + _create(probe.TARGET) + "dump views saved.txt; quit",
        "relaunch": "wait 2; dump views relaunched.txt; quit",
    })
    _drive(app, runtime, env, completion, {
        "seed-control": "wait 2; " + _create(probe.CONTROL) + "quit",
        "seed-target": "wait 2; " + _create(probe.TARGET) + "quit",
        "observe-control-before": _detail(probe.CONTROL) + "dump views control-before.txt; quit",
        "advance": _detail(probe.TARGET) + "dump views before.txt; tap 329 575; wait 0.5; "
                   "tap 329 575; wait 0.5; dump views after.txt; quit",
        "relaunch": _detail(probe.TARGET) + "dump views relaunched.txt; quit",
        "observe-control-after": _detail(probe.CONTROL) + "dump views control-after.txt; quit",
    })
    return replay(output)


def replay(output: Path) -> dict[str, str]:
    save, completion = output / "save", output / "completion"
    save_views = _snapshots(save, ("empty", "saved", "relaunched"))
    count_views = _snapshots(completion, ("before", "after", "relaunched",
                                          "control-before", "control-after"))
    for view in count_views:
        probe.require_stepper(view)
    return {"save": "pass" if probe.save_matches(*save_views) else "fail",
            "completion": "pass" if probe.completion_matches(*count_views) else "fail"}


def run(source: Path, stock: Path, output: Path) -> dict:
    source, stock, output = source.resolve(), stock.resolve(), output.resolve()
    if output.is_relative_to(source) or output.is_relative_to(stock):
        raise RuntimeError("HabitTracking output must be outside the source and runtime")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("HabitTracking journeys require x86_64 Linux")
    source_identity = external.verify_checkout(source, compiler.PIN)
    identity = overlay.verify(stock, sp002=True)
    output.mkdir(parents=True, exist_ok=False)
    samples = []
    for trial in range(1, 4):
        started = time.monotonic()
        dest = output / f"trial-{trial}"
        dest.mkdir()
        with tempfile.TemporaryDirectory(prefix="simparity-habit-trial-") as directory:
            work = Path(directory).resolve()
            runtime, checkout = work / "runtime", work / "source"
            shutil.copytree(stock, runtime, symlinks=True)
            compiler.patch_header(runtime)
            subprocess.run(["git", "clone", "--quiet", "--no-local", "--no-checkout",
                            source, checkout], check=True, timeout=30)
            subprocess.run(["git", "-C", checkout, "checkout", "--quiet", "--detach",
                            compiler.REVISION], check=True, timeout=30)
            built = compiler._collect(checkout, runtime, dest / "compile", work,
                                      header_digest=compiler.CANDIDATE_HEADER, identity=identity)
            if built["typecheck_exit"] != 0 or built["build_exit"] != 0:
                raise RuntimeError(f"HabitTracking failed to compile in trial {trial}")
            env = external.runtime_environment(runtime)
            env.update(XDG_DATA_HOME=str(work / "data"), XDG_CACHE_HOME=str(work / "cache"))
            outcomes = _measure(checkout / "build/HabitTracking.app", runtime, env, dest)
            if (external.source_inventory(checkout, "build") != source_identity
                    or overlay.verify(runtime, sp002=True) != identity
                    or overlay.sha(runtime / compiler.HEADER) != compiler.CANDIDATE_HEADER):
                raise RuntimeError("HabitTracking source or runtime changed during journeys")
        sample = {
            "trial": trial, "journeys": outcomes,
            "collection_seconds": round(time.monotonic() - started, 3),
            "sha256": {path.relative_to(dest).as_posix(): overlay.sha(path)
                       for path in sorted(dest.rglob("*")) if path.is_file()},
        }
        collect.write(dest / "result.json", sample)
        samples.append(sample)
    passed = all(value == "pass" for sample in samples for value in sample["journeys"].values())
    result = {
        "schema_version": 1, "backend": "linux", "paired": False,
        "outcome": "unverified_candidate" if passed else "linux_red",
        "app": {"revision": compiler.REVISION, "source_sha256": source_identity[0],
                "source_file_count": source_identity[1]},
        "profile": {"device": "iphone15", "os_major": 18, "architecture": "x86_64",
                    "overlay": identity, "header_sha256": compiler.CANDIDATE_HEADER,
                    "patch_sha256": overlay.sha(compiler.PATCH)},
        "samples": samples,
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args.checkout, args.runtime, args.out)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Incomplete HabitTracking Linux journeys: {error}", file=sys.stderr)
        return 2
    return int(result["outcome"] != "unverified_candidate")


if __name__ == "__main__":
    sys.exit(main())
