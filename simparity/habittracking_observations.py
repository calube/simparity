"""Replay the visible HabitTracking list and detail states."""
import re

from .external import _visible_view_dump


TARGET = "SimParity Habit"
CONTROL = "Untouched Habit"
LIST_HEADER = re.compile(
    r"^( +)_TtC7SwiftUI14_SUIListScroll [^\n]+\n"
    r"\1  UILabel \([^\n]+\) text=Habit Tracker$",
    re.MULTILINE,
)
COUNT_SECTION = re.compile(
    r"^( +)UILabel [^\n]+ text=HABIT COMPLETION COUNT\n"
    r"\1_Tt[^\n]+\n\1  UILabel [^\n]+ text=(\d+)$",
    re.MULTILINE,
)


def require_stepper(snapshot: str) -> None:
    visible = _visible_view_dump(snapshot)
    sections = list(COUNT_SECTION.finditer(visible))
    steppers = list(re.finditer(r"^( +)_TtC7SwiftUI11_SUIStepper \(", visible, re.MULTILINE))
    if len(sections) != 1 or len(steppers) != 1:
        raise RuntimeError("Expected one visible HabitTracking count and stepper")
    section, stepper = sections[0], steppers[0]
    child_indent = section[1] + "  "
    between = visible[section.end():stepper.start()].splitlines()
    if (stepper.start() < section.end() or stepper[1] != child_indent
            or any(line and not line.startswith(child_indent) for line in between)):
        raise RuntimeError("HabitTracking stepper outside the completion row")


def _label_count(visible: str, label: str) -> int:
    return len(re.findall(rf"^ +UILabel \([^\n]+\) text={re.escape(label)}$",
                          visible, re.MULTILINE))


def _list_entries(snapshot: str) -> int | None:
    visible = _visible_view_dump(snapshot)
    headers = list(LIST_HEADER.finditer(visible))
    if len(headers) != 1:
        return None
    header, = headers
    indent = header[1] + " "
    rows = []
    for line in visible[header.end():].splitlines():
        if line and not line.startswith(indent):
            break
        rows.append(line)
    return _label_count("\n".join(rows), TARGET)


def save_matches(empty: str, saved: str, relaunched: str) -> bool:
    return [_list_entries(snapshot) for snapshot in (empty, saved, relaunched)] == [0, 1, 1]


def _has_count(snapshot: str, label: str, count: int) -> bool:
    visible = _visible_view_dump(snapshot)
    other = CONTROL if label == TARGET else TARGET
    return (_label_count(visible, label) == 1 and _label_count(visible, other) == 0
            and [value for _, value in COUNT_SECTION.findall(visible)] == [str(count)])


def completion_matches(before: str, after: str, relaunched: str,
                       control_before: str, control_after: str) -> bool:
    return all(_has_count(snapshot, label, value) for snapshot, label, value in (
        (before, TARGET, 0), (after, TARGET, 2), (relaunched, TARGET, 2),
        (control_before, CONTROL, 0), (control_after, CONTROL, 0),
    ))
