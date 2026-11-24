# Landing failure intake evidence

On 2026-11-24 the independent planning review accepted the contract at SHA-256
`c118e8be72cdce0e422ace750da3427e084b4064e4bdc9d9b61e7b8c24957a73`.
The contract bounds journal reads and keeps the observations outside the
incident lifecycle.

- `python3 scripts/testing/test-rsi-sweep.py` passed 57 tests covering the
  aggregation, read limits, malformed input, and lifecycle invariance.
- `python3 -m py_compile scripts/ai/lib/rsi_sweep.py scripts/testing/test-rsi-sweep.py`
  and `git diff --check` passed.
- `scripts/ai/aq-rsi sweep --dry-run --json` reported an absent journal with an
  isolated empty delegation directory. With two current records in the
  producer's timestamp format, it reported one group with count two and zero
  invalid rows. The fixture used a synthetic check and PR number.
- The existing `ai-rsi-sweep.timer` was active on the host. Execution by the
  installed timer is deferred as of 2026-11-24 until the service checkout
  includes this change. Verify the next real sweep reports
  `observations.landing_failures` in its JSON output.
