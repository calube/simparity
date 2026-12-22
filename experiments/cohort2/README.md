# Cohort 2 pilot

These are five exploratory probes for the second cohort. The generated project keeps the original seven methods as cross-checks. They earn no extra coverage. The v1 scorecard and workflow are unchanged. Separate evidence is required before adopting any pilot result.

| Area | New expectation | Fault introduced by `--inject` | Marker |
| --- | --- | --- | --- |
| State and identity | A new explicit ID resets the local counter | Force a constant ID | `identity.reset` |
| Text and layout | Updating the receipt number preserves a literal percent sign | Advance the number twice | `text.percent` |
| Presentation | After the dismissal callback is visible, the sheet button is absent | Drop the callback result | `sheet.callback` |
| Lifecycle | Removing a child reports exactly one departure | Count the departure twice | `lifecycle.removal` |
| Persistence | Saving survives relaunch, transient edit state resets | Store the preference only in memory | `storage.relaunch` |

The presentation test first requires the callback, then immediately checks for a stale button. These are separate assertions. A missing callback is a different failure from a button that outlives it. The injected faults alter application code only.

## Reproduce

From the repository root create a fresh directory per experiment. Use the same revision and inputs on both workers.

```bash
python3 experiments/cohort2/prepare.py runs/pilot
python3 experiments/cohort2/prepare.py --inject runs/pilot-broken
```

On Linux, [prepare the pinned tools](../../docs/experiment.md#prepare-a-linux-worker) in the root checkout and build [SP-001](../sp001/README.md) there. The generated checkout uses its own suite, project and output directories. From the repository root run the following for each generated directory.

```bash
root="$PWD"
cd runs/pilot
ln -s "$root/.tools" .tools
mkdir runs
ln -s "$root/runs/sp001-tools" runs/sp001-tools
python3 -m simparity run linux --out runs/stock
python3 -m simparity run linux --sp001 --out runs/patched
```

On a Mac, run `python3 -m simparity run apple --out runs/apple` inside the corresponding generated checkout. Transfer the Apple collection to the matching Linux checkout. Preserve all raw bundles. Use two fresh report directories there.

```bash
python3 -m simparity compare --linux runs/stock --apple runs/apple --out runs/before
python3 -m simparity compare --sp001 --linux runs/patched --apple runs/apple --out runs/after
```

The stock v1 reproduction check belongs to the original checkout. The pilot has its own suite and fixture hashes. An exit of 1 can represent a valid red comparison. Exit 2 rejects missing or inconsistent evidence. Inspect the injected faults separately for the exact five markers on the five corresponding methods. Never score that variant as ordinary behavior.

The storage test needs a clean device before each trial. The simulator fixture uses UserDefaults and generates an isim privacy-manifest warning. This experiment is for testing only and has no distribution target.
