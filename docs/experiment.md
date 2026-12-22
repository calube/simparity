# Reproduce the original Linux experiment

Use this guide to check the [initial findings](evidence.md). The original three tests and project live in [legacy/Countertop](../legacy/Countertop). The [current harness](../README.md) evolves separately.

## Prepare a Linux worker

Run from the repository root on **Debian 13 x86_64** with Python 3.11+, Bash, GNU tar, dpkg-deb, curl and about 6 GB free. A disposable worker needs no Apple login or Mac for this run. Review project build phases and dependencies before executing them. Keep production credentials off the worker.

On a minimal Debian 13 image, start with these packages during provisioning. The original run used a preconfigured development image, so other base images may need additional libraries.

```bash
apt-get update
apt-get install -y --no-install-recommends \
  python3 bash ca-certificates curl tar gzip xz-utils dpkg coreutils procps \
  build-essential git file fontconfig adwaita-icon-theme fonts-dejavu-core \
  libatomic1 libcurl4t64 libedit2 libffi8 libicu76 libncurses6 libpfm4 \
  libsqlite3-0 libstdc++6 libtinfo6 libuuid1 libxml2 libz3-4 libzstd1 zlib1g
```

As an unprivileged user, install the local tools and run the baseline and mutation.

```bash
python3 setup.py
python3 legacy/demo.py
```

[Setup](../setup.py) downloads approximately 1.2 GB, checks SHA-256 digests against the [lock file](../toolchain.lock.json), then extracts the tools into `.tools`. Cache that directory by lock digest on trusted builders. Each builder should use a separate writable checkout.

The [driver](../legacy/demo.py) copies the fixture twice. Each copy gets fresh device state. A successful run requires all three original tests to pass, then the retry unit test and UI test to fail on the injected duplicate order. The unrelated unit test must still pass. The driver also checks the recorded view text, receipt and screenshot files. It prints a new `runs/run-*/report.json` path even on an incomplete run after initialization. Check the exit status and the report’s `outcome`.

Compare `input_sha256`, the toolchain lock digest, states and named test outcomes with the [archived run](../evidence/report.json). Executable hashes, screenshot clocks and timings can vary.

## Drive the app from an agent

Run this in Bash from the repository root after setup.

```bash
source activate.sh
(cd legacy/Countertop && isim build -project Countertop.xcodeproj -scheme Countertop)
python3 agent.py legacy/Countertop/build/Countertop.app < retry.jsonl
```

For interactive use omit the input redirection. Read the initial JSON observation. Send one object per line and wait for a response after each action. The quit command ends the session without another observation.

```jsonl
{"tap":"submit","expect":{"status":"No reply yet","orders":"Orders: 1"}}
{"tap":"submit","expect":{"status":"Order confirmed","attempts":"Attempts: 2","orders":"Orders: 1"}}
{"quit":true}
```

- An observation includes identifiers, text, tree and PNG paths, and any mismatches. A null label means the identified view has no direct text. Children may have labels.
- Send `{}` to read again or `{"wait":1}` to delay by one second. The default wait after a tap is 0.35 seconds. For asynchronous screens, poll a bounded number of times for a state change. Repeated taps can duplicate an action.
- Request a unique identifier from the previous tree and assert the effect. Unknown or ambiguous targets and failed expectations end the session with a nonzero exit. A view tree may include offscreen content. It cannot establish hit testing or VoiceOver behavior.
- Each [agent process](../agent.py) creates a temporary device directory and control FIFO, then records its outputs under `runs/`. Multiple processes can read the same built app. Use [isim scripting](https://github.com/kolabs-dev/isim/blob/v0.36.0/docs/SCRIPTING.md) for gestures, text entry or deep links.

To repeat the concurrency check with the same bundle, run this in Bash after the build above. Inspect each trace for three observations, no mismatches and one final order.

```bash
mkdir -p runs
out=$(mktemp -d runs/sessions-XXXXXXXX)
pids=()
for i in 1 2 3 4; do
    python3 agent.py legacy/Countertop/build/Countertop.app < retry.jsonl > "$out/$i.jsonl" &
    pids+=("$!")
done
status=0
for pid in "${pids[@]}"; do wait "$pid" || status=1; done
cat "$out"/*.jsonl
test "$status" -eq 0
```

## Recheck the external SwiftUI app

Use [Ole Begemann’s project at the recorded revision](https://github.com/ole/swiftui-view-lifecycle/tree/14f55a35db7e3845cd99b159c2d3ee41bcac023c) in a separate checkout. Review its source first. In the same activated shell, from that checkout, run the following. The switch coordinates depend on the iPhone 15 profile.

```bash
isim build -project ViewLifecycle.xcodeproj -scheme ViewLifecycle
isim run build/ViewLifecycle.app --device iphone15 --os 18 --headless --script \
  'wait 0.5; taptext if/else; wait 0.5; dump views on.txt; tap 351 338; wait 0.5; dump views off.txt; shot off.png; quit'
unset ISIM_ANIMATIONS ISIM_SKIP_LAUNCH_SCREEN
isim run build/ViewLifecycle.app --device iphone15 --os 18 --headless --script \
  'wait 2; taptext if/else; wait 1; dump views before.txt; shot early.png; wait 4; dump views after.txt; shot delayed.png; quit'
```

Compare the state and appearance timer labels in both screenshots and trees. Keep the result separate from the original [captures](../evidence/ViewLifecycle/).

## Run a reference check on macOS

The initial experiment had no Apple Simulator run. On a Mac with Xcode and an installed simulator, use a matching iPhone 15 and iOS 18 runtime when available. Record the actual Xcode version, device and full OS version. From the repository root, run the following with the available simulator’s UDID.

```bash
cd legacy/Countertop
xcodebuild -version
xcrun simctl list devices available
xcodebuild test -project Countertop.xcodeproj -scheme Countertop \
  -destination 'platform=iOS Simulator,id=REPLACE_WITH_UDID' \
  -resultBundlePath "Countertop-$(date +%s).xcresult"
```

Repeat on a disposable copy with the expression change in [the archived report](../evidence/report.json) under `duplicate.change`. Inspect the individual results in the Xcode bundle. A build failure or missing simulator cannot count as successful defect detection.

The project skeleton and asset layout originated in `isim new`. See the [notices](../notices/) and [isim’s coverage notes](https://github.com/kolabs-dev/isim/blob/v0.36.0/docs/COVERAGE.md). No Apple SDK or runtime ships with this experiment.
