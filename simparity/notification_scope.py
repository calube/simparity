"""Measure which imports expose the two notification types IndieHabits uses."""

from itertools import combinations
from pathlib import Path
import re
import time

from . import apple, collect


MODULES = ("SwiftUI", "Foundation", "StoreKit", "UIKit")
SYMBOLS = ("UNUserNotificationCenter", "UNCalendarNotificationTrigger")
TARGET = "x86_64-apple-ios16.4-simulator"
LANGUAGE_VERSION = "5"
ERROR = re.compile(r"^(?:[^\n]*?: )?(?:fatal )?error: ")


def classify(source: Path, imports: tuple[str, ...], code: int, log: str) -> str:
    errors = [line for line in log.splitlines() if ERROR.match(line)]
    if code == 0 and not errors:
        return "visible"
    expected = {
        (row, f"cannot find type '{symbol}' in scope")
        for row, symbol in enumerate(SYMBOLS, start=len(imports) + 1)
    }
    located = [re.fullmatch(rf"{re.escape(str(source))}:(\d+):\d+: error: (.+)", line) for line in errors]
    if code == 1 and all(located) and {(int(line[1]), line[2]) for line in located} == expected:
        return "missing"
    raise RuntimeError("Unexpected compiler diagnostics")


def run(compiler: list[str], output: Path, cache: Path) -> dict:
    output.mkdir(exist_ok=False)
    cases = [(), ("UserNotifications",)]
    cases += [group for size in range(1, len(MODULES) + 1) for group in combinations(MODULES, size)]
    controls = {"no-import": "missing", "UserNotifications": "visible"}
    rows = {}
    deadline = time.monotonic() + 180
    for imports in cases:
        name = "+".join(imports) or "no-import"
        trial = output / name
        trial.mkdir()
        source = trial / "NotificationScope.swift"
        source.write_text(
            "".join(f"import {module}\n" for module in imports)
            + "".join(f"typealias Probe{symbol} = {symbol}\n" for symbol in SYMBOLS)
        )
        command = [*compiler, "-typecheck", "-target", TARGET, "-swift-version", LANGUAGE_VERSION,
                   "-module-cache-path", cache, source]
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Incomplete notification scope probe {name}: compiler budget expired")
        log = trial / "compiler.log"
        try:
            with log.open("x") as output_log:
                code = apple._invoke(command, timeout=min(60, remaining), log=output_log).returncode
            result = classify(source, imports, code, log.read_text(errors="replace"))
        except RuntimeError as exc:
            raise RuntimeError(f"Incomplete notification scope probe {name}: {exc}") from exc
        if name in controls and result != controls[name]:
            raise RuntimeError(f"Unexpected {name} control result: {result}")
        rows[name] = {
            "imports": list(imports), "exit_code": code, "outcome": result,
            "sha256": {path.name: collect.digest(path.read_bytes()) for path in (source, log)},
        }
    result = {"schema_version": 1, "target": TARGET, "swift_language_version": LANGUAGE_VERSION, "rows": rows}
    collect.write(output / "result.json", result)
    return result
