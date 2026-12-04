# RSI post-deployment watch, revision 2

Proposed for independent planning disposition. Owner outcome: surface regressions promptly after activation while preserving system-wide coverage. This slice consumes the existing scheduled sweep. A change of deployed NixOS closure is the first supported trigger. A merge alone supplies no host activation evidence. Same-closure feature enables need an authenticated exposure event in a later slice.

## Activation and scope

From ai-rsi-sweep.service, resolve /run/current-system with readlink -e semantics (all components must exist). Require a directory directly under /nix/store with a valid 32-character Nix base32 hash and a nixos-system- name. Read the kernel UUID from /proc/sys/kernel/random/boot_id. Re-sample both after collection and discard a mixed observation. Trust host root, the store, and the service mount namespace. Resolution detects broken and out-of-store links. A privileged actor can select another valid closure, so the observer cannot attest host integrity. Activations reversed between samples can go unobserved.

Compare system unit definitions and drop-ins under etc/systemd/system in the previous and observed closures. Verify effective FragmentPath and DropInPaths from systemctl show against the mapped files, including resolved content for store symlinks. Treat deleted units using the previous definition and verified absence in the current manager. Missing closures, ambiguous overrides, or unreadable inputs yield unknown focus. Record a dependency edge and its observed failing source before widening attribution beyond a changed unit.

Every sweep still runs failed-units, code-scanning, aq-qa-phase0, payload-audit, delegation-outcomes, service-error-rate, capability-audit, osi-layers, and attention-queue. Failed units cover the entire system manager. Journal error coverage uses RSI_SWEEP_ERROR_UNITS or the existing defaults ai-hybrid-coordinator, ai-aidb, ai-switchboard and command-center-dashboard-api. For each mapped unit require a fresh manager observation and journal query covering the interval since the preceding valid sample (initially since watch start). Record source, scope, observation interval, outcome, and incident fingerprint. A successful empty query supplies coverage. An unavailable journal or unknown mapping breaks the clean streak. A fresh in-scope regression or verified recurrence enters triage immediately. Preserve pre-existing and unrelated findings through ordinary handling.

## Persistent state and transitions

Use a separate JSON sidecar in RSI_STATE_DIR. Version 1 requires these keys, with UTC instants serialized as RFC 3339 and monotonic times as nonnegative seconds within the recorded boot.

| Field | Type and meaning |
|---|---|
| schema_version | Integer 1 |
| closure_hash, closure_path | Validated active store hash and complete canonical path. Compare complete paths for transitions. |
| previous_closure_path | Canonical prior path or null for first baseline |
| boot_id | Kernel UUID for last valid sample |
| watch_start_time, deadline | UTC instants or both null for baseline. Deadline equals start plus 60 minutes. |
| last_sweep_time, last_sweep_mono | UTC and monotonic start of last valid scheduled sample |
| first_clean_mono, consecutive_clean_count | Nullable monotonic start of clean streak and integer count, initially null and zero |
| status | baseline, watching, needs_attention, or quiet |
| coverage | Object with focus (known or unknown), source observations, gap reasons, unresolved fingerprints and superseded watch reference when applicable |

Serialize writers with a shared exclusive lock around read/transition/write. Write a temporary file in the state directory, fsync, rename and fsync the directory. Concurrent or duplicate processing of one scheduled invocation must advance at most once, keyed by boot and monotonic invocation start. An absent sidecar initializes a baseline on the first valid observation. Existing RSI ledgers require no conversion. Preserve unreadable, corrupt and unknown-version state and report a visible coverage error. Disablement preserves state and ordinary sweep operation. On re-enable treat elapsed unobserved time as a gap.

A new closure, including rollback, closes the prior watch as superseded with its evidence retained in sweep history and opens a new 60-minute window. Same-closure reboot resets the clean streak while preserving original start and deadline. Invalid identity retains the previous valid identity and breaks the streak. On each boot use monotonic time for streaks and the persisted UTC deadline across boots. A backwards UTC jump or untrustworthy clock makes coverage unknown and requires attention.

For the observed timer (15-minute interval, one minute accuracy, up to two minutes random delay), allow at most 18 minutes between scheduled sample starts. A larger gap resets the streak. Require three or more distinct consecutive complete clean samples spanning at least 30 monotonic minutes on one boot. For example, clean samples at minutes 0, 15 and 30 qualify. Samples at 0, 1 and 2 do not. A new clean sample after a gap starts at count one. On-time completion at the deadline qualifies. An unresolved incident or incomplete evidence at expiry latches needs_attention until operator disposition. Late clean samples cannot erase the missed deadline. Revalidate the timing contract on changes to the timer.

## Verification and delivery

1. Exercise first run, corrupt/future state, concurrent and repeated invocation, rollback, supersession, same-closure reboot at minute 45, clock anomaly, and disable/re-enable. Verify reboot leaves 15 minutes to the original deadline. Verify missing source, stale sample, out-of-store link, mid-sweep change, and unreadable prior closure all prevent quiet.
2. On a validation host observe real closure transitions under the scheduled service's confinement. Verify one changed-unit failure and one unrelated baseline failure remain visible, and a verified changed-unit recurrence reaches triage on its first fresh observation. Register an aq-qa integration check and expose matching closure, scope, coverage, first regression, deadline and disable state on the live dashboard. Owner authorizes any required deployment.
3. Replay the reported Dependabot incident as a boundary case. The first degraded audit reported zero blocking results. After recreation the new head reported a pip-audit execution failure. Track the CI check and review-disposition separately on their respective exact heads. Repeat delivery of identical evidence must not multiply an incident. Preserve recurrence history across heads without carrying approval forward. Missing reviewer evidence requires a receipt diagnosis. A failing audit needs its own job evidence. Neither event opens a host watch without observed activation. The separate landing-failure intake provides observations; automated cross-head diagnosis and remediation require separate acceptance.
4. Before implementation obtain independent planning disposition on this revision. Before publication obtain independent code review on the implemented subject. Before activation acceptance exercise aq-qa, the dashboard and disable control on the deployed configuration.
