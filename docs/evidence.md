# What ran on Linux

**22 December 2026 · Initial Linux experiment · [Subsequent paired scorecard](../evidence/paired-v1/README.md)**

A Linux worker built and drove two SwiftUI projects. In a controlled checkout experiment, both builds displayed “Order confirmed.” Only one created a single order. The unit and UI tests caught the duplicate. A second, unmodified app exposed a question about SwiftUI timers that needs a matching Apple run.

These results establish that a Linux agent can exercise these specific paths. This experiment collected **zero paired Apple Simulator results**. There is no parity percentage to report.

[Reproduction guide](experiment.md) · [Machine-readable report](../evidence/report.json) · [Original fixture](../legacy/Countertop) · [Test driver](../legacy/demo.py)

## One retry, two different outcomes

The in-memory [cafe](../legacy/Countertop/Countertop/Checkout.swift) records the first order and drops its response. The user sees “No reply yet” and taps Retry. The original code reuses the order key. In a disposable copy the driver substitutes `orderKey + attempts` for `orderKey`, so each submission creates another order.

| Observation | Original | Injected bug |
| --- | --- | --- |
| First response lost | [1 attempt, 1 order](../evidence/baseline/lost.txt) | [1 attempt, 1 order](../evidence/duplicate/lost.txt) |
| Retry | [2 attempts, 1 order, receipt 104](../evidence/baseline/retry.txt) | [2 attempts, 2 orders, receipt 105](../evidence/duplicate/retry.txt) |
| [Unit test for distinct order keys](../legacy/Countertop/CountertopTests/CountertopTests.swift) | Pass | Pass |
| [Unit test for lost response and retry](../legacy/Countertop/CountertopTests/CountertopTests.swift) | Pass | Fail |
| [UI test for one order after retry](../legacy/Countertop/CountertopUITests/CountertopUITests.swift) | Pass | Fail |
| `isim test` | [Exit 0](../evidence/baseline/test.log) | [Exit 65](../evidence/duplicate/test.log) |

| First response lost | Original retry | Broken retry |
| --- | --- | --- |
| <img src="../evidence/baseline/lost.png" width="206" alt="No reply yet. One attempt and one order."> | <img src="../evidence/baseline/retry.png" width="206" alt="Order confirmed. Receipt 104, two attempts and one order."> | <img src="../evidence/duplicate/retry.png" width="206" alt="Order confirmed. Receipt 105, two attempts and two orders."> |

The seeded defect tests whether the assertions detect duplicate orders. The runner requires the expected failing tests, an unrelated passing test, and the visible duplicate. A process error alone cannot satisfy this control. The app uses no network, payment provider or external persistence.

## An unchanged app and a possible timer gap

The worker [built](../evidence/ViewLifecycle/build.log) Ole Begemann’s [SwiftUI View Lifecycle at 14f55a3](https://github.com/ole/swiftui-view-lifecycle/tree/14f55a35db7e3845cd99b159c2d3ee41bcac023c). All 33 files in the original source archive, including 17 Swift files, matched byte for byte after the build. The repository records the [revision](../evidence/ViewLifecycle/commit) and [MIT terms](../notices/ViewLifecycle-MIT.md).

- **Conditional content.** The agent opened the if/else screen and toggled the switch [on](../evidence/ViewLifecycle/on.txt) to [off](../evidence/ViewLifecycle/off.txt). The [log](../evidence/ViewLifecycle/toggle.log) shows the first branch appearing, disappearing, and the second appearing. The [final screenshot](../evidence/ViewLifecycle/off.png) shows the off state.
- **Elapsed time.** In a [separate run](../evidence/ViewLifecycle/delay2.log) with default animations, both the state and appearance timers read `0:00 ago` on the [first capture](../evidence/ViewLifecycle/early2.png) and [four seconds later](../evidence/ViewLifecycle/delayed2.png). The [first](../evidence/ViewLifecycle/before-delay2.txt) and [second](../evidence/ViewLifecycle/after-delay2.txt) view dumps agree. The [source](https://github.com/ole/swiftui-view-lifecycle/blob/14f55a35db7e3845cd99b159c2d3ee41bcac023c/ViewLifecycle/LifecycleMonitor.swift) formats these dates with `.timer`.

**Open question.** Does the same label advance on Apple’s Simulator under comparable conditions? Test a minimal view on each backend and retain both observations. The two captures alone cannot isolate a rendering, scheduling, or observation problem.

## Agent sessions

Four concurrent [agent](../agent.py) processes replayed [the same two taps](../retry.jsonl) against a shared build. Each session used its own device directory and reported two attempts, one order and no mismatches. The JSON Lines traces preserve the observations for sessions [1](../evidence/session-1.jsonl), [2](../evidence/session-2.jsonl), [3](../evidence/session-3.jsonl) and [4](../evidence/session-4.jsonl). Their local file paths are abbreviated. This single exercise does not establish throughput, sustained reliability or tenant isolation.

## Environment and timing

The worker ran Debian 13 x86_64, Swift 6.2.4, LLVM 21.1.8 and [isim 0.36.0](https://github.com/kolabs-dev/isim/releases/tag/v0.36.0). The [lock file](../toolchain.lock.json) pins the downloads. The [binary metadata](../evidence/baseline/binary.log) identifies the simulator target. The iPhone 15 and iOS 18 settings select an isim profile. All screenshots here come from isim’s independent runtime.

| Wall time on the prepared worker | Original | Injected bug |
| --- | ---: | ---: |
| Build | [3.564 s](../evidence/baseline/build.log) | [0.562 s](../evidence/duplicate/build.log) |
| Scripted launch, taps and captures | [2.115 s](../evidence/baseline/run.log) | [2.146 s](../evidence/duplicate/run.log) |
| Build tests and execute suite | 2.780 s | 2.685 s |

The [report](../evidence/report.json) records each phase, source and executable hashes, and the toolchain lock digest. The original ran first. Each number is one observation. Setup time is excluded. The UI script includes 1.6 seconds of intentional waits. Cache state was uncontrolled, so these numbers cannot establish a speedup.
