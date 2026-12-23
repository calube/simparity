"""Build the cumulative candidate using the unchanged SP-001 compiler recipe."""
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def recipe():
    source = (HERE.parent / "sp001/build.sh").read_text()
    for before, after in (
        ('live-dates.patch")', 'live-dates.patch" "$root/experiments/sp002/on-dismiss.patch")'),
        ('dest="$root/runs/sp001-tools"', 'dest="$root/runs/sp002-tools"'),
        ('fresh runs/sp001-tools', 'fresh runs/sp002-tools'),
        ('python3 -m simparity.overlay', 'python3 -m simparity.overlay --sp002'),
    ):
        if source.count(before) != 1:
            raise ValueError(f"Unexpected SP-001 build recipe at {before!r}")
        source = source.replace(before, after)
    return source


if __name__ == "__main__":
    with tempfile.NamedTemporaryFile(mode="w", dir=HERE) as build:
        build.write(recipe())
        build.flush()
        subprocess.run(["bash", build.name], check=True)
