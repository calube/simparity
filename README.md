# SimParity

**Can a cloud agent trust what it just saw on Linux?** SimParity runs the same Swift tests against [isim](https://github.com/kolabs-dev/isim) on Linux and Apple’s Simulator on macOS. It records where the results agree, where they diverge, and where evidence is missing.

The long-term goal is an open-source platform where an agent can build a compatible iOS project on Linux, inspect a running screen, exercise a user journey, and know which observations still require an Apple run.

[Initial evidence](docs/evidence.md) · [Timer investigation](docs/timer.md) · [Roadmap](docs/roadmap.md) · [Measurement rules](docs/measurement.md) · [Contributing](CONTRIBUTING.md)

## First measurements

**22 December 2026.** Seven probes, three fresh trials per build, one deliberate regression. On Linux, six probes passed every time. An interpolated SwiftUI timer inside a stack stayed at zero. **Apple passed all seven probes in all three trials.** [The stock reference](evidence/paired-v1/README.md) confirms 6/7 pairs with one Linux gap and zero false passes.

In a [paired follow-up](evidence/sp001-paired-v1/README.md), the isolated SP-001 SwiftUI patch restored the stacked timer and matched Apple on **7/7** probes. The stock runtime still reproduces the gap.

| Behavior | Stock Linux original | Linux with duplicate-order bug | Apple original |
| --- | ---: | ---: | --- |
| Distinct order keys create distinct orders | 3/3 | 3/3 | 3/3 |
| A lost response and retry create one order | 3/3 | 0/3 | 3/3 |
| UI shows a single order after retry | 3/3 | 0/3 | 3/3 |
| Reinserting a conditional view resets local state | 3/3 | 3/3 | 3/3 |
| Standalone interpolated timer advances | 3/3 | 3/3 | 3/3 |
| Interpolated timer inside a VStack advances | 0/3 | 0/3 | 3/3 |
| Direct timer inside a VStack advances | 3/3 | 3/3 | 3/3 |

The two retry failures are intentional. Both test layers must catch the duplicate. [Read the six runs](evidence/linux-v1/run.json), [inspect the first UI test log](evidence/linux-v1/1-original/isim.log), or [see the raw assertion failures](evidence/linux-v1/1-duplicate/CountertopUITests.junit.xml).

| Lost response | Correct retry | Deliberate regression |
| --- | --- | --- |
| <img src="evidence/baseline/lost.png" width="185" alt="No reply yet, one order committed"> | <img src="evidence/baseline/retry.png" width="185" alt="Receipt 104 and one order"> | <img src="evidence/duplicate/retry.png" width="185" alt="Receipt 105 and two orders"> |

These captures come from the [original Linux experiment](docs/evidence.md). The in-memory cafe drops its first response. Both versions display “Order confirmed.” The order count reveals which one is wrong.

## Try it

From the repository root, use Python 3.11 or newer. No third-party Python packages are needed.

```bash
python3 -m unittest discover -v
python3 -m simparity compare --linux evidence/linux-v1 --out runs/replay
```

The second command deliberately exits **1** because the reference is absent. Open `runs/replay/summary.md` and `report.json`. Use a new output directory for each command so older results cannot leak into a later run.

### Collect a fresh pair

On an x86_64 Debian 13 worker, [provision the dependencies](docs/experiment.md#prepare-a-linux-worker). The pinned tools require about 1.2 GB of downloads and 6 GB of free space.

```bash
python3 setup.py
python3 -m simparity run linux --out runs/linux
```

On macOS, use the same checkout with Xcode 16 or later, a matching iOS 18 runtime and the iPhone 15 device type available.

```bash
python3 -m simparity run apple --out runs/apple
```

Bring both output directories to the same checkout, then run the comparison.

```bash
python3 -m simparity compare --linux runs/linux --apple runs/apple --out runs/comparison
```

These commands measure stock isim, which returns comparison exit 1 on the recorded gap. The [GitHub workflow](.github/workflows/compatibility.yml) also builds the [isolated SP-001 runtime](experiments/sp001/README.md). It requires the fresh stock control to reproduce the archived v1 observations and the patched runtime to pass every probe against the same Apple collection.

```bash
bash experiments/sp001/build.sh
python3 -m simparity run linux --sp001 --out runs/sp001
python3 -m simparity compare --sp001 --stock runs/linux --linux runs/sp001 --apple runs/apple --out runs/paired
```

An individual collector succeeds when it captures valid evidence and verifies the negative controls. **Only the comparison can confirm the suite.** The overall check stays red on a real discrepancy.

For interactive agent sessions, [build and drive a sample app over JSON Lines](docs/experiment.md#drive-the-app-from-an-agent). To investigate the timer behavior, [reproduce the four variants](docs/timer.md).

## Boundaries

SimParity is a test harness. The Linux backend uses isim’s independent implementations of SwiftUI, UIKit, and XCTest. Its selected model and OS version are profiles. Results apply to the tested fixtures and versions only. No Apple SDK, simulator runtime, signing credentials, or third-party toolchain binaries ship in the repository. Keep release verification on Apple’s tools and check hardware-specific behavior on devices.

[Apache License 2.0](LICENSE) · [Attribution and third-party notices](NOTICE)
