# Contributing

Start with a small, observable behavior. Read [the measurement rules](docs/measurement.md) and [the first investigation](docs/timer.md). Contributions to this repository are under [Apache 2.0](LICENSE).

## Report a discrepancy

Include the app revision or minimal source, test identifier, device model, actual OS and Xcode builds, Linux runtime and toolchain versions, commands and repeated observations. Report a missing backend as unpaired. Redact personal information, local paths and credentials. Never upload Apple runtime files or SDKs.

## Add or repair a probe

1. Add the smallest fixture to Countertop and one uniquely named XCTest method. Use observable assertions, stable identifiers and a neighboring control. Avoid platform conditionals that change the expected result.
2. Register the stable behavior ID in suite.json. Deliberately break the feature and verify the test fails for the intended reason. Keep the checkout mutation and probes working.
3. When a fixture or denominator changes, version the cohort, preserve its earlier evidence, and update the archive replay test explicitly. Never overwrite a historical run. Retest the previous cohort from its original commit.
4. Run `python3 -m unittest discover -v` and the collectors in the [README](README.md). Include before and after results and note any unavailable backend. Keep diagnostic bundles in CI artifacts. Commit only small sanitized evidence.
5. For a runtime fix, link the upstream change and compare the same source under both versions before updating the pin.

Use disposable workers for unfamiliar code. Build scripts and packages can execute arbitrary commands. Do not grant signing credentials or production access to a test job. Separate device folders help reproducibility but provide no security isolation.
