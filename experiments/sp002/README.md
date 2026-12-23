# SP-002 · Presentation dismissal accessibility on Linux

**Exploratory Linux observation, 22 December 2026.** This initial experiment measured only Linux. The [pilot](../cohort2/README.md) extends the unchanged v1 methods with five new behaviors in a separate project. No pilot result qualifies for the v1 score.

## Observation

After tapping Done, the sheet's `onDismiss` callback updates the underlying label to Dismissed. The UI test waits for that label, then immediately asserts that Done no longer exists. The stock and SP-001 runs consistently failed the final assertion. Separate diagnostic runs sampled again after the failure. The button was present on the first read and gone by the second, about 137 ms later on stock and 155 ms later on SP-001. The extra reads are diagnostics only.

In the [pinned presentation code](https://github.com/kolabs-dev/isim/blob/a9d8a1b82ef570e925c3d950706c8e8447f59a91/isim/swift/overlays/SwiftUI/Presentation.swift#L142-L150), programmatic dismissal starts an animation and invokes the callback immediately. The [experimental patch](on-dismiss.patch) passes the callback to UIKit's completion handler. It leaves the app, UI test, observation order and timing unchanged.

| Linux original builds | Stock | SP-001 | SP-001 + SP-002 |
| --- | ---: | ---: | ---: |
| Original seven probes passing every trial | 6/7 | 7/7 | 7/7 |
| New pilot probes passing every trial | 4/5 | 4/5 | 5/5 |
| Sheet assertion passes | 0/3 | 0/3 | 3/3 |
| Summed JUnit suite seconds across all six builds | 118.507 | 118.568 | 119.945 |

In all three additional duplicate-order builds per runtime, both retry markers fired, distinct orders passed and every other outcome held. In a separate injected build on each patched runtime, all five pilot tests failed at their specific markers and all seven original tests passed. The [observation record](linux-pilot.json) lists failing probe IDs, JUnit digests in unit/UI order, build identities and fixture hashes. The [original build instructions](https://github.com/calube/simparity/blob/290adb5791563720022cc3c4674280428788df16/experiments/sp002/README.md) describe that local experiment. No Apple score or performance conclusion follows.

## Reproduce the controlled comparison

From a fresh checkout with the [pinned tools](../../docs/experiment.md#prepare-a-linux-worker), collect the [stock and SP-001 v1 results](../../README.md) first. Keep all three Linux installations separate. The cumulative build derives its compiler commands from the existing SP-001 recipe and applies the cumulative SwiftUI and UIKit patch set in a temporary source tree.

```bash
python3 experiments/sp002/build.py
python3 -m simparity run linux --sp002 --out runs/sp002
python3 -m simparity compare --sp002 --linux runs/sp002 --baseline runs/sp001 --apple runs/apple --out runs/paired-sp002
```

Then repeat the [pilot protocol](../cohort2/README.md). Inspect both reports for each fixture. The pilot baseline must reproduce the stale button after the callback, including on duplicate builds. A missed callback is a different failure. SP-002 needs all twelve pilot passes and a separate clean v1 replay. A build can only be compared to a control collected with the same fixture and device profile.

The patch modifies isim by Kevin Oliveira under [Apache 2.0](../../notices/isim-LICENSE.txt). See the [notice](../../notices/isim-NOTICE.txt).

## Full-screen cover follow-up

The expanded cohort exposed a separate stale `Accept` button after the underlying `Home Accepted` label became observable. Apple passed the unchanged test in all three complete samples; the SP-002 callback-only build failed it in all three. A first repair that only made UIKit's XCTest snapshot traversal honor `accessibilityElementsHidden` stayed red. A second repair that only set the presenter flag in SwiftUI also stayed red. Those fixed-cohort failures rule out either layer alone.

The cumulative recipe now keeps a full-screen cover's presenter out of the accessibility hierarchy until the dismissal completion and makes the UIKit snapshot traversal stop below a container carrying that flag. It restores the presenter for both binding-driven and UIKit-initiated dismissal. It does not hide or change the fixture view, alter the animation, wait, assertion or denominator. The build reconstructs both affected binaries from the pinned Apache-2.0 source and records the SwiftUI binary, UIKit binary, source patches and recipe hashes in every sample.

The combined candidate passed all 32 behaviors in three fresh local original builds. Each of the three duplicate builds failed only `order.retry` and `ui.retry`; distinct orders and every other behavior remained stable. This is a verified Linux candidate, not exact-revision paired compatibility evidence. It earns no score until the published revision completes the Apple comparison and all CI gates.
