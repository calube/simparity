# Exploring 25 new behaviors

Run `python3 experiments/cohort2/extend.py runs/cohort2` in a clean checkout. Follow the [pilot instructions](README.md#reproduce) with `runs/cohort2` in place of `runs/pilot`. Use fresh devices. The compatibility workflow keeps v1 separate, then measures this 25-new-behavior cohort on the same revision. The original five pilot behaviors remain in the expanded inventory and the published pilot evidence stays immutable.

The generated suite retains the seven v1 tests as cross-checks and the five pilot cases. Each row adds four more tests to the corresponding pilot case.

| Area | Additional checks |
| --- | --- |
| State | Sibling state, reorder, insertion, child binding |
| Text and layout | Horizontal geometry, Unicode update, accessible button name, live timer with suffix |
| Presentation | Navigation value, programmatic pop, full-screen cover return, alert cancellation |
| Lifecycle | Remount, task launch, task restart, change notifications |
| Storage | Last write, Unicode persistence, removing a value, independent keys |

## Fixture isolation experiment

On Linux with SP-001, the independent keys test wrote quantity before the last-write test could observe its default. The latter failed on the initial `Quantity 0` assertion in all three original builds. Giving the independent keys test a dedicated guests key and requiring its initial value fixed that failure in all three builds. The last-write test, timing, inventory and runtime stayed fixed. The fixture changed, so this is a test repair and earns no compatibility credit.

| Linux observations | Shared key | Isolated keys |
| --- | ---: | ---: |
| New behaviors passing every original trial | 22/25 | 23/25 |
| v1 cross-checks passing every original trial | 7/7 | 7/7 |
| Duplicate trials with both retry markers and passing distinct orders | 3/3 | 3/3 |
| Total collection seconds across six samples | 277.227 | 258.797 |

[Fixture hashes, JUnit hashes, failure IDs and timings](extended-linux.json) cover the two local runs. Neither run had skips, inconsistent outcomes or control drift. Apple observations and false pass rate remain unknown. The stricter JUnit reader also accepted the isolated run.

Both presentation tests failed at the final absence assertion. The sheet test observes the dismissal callback. The full-screen cover test observes a label set **before** dismissal starts. Do not assume the same fix applies to both. Compare each unchanged test on Apple and inspect the exact failing assertion before attributing a runtime gap.

## Isolated callback experiment

Prediction before the run was that the callback change would correct only the sheet. The same generated project and mutations were run using the [separate SP-002 recipe](../sp002/README.md) on top of SP-001. Fresh app copies and device data were used for each sample, with the same test command, observation order and timeouts. [Experimental observations](extended-sp002.json) are separate from the scored runtime. This rebuild has the same module and patch hashes as the earlier pilot experiment, but a different library digest. Binary reproducibility is unverified.

Across the six samples (268.985 s), the sheet was the only changed outcome. It passed 3/3 original trials after failing 3/3 on SP-001 alone. The cover still failed the final absence check 3/3. All seven v1 cross-checks passed in all originals, both retry markers fired in every duplicate build and distinct orders passed. That leaves 24/25 new Linux behaviors passing on this experimental build. Neither patch promotion nor an Apple comparison follows from the Linux result alone.

## First Apple collection attempt

The first expanded Apple sample reached the fixed 900-second `xcodebuild` command watchdog. The log contains 26 completed passing methods and the start of method 27; `testCoverReturn` passed, but the sample never completed or exported structured results. The run is incomplete infrastructure, not a scored pair, and the partial cover observation earns no compatibility credit.

The next revision raises only the outer `xcodebuild` process watchdog to 1,200 seconds for this expanded suite. Every XCTest wait, assertion, action, mutation, probe, device, trial and job deadline stays fixed. The result disproves the capacity hypothesis if the same sample does not complete or any control, inventory or outcome changes unexpectedly.
