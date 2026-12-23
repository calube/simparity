"""Local coverage experiment. Keep the pilot and v1 untouched."""
import argparse
import json
from pathlib import Path
import re

from prepare import HERE, prepare

GROUPS = {
    'basket': ('Basket', 'state'),
    'ticket': ('Ticket', 'text'),
    'details': ('Details', 'presentation'),
    'work': ('Work', 'lifecycle'),
    'preferences': ('Preferences', 'storage'),
}


def extend(out):
    prepare(out)
    project = out / 'Countertop'
    views = project / 'Countertop/SwiftUIProbes.swift'
    app = project / 'Countertop/CountertopApp.swift'
    tests = project / 'CountertopUITests/CountertopUITests.swift'
    suite = json.loads((out / 'suite.json').read_text())
    more = (HERE / 'MoreTests.swift').read_text()
    views.write_text(views.read_text() + (HERE / 'MoreViews.swift').read_text())
    tests.write_text(tests.read_text().rstrip()[:-1] + more + '}\n')
    old = 'if arguments.contains("-timer-probe") {'
    branches = []
    for key, (view, area) in GROUPS.items():
        branches.append(f'if arguments.contains("-probe-{key}") {{ {view}Probe() }} else ')
        names = re.findall(r'func (test\w+)\(\) \{\s*let app = pilot\("' + key + r'"\)', more)
        if len(names) != 4:
            raise ValueError(f'Expected four extra tests in {area}')
        for name in names:
            probe = area + '.' + name[4].lower() + name[5:]
            if probe in suite['probes'] or name in suite['probes'].values():
                raise ValueError('Duplicate test')
            suite['probes'][probe] = name
    if app.read_text().count(old) != 1:
        raise ValueError('Unexpected app root')
    app.write_text(app.read_text().replace(old, ''.join(branches) + old))
    suite['version'] = '2-exploratory'
    (out / 'suite.json').write_text(json.dumps(suite, indent=2) + '\n')


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('out', type=Path)
    extend(cli.parse_args().out)
