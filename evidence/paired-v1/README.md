# M1 · Apple reference for suite v1

On 22 December 2026, [run 51120894680](https://github.com/calube/simparity/actions/runs/51120894680) measured [e9e3c95](https://github.com/calube/simparity/commit/e9e3c95f42fb022d631701b7ec8d1f03bfd94d80) on both backends. **Seven stable pairs, six confirmed passes, one Linux gap.** No false passes among six stable Linux passes. No shared failures, skips, unstable or unpaired results. The comparison exited 1 because the stacked timer stalled on Linux.

| Behavior | Stock Linux passes | Apple passes | Result |
| --- | ---: | ---: | --- |
| order.distinct | 3/3 | 3/3 | Both pass |
| order.retry | 3/3 | 3/3 | Both pass |
| ui.retry | 3/3 | 3/3 | Both pass |
| state.reinsert | 3/3 | 3/3 | Both pass |
| timer.text | 3/3 | 3/3 | Both pass |
| timer.stack | 0/3 | 3/3 | Linux gap |
| timer.directStack | 3/3 | 3/3 | Both pass |

All three mutated trials on **each** backend failed both retry tests at the exact `retry.orderCount` marker. The distinct-order control passed and the other four outcomes stayed unchanged. These negative controls earn no additional credit.

For the stacked label the three original Apple logs recorded 0:03 → 0:07, 0:02 → 0:06 and 0:03 → 0:07. All three stock Linux logs recorded 0:00 → 0:00. The four-second sampling interval is a check for change only.

## Environment and audit trail

- [Apple](https://github.com/calube/simparity/actions/runs/51120894680/job/157866108033) used iPhone 15, iOS 18.6 (22G86), Xcode 16.4 (16F6), x86_64. Six distinct simulator instances took 3,674.314 seconds of summed collection time.
- [Linux](https://github.com/calube/simparity/actions/runs/51120894680/job/157866108268) used the iPhone 15 OS 18 profile on Debian 13 x86_64, isim 0.36.0, Swift 6.2.4 and Clang 21.1.8. The six samples took 102.662 seconds. Worker differences preclude a direct performance comparison.
- The original [scorecard](report.json), [Apple manifest](apple-run.json) and [Linux manifest](linux-run.json) preserve the contract, outcomes, timings and raw file digests. Both downloaded collections passed the harness validation. Offline replay reproduced the CI report byte for byte. Full logs and result bundles remain in Actions under its 14-day retention policy. The manifests alone cannot replay the raw assertions.

| Artifact | ZIP SHA-256 |
| --- | --- |
| apple | `6a2d100cd6fa299f08f58e91cf50774731e5fc74e7a118c4682549c01761f84a` |
| linux | `adfbf42d811a1d5def9713ae8b0b78bc4ed884a1049722b4343eabcb68c68c16` |
| comparison | `a532405c1405b96e1a4f950be754b20394808989d284c7557f6cd651a2dd611f` |

## Candidate replay

[SP-001](../../experiments/sp001/README.md) is a separate Linux build. Replaying its local six samples against this Apple artifact yielded seven confirmed pairs with zero false passes. Fresh CI must build and test the patch before promotion. This scorecard describes only the original runtime at the revision above.
