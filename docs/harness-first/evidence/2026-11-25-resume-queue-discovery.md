# Returning-agent queue discovery

The shared checkpoint had an outdated next action, and the resume CLI omitted the canonical catch-up queue. The host checkpoint now points to the pickup manifest. The CLI change makes the queue discoverable even when the handoff concerns another task.

Run `python3 scripts/testing/test-aq-resume.py` to exercise the CLI from a different directory with the queue present and absent. The shared-host claim probe accepted the first owner, rejected a competing owner, and released the claim. Use the primary checkout for claims because claim state is checkout-local.

Cross-provider cold-session pickup and independent review are deferred as of 2026-11-25 until another eligible provider session opens. The shared host carries the outstanding subjects and receipt instructions in .agent/collaboration/slice-hold-20261125/PICKUP.md.
