# RSI post-deployment watch

Status: Draft for planning review.

## Problem and outcome

A merge can leave the running host unchanged. When a new system closure does reach the host, the ordinary RSI sweep scans the same sources at the same cadence. It has no evidence that those observations came after a deployment. Operators need focused triage during that window with continued coverage of unrelated failures.

## Scope and domain contract

- NixOS owns the active system closure. The observer samples the kernel-resolved target of the host's `/run/current-system` and validates the expected Nix store system path. Confirm on the live host that the scheduled service can read the same target as the operator. A Git SHA, deploy request, or profile generation counter alone supplies no activation evidence.
- The scheduled RSI sweep owns the watch. It persists the last valid observation and current watch atomically alongside its existing state. An observation records the system identity, observation time, and boot ID. The first valid sample establishes a baseline. A different valid closure opens or supersedes a watch, including a rollback. Reboot or redeploy of the same closure preserves the current watch. A missing or invalid sample preserves the last valid identity and makes coverage unknown.
- Existing adapters own their evidence. Each required observation has a source, scope, outcome, and freshness timestamp. Inspect failed systemd units first. Mark units whose effective deployment definitions changed as in scope only when the before/after mapping is verifiable. Missing mapping makes focus unknown and still runs the complete baseline. Preserve existing incident fingerprints and deduplication.
- A credible new failure or observed recurrence in a verified changed scope goes to RSI triage on its first fresh observation. Pre-existing failures keep their current handling. Deployment proximity establishes a correlation for diagnosis. Existing approval and remediation rules remain in force.

## Proposed first slice

Use the existing sweep timer. Start the watch clock at the first observation of a changed closure. Finish only after two consecutive complete, clean scheduled sweeps that exercise the configured in-scope sources, with the most recent sweep covering the minimum quiet period of two timer intervals. Missing, stale, skipped, or failed observations break the consecutive coverage streak. A missed interval or reboot breaks the streak and preserves the record. Use a 60-minute review deadline and surface incomplete coverage or unresolved regressions as requiring attention. Keep gaps and their causes visible in persisted status.

Each activation observation may miss changes that both activate and revert between samples. Feature toggles and integrations that leave the closure unchanged need a separate authenticated exposure producer and domain map. Capture that work as a follow-up. Changing timer cadence is also follow-up work.

## Plan and acceptance

1. Confirm the scheduled unit can read real activation and boot identity under service confinement. Define a versioned state contract and migration for existing RSI state. Read/update under the existing sweep lock, if suitable. Verify the rollback behavior before shipping.
2. Wire the observer and watch state into the existing sweep and run the full baseline every time. Use existing incident reporting and add an aq-qa integration check and live dashboard state. Surface sampled identity, focus scope, coverage, first credible regression, deadline, and disable control through the existing surfaces.
3. Verify initial baseline, changed closure, same-closure reboot, rollback, superseding deployment, missed schedule, unavailable source, and stale evidence. Prove an unrelated baseline finding still surfaces, a confirmed in-scope recurrence reaches triage on its first observation, and a pre-existing issue retains its handling.
4. Exercise the scheduled observer with real host inputs. Obtain approval for any activation needed to prove closure transitions on a validation host. Verify aq-qa and dashboard show matching coverage and intervention state. Disable the watch via deployment configuration to verify the ordinary sweep keeps running and the active watch retains its last evidence.

Implementation begins after independent planning review settles the state contract, required source mapping, and the quiet-window and deadline semantics. Land and validate the landing-failure intake independently.
