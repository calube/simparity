# External-app compatibility experiments

Milestone 4 asks whether the measured runtime is useful outside SimParity's own fixture. An app only counts when it is independently maintained, pinned to an immutable public revision, built without source changes, and exercised through at least two paired Linux and Apple journeys. A Linux-only success is an **unverified candidate**, not parity evidence.

## Candidate 1: SwiftUI View Lifecycle

The first adapter targets Ole Begemann's MIT-licensed [SwiftUI View Lifecycle](https://github.com/ole/swiftui-view-lifecycle) at commit [`14f55a35db7e3845cd99b159c2d3ee41bcac023c`](https://github.com/ole/swiftui-view-lifecycle/commit/14f55a35db7e3845cd99b159c2d3ee41bcac023c). That upstream commit has 33 tracked files. The project, source revision, expected source-tree digest and file count, app output, device profile, action scripts, evidence files, and assertions are versioned in [`view-lifecycle.json`](../experiments/external/view-lifecycle.json).

The adapter fails closed unless the checkout is at that exact commit, clean, free of ignored files and pre-existing build output, and still byte-and-mode identical after building and driving the app. The build runs with the measured cumulative SP-002 runtime. Public source is isolated in a disposable checkout; the harness passes arguments directly without evaluating manifest text in a shell.

Two journeys are declared:

1. **Conditional content:** open `if/else`, observe the switch and `on` branch, toggle once, then require the switch and branch to report `off`.
2. **Elapsed time:** open the same screen in a fresh state, capture both timer labels, wait four seconds, then require every captured timer to advance.

The first journey reproduces a user interaction already observed in the original Linux exploration. The second deliberately revisits the timer discrepancy that SP-001 repaired in the controlled fixture. The prediction is that both pass with the cumulative candidate. A build error, changed source, missing evidence, a false UI state, or a stalled timer disproves that prediction and fails the job.

## Evidence states

The machine-readable `result.json` never promotes a Linux observation to a paired result:

| Outcome | Meaning | Credit toward M4 |
| --- | --- | ---: |
| `unverified_candidate` | Build and both declared Linux journeys passed; Apple reference is absent. | 0 |
| `linux_red` | The app ran but a declared Linux assertion failed. | 0 |
| `incomplete` | Tooling, source integrity, build, launch, or evidence collection failed. | 0 |

Linux collects three trials in clean worktrees using the same SP-002 build. Each trial starts with fresh simulator state for both journeys. If a trial fails, the job collects the remaining trials before reporting failure. The archive retains each trial separately.

Three Apple jobs start after the Linux job and both fixed comparisons finish successfully. Each builds the same pinned revision, installs it on a fresh iPhone 15 simulator, and runs two XCUITests from a separate host. CI requires the pilot profile of iOS 18.6 (22G86), Xcode 16.4 (16F6), and x86_64. Each archive keeps the XCTest bundle, switch and timer snapshots, and portable XCTest export. Stable pairing requires three valid samples per platform under the same contract. M4 also requires two additional apps.

Completed samples record `collection_seconds` from source and runtime checks through evidence validation and cleanup. Build and test timings remain available for individual phases. CI step duration also includes fetching or checking out the source.

## Candidate 2: HabitTracking

The [Linux feasibility report](https://github.com/calube/simparity/tree/d75778948b4a97364028277f96febdbebeafe103/experiments/external/habittracking) records the missing `UserDefaults.data(forKey:)` declaration and the effect of exposing the existing selector in a copied SDK. It includes the unchanged source revision, compiler evidence and two locally observed persistence journeys.

The Linux compiler experiment runs after fixed-cohort collection. It builds the pinned 21-file project and type-checks the Foundation fixture twice with the same Swift toolchain. Each arm has its own fresh source checkout, copy of SP-002 and compiler caches. The only difference is the declaration under test. The stock arm should reproduce the missing-member error from both commands. The patched arm should pass both commands and produce the expected app bundle. The workflow archives each log, its digest, the source and compiler identities, and the two header digests.

After ViewLifecycle collection succeeds, Xcode 16.4 type-checks the same fixture and builds the same project using the Intel simulator SDK with signing disabled. The predicted Apple outcome is exit 0 for both commands. Match the source revision, inventory and fixture digest across the two compiler artifacts from the same CI attempt. Both records are unscored. M4 still requires three independent trials of the same two user journeys on each backend.

The journey comparison keeps a fixed inventory of two behaviors. Saving starts from a visible list without the test habit, then requires one matching entry after saving and again after relaunch. Completion compares the visible target count before two increments, after them, and after relaunch. It also checks that a separate habit stays at zero. Each journey starts in a disposable app container on Linux and a freshly installed simulator on Apple. Missing views, results or observation attachments invalidate collection. Complete observations that disagree with the expected state produce a recorded failure.

The comparison replays three trials from each backend, verifies raw evidence hashes and reports stable pairs, failures, and elapsed times. Each Linux launch must have a unique process identity and a matching termination in the retained console log. The Linux runtime must match the scored SP-002 build, and Apple requires the iPhone 15 iOS 18.6 (22G86) Intel reference. The HabitTracking scorecard is published separately from v1 and cohort 2.

Each Apple journey must retain its native XCResult alongside the portable test and attachment exports. Replay checks the bundle's plist, SQLite header and referenced root files. A missing, malformed or reused bundle makes comparison incomplete.
