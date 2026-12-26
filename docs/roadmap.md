# From compatibility measurements to an open platform

A cloud agent should be able to check out an iOS app, build a compatible target, observe and drive a screen, detect a regression, and explain which results need confirmation in Xcode. An agent must never change application behavior just to satisfy a substitute runtime.

## What we optimize

For a fixed, versioned set of behaviors, **increase the number of probes that reliably pass on both backends while keeping the number of false passes at zero**. A false pass occurs when Linux passes a probe that Apple’s Simulator fails. It is the most dangerous discrepancy for a coding agent.

Count each behavior once. Repetitions measure stability. The initial denominator is seven, including the failing timer. Report stable paired coverage, false passes, shared failures, skipped or unstable tests, and unmeasured behaviors alongside every score. Record elapsed time as a secondary measure. See [how the score is calculated](measurement.md).

## Milestones

| Milestone | Exit condition | Evidence |
| --- | --- | --- |
| 0. Reproduce the Linux result | Three independent original builds and three mutated builds. Both retry tests detect the duplicate every time. | [Measured on Linux](../evidence/linux-v1/run.json) |
| 1. Establish the Apple reference | Collect seven stable pairs on the named device profile. Both negative controls must fire on both backends. Publish the scorecard and environment details. | [Measured on PR #3 · seven stable pairs](../evidence/paired-v1/README.md) |
| 2. Close one discrepancy | Demonstrate a failing minimal case before the fix and a passing pair after it, with the other six behaviors preserved and no false passes. | [Measured on PR #3 · 6/7 → 7/7](../evidence/sp001-paired-v1/README.md) |
| 3. Grow coverage | Define a second cohort of at least 25 probes across five areas. Preserve the v1 scorecard and run both cohorts on the same revisions. | [32 stable paired behaviors on PR #5](https://github.com/calube/simparity/actions/runs/51338423818) · [verified again on main](https://github.com/calube/simparity/actions/runs/51373835881) |
| 4. Prove usefulness outside the fixture | Build three independently maintained open-source apps unchanged. Pair at least two user journeys per app, capture failures and measure time to a verified result. | [2 of 3 apps](external-apps.md) · [ViewLifecycle and HabitTracking verified on main](https://github.com/calube/simparity/actions/runs/51945943324/attempts/1) |
| 5. Serve cloud agents | Return a machine-readable result for each operation, with versioned evidence and a reason to escalate when support is unknown. Demonstrate isolated parallel jobs on separate disposable workers. | Proposed |

Start cohort 2 with state and identity, text and layout, navigation and presentation, async lifecycle events, and persistence across relaunch. Select tests from real application failures and weight false passes above cosmetic differences. Keep a separate holdout set of unmodified third-party journeys to detect overfitting to the examples.

## How a gap gets closed

1. **Observe.** Identify an app revision and a user-visible expectation. Save the same input, actions and environment for both backends.
2. **Minimize.** Reduce the difference to a tiny public fixture with a working neighboring case. Include evidence that the assertion fails for a known defect.
3. **Classify.** Reproduce three times on each backend. Resolve missing runtimes, flaky fixtures and test defects before assigning a runtime bug.
4. **Repair.** Contribute a regression test and fix to the responsible upstream project when possible. Keep the application fixture unchanged across the fix.
5. **Promote.** Pin the candidate build. Rerun the full fixed cohort and the original app. Publish before and after results, including regressions. Reopen the gap if a supported version regresses.

## Engineering priorities

- **First** validate Xcode’s real result format, device selection and retry failures. Retain the complete result bundle with the CI run. Add a sanitized schema fixture to test the parser.
- **Then** reproduce the timer matrix on Apple hardware and compare it to [the Linux observations](timer.md). Confirm whether the issue is in invalidation, text formatting or observation.
- **Next** retain score history keyed by probe cohort, fixture digest, runtime build and device profile. Repeating a probe or dropping a failing test cannot improve the recorded cohort.
- **Later** add project adapters and an agent API for build, launch, observe, act and assert. Let an agent query exactly which behaviors were verified and on which versions. Use an explicit Mac fallback for unverified requirements.

The project does not aim to redistribute Apple software, replace release signing, claim device performance from a simulator, or promise compatibility with arbitrary App Store binaries.

Follow the [iteration log](https://github.com/calube/simparity/issues/1) and [Codex instructions](../AGENTS.md) for current experiments.
