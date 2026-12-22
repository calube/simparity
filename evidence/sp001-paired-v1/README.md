# SP-001 · Same-run comparison on suite v1

On 22 December 2026, [run 51141637001, attempt 1](https://github.com/calube/simparity/actions/runs/51141637001/attempts/1) tested [5365a54](https://github.com/calube/simparity/commit/5365a54fa32de449ee0d50cc68c96a3d4e892706). Both Linux builds used the same Apple collection, source fixtures, test inventory and four-second sampling interval. Only the [experimental SwiftUI overlay](../../experiments/sp001/README.md) changed.

| Metric | Stock isim 0.36.0 | With SP-001 |
| --- | ---: | ---: |
| Stable pairs | 7/7 | 7/7 |
| Confirmed | 6/7 | 7/7 |
| Linux gaps | 1 | 0 |
| False passes among Linux passes | 0/6 | 0/7 |
| Shared failures, skips, unstable or unpaired results | 0 | 0 |

The only change was `timer.stack`. All three original stock trials stayed at 0:00. The patch advanced from 0:00 to 0:04 each time. Apple's original samples advanced from 0:02 to 0:07, 0:02 to 0:07 and 0:02 to 0:06. The assertion checks that the label changed. It does not measure timing accuracy.

Both retry tests failed at `retry.orderCount` in every mutated trial on all three builds. Distinct orders passed throughout. The other outcomes stayed fixed within each original and mutated pair. The stock report matched the [original reference](../paired-v1/report.json) byte for byte. The [patched report](report.json) records the full inventory, fixture hashes, device profile and overlay identity.

## Provenance

The [Apple job](https://github.com/calube/simparity/actions/runs/51141637001/job/157938739828) ran six fresh iPhone 15 simulators with iOS 18.6 (22G86) and Xcode 16.4 (16F6) on Intel. The [Linux job](https://github.com/calube/simparity/actions/runs/51141637001/job/157938739698) used the iPhone 15 OS 18 profile on x86_64, Swift 6.2.4 and Clang 21.1.8. Times sum six samples per build on different workers.

| Artifact and manifest | Seconds | ZIP SHA-256 |
| --- | ---: | --- |
| [Apple](apple-run.json) | 2465.896 | `9112addf8ef7c88e5204a9b436f47c7aa58c5357f11d91a0887d10593eff4d4d` |
| [Stock](linux-run.json) | 100.674 | `8090b61c0f327797bfee78261c8585567c02fe1939530bfffdfb3b4da3e60d5e` |
| [SP-001](sp001-run.json) | 100.582 | `3f892d2b3e28ecced07017ac2c9f1e1d0db41edfe06b8fcaec3798c89fe72b80` |
| [Comparison](https://github.com/calube/simparity/actions/runs/51141637001/job/157974164543) | — | `b2edd6c7aad7c66592f41357af7507f3b7e3d88de75830f81864aa3c450ed531` |

Offline replay reproduced both reports and the summary byte for byte. A second replay with [the stricter stall check](https://github.com/calube/simparity/commit/00c71dc1af0415c973ad7587eac1393d5f12e669) verified the exact assertion in all six stock samples. The manifests retain file digests and outcomes. Full replay requires the raw Actions artifacts, which expire after 14 days. These results apply only to this revision and cohort.
