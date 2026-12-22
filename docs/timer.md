# SP-001 · An interpolated SwiftUI timer stalls in a stack

**Provisional discrepancy.** In the [first partial Apple run](https://github.com/calube/simparity/actions/runs/51111302026/job/157832171923), both original builds advanced the stacked interpolated label (0:06 to 0:10 and 0:03 to 0:07) on iPhone 15, iOS 18.6 (22G86), Xcode 16.4 (16F6), x86_64. The first duplicate build detected both retry failures. The job stopped before completing all three pairs of builds. The [sanitized test tree](../tests/fixtures/xcode16-duplicate.json) preserves assertion structure for parser tests only. No score can be assigned from this run.

The [external application](evidence.md#an-unchanged-app-and-a-possible-timer-gap) displayed two unchanged timer labels. The reduced project narrows the problem to a difference between two SwiftUI text initializers.

## Minimal fixture

```swift
@State private var start = Date()

var body: some View {
    VStack {
        Text("\(start, style: .timer) ago")
            .accessibilityIdentifier("elapsed")
    }
}
```

[Live fixture](../Countertop/Countertop/SwiftUIProbes.swift) · [Shared tests](../Countertop/CountertopUITests/CountertopUITests.swift) · [Linux transcript](../evidence/linux-v1/1-original/isim.log)

The test launches a fresh app per case, reads the label, waits four seconds outside the app and reads it again. Both samples must be present and nonempty. The test checks for change. It makes no assumption about language, exact elapsed seconds or clock formatting.

| Probe | First sample | Second sample | Original Linux builds |
| --- | --- | --- | --- |
| Interpolated text alone | 0:00 ago | 0:04 ago | Passed 3/3 |
| Same text in a VStack | 0:00 ago | 0:00 ago | Failed 3/3 with timer.didNotAdvance |
| Direct date text in a VStack | 0:00 | 0:04 | Passed 3/3 |

The sample values above are from the first trial. There are also [independent headless captures](../evidence/timer) from the reduction process. The screenshot script waits one second before the first sample, so its timestamps can differ from XCTest.

## Change one detail at a time

On the same Linux profile, the [experiment](../experiments/timers.py) builds temporary copies, captures the screen twice four seconds apart and records each view tree. These additional observations are exploratory and outside the seven-probe score.

| Contents of the stack | First tree | Second tree |
| --- | --- | --- |
| Interpolated with suffix | [0:00 ago](../evidence/timer/variants/interpolated/early.txt) | [0:00 ago](../evidence/timer/variants/interpolated/late.txt) |
| Interpolated without suffix | [0:00](../evidence/timer/variants/interpolated-only/early.txt) | [0:00](../evidence/timer/variants/interpolated-only/late.txt) |
| Direct date initializer | [0:01](../evidence/timer/variants/direct/early.txt) | [0:05](../evidence/timer/variants/direct/late.txt) |
| Interpolated next to a direct timer | [0:01 ago and 0:01](../evidence/timer/variants/direct-and-interpolated/early.txt) | [0:05 ago and 0:05](../evidence/timer/variants/direct-and-interpolated/late.txt) |

After [Linux setup](experiment.md#prepare-a-linux-worker), run the following from the root in Bash. The script writes a fresh runs/timers directory.

```bash
source activate.sh
python3 experiments/timers.py
```

## Working hypothesis and closure criteria

A neighboring direct timer may trigger updates that an interpolated label alone does not request. Removing the suffix did not restore ticking. Inspect [the upstream formatting code at the tested release](https://github.com/kolabs-dev/isim/blob/a9d8a1b82ef570e925c3d950706c8e8447f59a91/isim/swift/overlays/SwiftUI/Text%2BFormatting.swift). The results do not establish the cause.

1. Obtain the same three probes on Apple’s Simulator. If both runtimes fail, investigate the test and assumptions before proposing a runtime fix.
2. If Apple advances and Linux stalls, trace refresh scheduling in an isolated upstream regression test. Keep the single timer alone to avoid masking the problem.
3. Test a candidate patch with the same suite and device profile. Require three passes per backend on all timer probes, intact checkout controls and no losses on the other probes.
4. Repeat the untouched external app journey and retain both timestamped observations. Only then mark the original report resolved.
