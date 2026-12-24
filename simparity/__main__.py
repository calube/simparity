"""CLI for offline validation, evidence collection and comparison."""
import argparse
from pathlib import Path
import subprocess
import sys
from xml.etree.ElementTree import ParseError

from .collect import collect, load, write
from .compare import markdown, report, validate_builds, validate_dismissal, validate_stock


def main():
    parser = argparse.ArgumentParser(prog="python3 -m simparity")
    subs = parser.add_subparsers(dest="action", required=True)
    run = subs.add_parser("run", help="collect one backend and check its controls")
    run.add_argument("backend", choices=("linux", "apple"))
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--require-arm64-reference", action="store_true",
                     help="Require the tested ARM64 iOS 18.6 and Xcode 16.4 reference profile")
    compare = subs.add_parser("compare", help="compare evidence, exit 1 unless all probes pass on both")
    compare.add_argument("--linux", type=Path)
    compare.add_argument("--apple", type=Path)
    compare.add_argument("--stock", type=Path, help="Require a fresh stock v1 control alongside SP-001")
    compare.add_argument("--baseline", type=Path, help="Fresh SP-001 control for a paired SP-002 run")
    compare.add_argument("--out", type=Path, required=True)
    for command in (run, compare):
        builds = command.add_mutually_exclusive_group()
        builds.add_argument("--sp001", action="store_true", help="Require SP-001")
        builds.add_argument("--sp002", action="store_true", help="Require SP-001 plus SP-002")
    args = parser.parse_args()
    try:
        if args.action == "run":
            collect(args.backend, args.out, sp001=args.sp001, sp002=args.sp002,
                    require_arm64_reference=args.require_arm64_reference)
            observations, _ = load(args.out, args.backend, sp001=args.sp001, sp002=args.sp002)
            for key, values in observations.items():
                print(key, *values)
            print("Evidence collected. Cross-platform comparison still required.")
            return 0
        args.out.mkdir(parents=True, exist_ok=False)
        if args.sp002 and args.apple is not None and args.baseline is None:
            raise ValueError("Paired SP-002 requires --baseline")
        if args.baseline is not None:
            if not args.sp002 or args.apple is None:
                raise ValueError("--baseline requires --sp002 and --apple")
            baseline = report(args.baseline, args.apple, sp001=True)
            write(args.out / "baseline.json", baseline)
            validate_dismissal(baseline, args.baseline)
        if args.stock is not None:
            if not args.sp001 or args.apple is None:
                raise ValueError("--stock requires --sp001 and --apple")
            stock = report(args.stock, args.apple)
            write(args.out / "stock.json", stock)
            validate_stock(stock, args.stock)
        data = report(args.linux, args.apple, sp001=args.sp001, sp002=args.sp002)
        if args.baseline is not None:
            validate_builds(baseline, data, args.baseline, args.linux)
        write(args.out / "report.json", data)
        summary = markdown(data)
        if args.baseline is not None:
            summary += "\n## SP-001 baseline · reproduced\n\n" + markdown(baseline)
        if args.stock is not None:
            summary += "\n## Stock v1 control · reproduced\n\n" + markdown(stock)
        (args.out / "summary.md").write_text(summary)
        print(summary, end="")
        return 0 if data["all_confirmed"] else 1
    except (RuntimeError, ValueError, OSError, KeyError, TypeError, AttributeError,
            ParseError, subprocess.SubprocessError) as exc:
        print(f"Invalid or incomplete evaluation: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
