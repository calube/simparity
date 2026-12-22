# SP-001 · isolated SwiftUI runtime experiment

The [pinned isim source](https://github.com/kolabs-dev/isim/tree/a9d8a1b82ef570e925c3d950706c8e8447f59a91/isim/swift/overlays/SwiftUI) formats date interpolation immediately. Direct date text instead requests a tick during view construction. If a neighboring direct timer refreshes the graph, the interpolated value can advance as a side effect. A static sibling did not produce that effect in the separate layout experiment.

The [local patch](live-dates.patch) preserves live date arguments, evaluates them at resolution time, and registers their localized text with the existing ticker. It keeps argument positions, ordinary strings and static date styles on the existing formatting path. No app or XCTest files change. This is an experimental build of the Linux runtime. The published isim release remains unchanged.

## Reproduce

Use a fresh Debian 13 x86_64 checkout with [the Linux dependencies](../../docs/experiment.md#prepare-a-linux-worker), including Git. Keep at least 2 GB free beyond the regular setup. The script downloads an additional source archive, verifies its SHA-256 and rebuilds just the SwiftUI overlay in a separate copy of isim under `runs/sp001-tools`.

```bash
python3 setup.py
python3 -m simparity run linux --out runs/stock
bash experiments/sp001/build.sh
python3 -m simparity run linux --sp001 --out runs/candidate
python3 -m simparity compare --linux runs/stock --apple runs/apple --out runs/before
python3 -m simparity compare --sp001 --linux runs/candidate --apple runs/apple --out runs/after
```

Bring a complete matching Apple run into `runs/apple` before comparing. Run comparisons independently. Exit 1 retains unresolved probes. Exit 2 rejects invalid evidence. Without Apple, omit both `--apple runs/apple` arguments and expect an unpaired result.

For the external holdout, run [the documented ViewLifecycle sequence](../../docs/experiment.md#recheck-the-external-swiftui-app) in two fresh source trees. In the second shell prepend the absolute path to `runs/sp001-tools/isim/bin` to PATH **after** sourcing activate.sh and before building.

## Identity and limits

The original fixture, suite and toolchain lock digests remain fixed. The candidate additionally records its recipe, patch, compiled module and dynamic library digests in each Linux observation. The module digest is pinned. Two independent builds produced identical modules but different library hashes. Each collection checks the library against its local build manifest and requires a single identity across every trial. Replay verifies the recipe, patch, module, file digests and consistency. As with stock evidence, provenance requires a trusted build and CI run. A digest alone cannot establish origin.

The probe measures label advancement over four seconds. It cannot establish full date formatting, localization, accessibility or power behavior. Test additional languages, reordered arguments, relative dates and teardown before generalizing.

The patch modifies isim by Kevin Oliveira under Apache 2.0. See [license](../../notices/isim-LICENSE.txt) and [notice](../../notices/isim-NOTICE.txt).

## Local observations on 22 December 2026

The unmodified release and an independent rebuild of the original sources each stalled in the stacked timer in three of three trials. With the patch, all seven original tests passed three times. Both retry tests caught the injected duplicate in every mutated trial and all unrelated results held. The [Linux candidate observations](../../evidence/sp001-linux/run.json) can be replayed locally with `python3 -m simparity compare --sp001 --linux evidence/sp001-linux --out runs/sp001-replay`. These observations alone provide no Apple score.

A separate development build of the patch also advanced both elapsed labels in the unchanged ViewLifecycle application from 0:01 to 0:05 on three launches. The rebuilt unmodified runtime showed 0:00 twice on all three launches. All 33 source files matched the input archive after building. This holdout experiment is outside the seven-probe inventory.
