"""Materialize the five-probe pilot without touching the v1 checkout."""
import argparse
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCREENS = {
    "identity": ("Identity", "state.explicitIdentity", "testExplicitIdentityReset"),
    "receipt": ("Receipt", "text.receiptPercent", "testReceiptPercent"),
    "sheet": ("Sheet", "presentation.dismissal", "testSheetDismissal"),
    "lifecycle": ("Lifecycle", "lifecycle.removal", "testRemovalCallback"),
    "storage": ("Storage", "storage.relaunch", "testStoredPreference"),
}


# Independent faults in the app only. The five new tests must each reject
# their own faulty screen without impacting the seven original cases.
FAULTS = (
    ("LocalCounter().id(generation)", "LocalCounter().id(0)"),
    ("number += 1", "number += 2"),
    ('result = "Dismissed"', 'result = "Lost"'),
    ("departures += 1", "departures += 2"),
    ('@AppStorage("pickupEnabled")', "@State"),
)


def prepare(out, *, inject=False):
    out = out.resolve()
    for source in (ROOT / "Countertop", ROOT / "simparity", ROOT / "experiments"):
        if out.is_relative_to(source):
            raise ValueError("Choose an output directory outside the source trees")
    out.mkdir(parents=True, exist_ok=False)
    project = out / "Countertop"
    ignore = shutil.ignore_patterns("build", "DerivedData", "xcuserdata", ".DS_Store", "__pycache__")
    shutil.copytree(ROOT / "Countertop", project, ignore=ignore)
    shutil.copytree(ROOT / "simparity", out / "simparity", ignore=ignore)
    shutil.copyfile(ROOT / "toolchain.lock.json", out / "toolchain.lock.json")
    shutil.copytree(ROOT / "experiments/sp001", out / "experiments/sp001")

    for name in ("build.py", "on-dismiss.patch", "cover-accessibility.patch",
                 "uikit-accessibility.patch"):
        dest = out / "experiments/sp002" / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "experiments/sp002" / name, dest)

    app = project / "Countertop/CountertopApp.swift"
    views = project / "Countertop/SwiftUIProbes.swift"
    tests = project / "CountertopUITests/CountertopUITests.swift"
    source = app.read_text()
    original = 'if arguments.contains("-timer-probe") {'
    suite = json.loads((ROOT / "suite.json").read_text())
    if source.count(original) != 1 or suite["version"] != 1:
        raise ValueError("Unexpected base fixture")
    branches = []
    for argument, (view, probe, method) in SCREENS.items():
        if probe in suite["probes"] or method in suite["probes"].values():
            raise ValueError("Duplicate pilot probe")
        suite["probes"][probe] = method
        branches.append(f'if arguments.contains("-probe-{argument}") {{ {view}Probe() }} else ')
    app.write_text(source.replace(original, "".join(branches) + original))
    extra = (HERE / "Views.swift").read_text()
    if inject:
        for before, after in FAULTS:
            if extra.count(before) != 1:
                raise ValueError(f"Unexpected mutation site: {before}")
            extra = extra.replace(before, after)
    views.write_text(views.read_text() + extra)
    body = tests.read_text().rstrip()
    if not body.endswith("}"):
        raise ValueError("Unexpected XCTest source")
    tests.write_text(body[:-1] + (HERE / "Tests.swift").read_text() + "}\n")
    suite["version"] = "2-pilot-injected" if inject else "2-pilot"
    (out / "suite.json").write_text(json.dumps(suite, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--inject", action="store_true", help="Break each pilot screen for a control run")
    args = parser.parse_args()
    prepare(args.out, inject=args.inject)
