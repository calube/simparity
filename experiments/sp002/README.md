# SP-002 · A dismissal callback can precede sheet removal on Linux

**Exploratory Linux observation, 22 December 2026.** Apple behavior is unknown. The [pilot](../cohort2/README.md) extends the unchanged v1 methods with five new behaviors in a separate project. No pilot result qualifies for the v1 score.

## Observation

After tapping Done, the sheet's `onDismiss` callback updates the underlying label to Dismissed. The UI test waits for that label, then immediately asserts that Done no longer exists. The stock and SP-001 runs consistently failed the final assertion. Separate diagnostic runs sampled again after the failure. The button was present on the first read and gone by the second, about 137 ms later on stock and 155 ms later on SP-001. The extra reads are diagnostics only.

In the [pinned presentation code](https://github.com/kolabs-dev/isim/blob/a9d8a1b82ef570e925c3d950706c8e8447f59a91/isim/swift/overlays/SwiftUI/Presentation.swift#L142-L150), programmatic dismissal starts an animation and invokes the callback immediately. The [experimental patch](on-dismiss.patch) passes the callback to UIKit's completion handler. It leaves the app, UI test, observation order and timing unchanged.

| Linux original builds | Stock | SP-001 | SP-001 + SP-002 |
| --- | ---: | ---: | ---: |
| Original seven probes passing every trial | 6/7 | 7/7 | 7/7 |
| New pilot probes passing every trial | 4/5 | 4/5 | 5/5 |
| Sheet assertion passes | 0/3 | 0/3 | 3/3 |
| Summed JUnit suite seconds across all six builds | 118.507 | 118.568 | 119.945 |

In all three additional duplicate-order builds per runtime, both retry markers fired, distinct orders passed and every other outcome held. In a separate injected build on each patched runtime, all five pilot tests failed at their specific markers and all seven original tests passed. The [observation record](linux-pilot.json) lists failing probe IDs, JUnit digests in unit/UI order, build identities and fixture hashes. It is a summary of local experiments, not a portable paired run. No Apple score or performance conclusion follows.

## Reproduce the candidate

Use a disposable checkout with the [pinned tools](../../docs/experiment.md#prepare-a-linux-worker). The following derives a separate build recipe from SP-001 and keeps the original runtime and manifest untouched. The experimental library has a different digest. Do not submit it to the harness as SP-001 or stock.

```bash
set -eu
test ! -e experiments/sp002/local-build.sh
sed -e 's|live-dates.patch")|live-dates.patch" "$root/experiments/sp002/on-dismiss.patch")|' \
    -e 's/sp001-tools/sp002-tools/g' \
    -e 's|^python3 -m simparity.overlay$|sha256sum experiments/sp001/live-dates.patch experiments/sp002/on-dismiss.patch|' \
    experiments/sp001/build.sh > experiments/sp002/local-build.sh
bash experiments/sp002/local-build.sh
python3 experiments/cohort2/prepare.py runs/sheet-pilot
root="$PWD"
source activate.sh
unset ISIM_ANIMATIONS ISIM_SKIP_LAUNCH_SCREEN
export ISIM_TEST_TIMEOUT=140
cd runs/sheet-pilot/Countertop
"$root/runs/sp002-tools/isim/bin/isim" test -project Countertop.xcodeproj \
    -scheme Countertop --device iphone15 --os 18 -resultBundlePath "$root/runs/sheet-result"
```

This command is a single smoke test. For the full experiment, build each variant from the generated fixture with independent app and device state, three times each. Keep both retry failures and inspect the exact JUnit assertions. The patch modifies isim by Kevin Oliveira under [Apache 2.0](../../notices/isim-LICENSE.txt). See the [notice](../../notices/isim-NOTICE.txt).

## Next check

Collect the same pilot under Xcode with no assertion or timing changes. If Apple also exposes the old button, investigate the observation contract before calling this a Linux discrepancy. Test interactive dismissal, immediate re-presentation, zoom transitions and cancellation separately before promoting the patch. Only the default programmatic sheet path was exercised here.
