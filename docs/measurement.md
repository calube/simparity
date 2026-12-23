# Measurement contract

The unit of comparison is one named test of a behavior on a specified profile. A paired pass means the same assertions held in both implementations. Two screenshots that look alike do not establish that the same order was submitted, and a passing timer assertion only shows that the sampled label changed.

## What gets paired

[Suite v1](../suite.json) defines the ordered inventory, model, OS major, mutation and trial count. The runner hashes the suite, toolchain lock and exact bytes of both fixture trees, including the tests and project settings. It builds each variant in a fresh copy with separate device state. The model is iPhone 15. Linux selects the isim OS 18 profile. Apple selects the newest installed compatible iOS 18 runtime and records its exact version, build, Xcode and architecture. The shared major is a comparison scope. The two OS implementations have different provenance.

Each backend records three original and three mutated runs. The mutation changes the key used on retry. Both the unit and UI retry assertions must fail with the marker `retry.orderCount` on every mutated run. The unit control must report two orders instead of one from `XCTAssertEqual`. The UI control must report the failed `XCTAssertTrue` check for the one-order label. Each must have exactly one marked failure. The distinct-order control must pass. Other probes must retain their original result for the corresponding trial. Mutations do not count as additional matches.

Linux saves JUnit XML, a console log and environment metadata. Apple saves the structured `xcresulttool get test-results tests` export, Xcode log and environment metadata. These files are the portable comparison inputs. Keep the full Apple result bundle alongside the run for debugging. Its binary contents are outside the portable hash set.

The reader checks file digests, explicit test inventory, source and suite hashes, unique sample IDs, repeated sets of raw file hashes, reused Apple device IDs, runtime consistency, exit status and assertion evidence. It recalculates outcomes from the structured results. The digests detect accidental drift and corruption. They cannot establish who produced a run. Only trust artifacts from a reviewed build and keep their CI provenance.

## Reading a result

| Classification | Definition | Response |
| --- | --- | --- |
| both_pass | Three passes on each backend | Count once as confirmed for this profile |
| linux_gap | Linux consistently fails, Apple consistently passes | Minimize and investigate the runtime or test driver |
| false_pass | Linux consistently passes, Apple consistently fails | Block reliance on this Linux result and reproduce immediately |
| both_fail | Both consistently fail | Investigate application, test or shared assumption. Matching failures earn no credit |
| flaky | Outcomes differ across repeats | Isolate timing, data or device state. No majority vote |
| skipped | One or more trials skip the test | Restore evidence before counting it |
| unpaired | A whole backend was intentionally omitted | Keep the result provisional |

A missing expected test, bad file digest, unsupported destination, rejected control or command error invalidates collection or comparison. It cannot be scored as a product failure or as evidence of parity.

- **Stable paired coverage** is the number of non-skipped, stable pairs divided by the planned inventory.
- **Confirmed share** is the count of both-pass probes divided by the entire planned inventory, including skipped and flaky probes. It is unmeasured if no stable pair exists.
- **False pass rate** is false passes divided by the stable pairs in which Linux passed. It is unmeasured with no such pairs. A zero count on a small cohort does not guarantee absence elsewhere.

The CLI uses a fresh output directory. Exit 0 from collection means valid measurements and controls. Exit 0 from comparison requires every probe to pass on both sides. Exit 1 from comparison means the scorecard has unresolved probes, including an explicitly single-sided run. Exit 2 means invalid input or incomplete evidence. The workflow preserves diagnostic artifacts on failure.

This first implementation scores named outcomes. It does not yet compare raw geometry, accessibility trees, rendered pixels, test performance or timing precision. [Next milestones](roadmap.md)

## SP-001 candidate gate

The original v1 measurements remain [archived separately](../evidence/paired-v1/README.md). In CI, `--stock` requires the unmodified Linux control and the same live Apple run to reproduce every archived v1 observation. All six stock samples must fail the stacked timer at the `XCTAssertNotEqual` assertion marked `timer.didNotAdvance`. A missing label or a different assertion cannot establish the stall. A changed observation or contract stops the experiment for investigation. The candidate receives a separate score, and every candidate pair must pass. Select it explicitly with `--sp001` at both collection and comparison. The candidate report includes the build recipe, patch and binary hashes under the Linux version. A missing or mismatched runtime identity invalidates replay.

## Cumulative SP-002 candidate

Use `--sp002` at collection and comparison. This build includes the cumulative SP-001 and SP-002 patch set. Its manifest binds both recipes, all four source patches, the Swift module, and the compiled SwiftUI and UIKit libraries. The two library hashes identify a specific build. Separate builds can have different library hashes.

For a paired comparison, supply a fresh SP-001 directory with `--baseline`. The candidate and baseline share the exact Apple collection. The reader rejects different Linux environments, the same library in both arms, overlapping sample IDs and reused Linux test output. The control must pass all seven v1 probes. On the [pilot](../experiments/cohort2/README.md), it must also pass four new behaviors and reproduce only the final button absence failure in the sheet test in every sample. Any other baseline is outside this experiment. Inspect `baseline.json` alongside `report.json` and keep all unpaired results provisional.
