# Landing failure intake for RSI

Revision 2 for planning review, 2026-11-24.

PR #865 added a structured failure journal for landing. A failed Tier0 run, rejected review, exhausted review lanes, failed hosted check, or check timeout can now be recorded. The scheduled RSI sweep reads other signals and never sees these events. This leaves repeated failures visible in landing logs but absent from the sweep.

## Scope

Expose a bounded summary as `observations.landing_failures` in the existing `aq-rsi sweep --json` output. The systemd service already emits this output to the journal. Resolve the runtime delegation directory with the existing helper and read the `failure-events.jsonl` journal under its `outputs` and `aq-land` directories. The sweep runs as the primary user with read-only home access. A landing outside the canonical checkout must use the persistent delegation directory to contribute to that sweep.

Use the sweep start time as the UTC observation time. Read rows whose timestamp falls within the inclusive interval from 24 hours before that time through that time. Open the journal read-only and reject non-regular files. Capture the open file's size as the snapshot EOF. Read at most 1 MiB up to that offset, including a boundary byte when the file is larger. If that first byte is not LF, discard through the next LF and report the discarded prefix. Report a short read and process only complete lines received. Exclude and flag any trailing fragment without LF. Bytes appended beyond the captured EOF belong to the next sweep.

### Input contract

- Each complete LF-terminated row is a UTF-8 JSON object, with integer `schema` equal to 1, a UTC `at` timestamp in `YYYY-MM-DDTHH:MM:SSZ` form, and a 40-character lowercase hexadecimal `head_sha`. Booleans are excluded from integer fields. Reject unknown schemas and malformed rows.
- `kind` is one of `tier0_failed`, `review_exhausted`, `review_negative`, `ci_checks_failed`, or `ci_checks_timeout`. `pr` is required and either null or a positive integer within GitHub's signed 32-bit range. When `pr` is null, `branch` must pass Git's branch-name rules and be 1–255 printable ASCII characters. When `pr` is set, the branch is ignored.
- CI kinds require a nonempty `checks` array of objects with `name` values of 1–255 printable ASCII characters, with no leading or trailing whitespace. Use the exact `checks[].name` emitted by the producer and collapse duplicate names within a row. Reject the row if any name is invalid. Other kinds group under a null check name.
- Classify a complete row as invalid before testing its age. Valid timestamps outside the interval count as stale or future. `per_kind` counts each eligible input row once. Group counts include that row once per distinct check.

### Output contract

`observations.landing_failures` is an object with these fields, present in every sweep result:

| Field | Type and meaning |
| --- | --- |
| `status` | String enum `absent`, `unreadable`, `empty`, `read`. `empty` means a successful size snapshot of zero bytes. |
| `coverage` | Object with `bytes_read` (nonnegative integer, including any boundary byte), and boolean `tail_limited`, `leading_fragment`, `trailing_fragment`, `short_read`. |
| `invalid_rows`, `stale_rows`, `future_rows` | Nonnegative integers counting complete rows. |
| `per_kind` | Object mapping all five known kinds to nonnegative integer counts. |
| `groups` | Array of at most 25 objects with `kind` and `head_sha` strings, `pr` integer or null, `branch` string or null, `check` string or null, positive integer `count`, and `latest_at` UTC timestamp string as above. Set `branch` to null when `pr` is present. |
| `omitted_groups` | Nonnegative integer count of groups beyond the 25 returned. |

Order groups by descending count, then descending latest timestamp, then ascending `(kind, head_sha, pr or 0, branch or "", check or "")`. Use zero counters, false flags and empty groups for `absent`, `unreadable` and `empty`. Classify expected filesystem exceptions without exposing error text. Free-text details, log paths, check status/run IDs and reviewer outputs stay out of the observation.

The observation leaves incidents, health, sweep exit code and repair dispatch unchanged. A series of failure records alone cannot establish either an ongoing failure or recovery.

## Acceptance

- Exercise the normal sweep entry point with a fixture journal. Cover distinct heads and checks, event count versus expanded multi-check count, repeated events, missing identifiers, stale and future-dated rows, unknown schemas, and malformed records.
- Cover a file larger than 1 MiB, LF-aligned and mid-record tail starts, trailing fragments, concurrent append beyond the snapshot, and short reads. Distinguish absent, unreadable and empty inputs. Verify the sweep leaves journal bytes, size, permissions, ownership, and modification time unchanged. Access-time updates from the filesystem are allowed.
- Compare the normal `aq-rsi sweep --json` lifecycle state, health, and exit code with and without the fixture under otherwise identical inputs.
- After merge, verify the actual scheduled service reads the canonical delegation directory and emits the observation in its journal output. Record the first naturally occurring landing failure separately if the production journal is absent at activation.

The follow-on monitoring policy needs trusted changed-domain evidence to increase sensitivity after integrations and releases. Schema 1 records no changed paths or activation context. This slice leaves domain attribution, monitoring thresholds, and repair decisions to that follow-on. Stop using the observation by rolling back its consumer. Keep the producer and journal available for triage.
