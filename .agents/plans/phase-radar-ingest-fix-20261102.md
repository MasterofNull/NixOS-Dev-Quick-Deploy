# Plan: Fix Radar Ingest CVE Filtering, Frontier Scan State Poisoning, & Transcribe VTT Deduplication

## Objective
Fix the 4 root-cause bugs in our SOTA research/CVE ingestion and transcription tooling (`scripts/ai/aq-radar-ingest`, `scripts/ai/lib/frontier_scan.py`, `scripts/ai/aq-transcribe`) and wire `@indydevdan`'s YouTube Atom feed into `config/frontier-radar-registry.json` and `.agents/plans/frontier-evidence-intake/sources.yaml`.

## Scope Lock
- **In Scope**:
  - `scripts/ai/aq-radar-ingest`
  - `scripts/ai/lib/frontier_scan.py`
  - `scripts/ai/aq-transcribe`
  - `scripts/ai/aq-durable-sweeper`
  - `scripts/ai/aq-inhouse-gate`
  - `scripts/governance/tier0.d/check-inhouse-ci-courtesy.sh`
  - `config/activation-manifest.json`
  - `config/frontier-radar-registry.json`
  - `.agents/plans/frontier-evidence-intake/BACKLOG.jsonl`
  - `.agents/plans/frontier-evidence-intake/concepts.yaml`
  - `.agents/plans/frontier-evidence-intake/sources.yaml`
  - `.agents/plans/frontier-evidence-intake/scan-state.json`
  - `.agent/research/papers/yt-1v7ldJiyH-Y.json`
  - `.agent/research/papers/sota-oss-ai-cicd-gates-2026-11-02.json`
  - `.github/workflows/*.yml`
  - `scripts/testing/test-radar-ingest.py`
  - `scripts/testing/test-frontier-scan-due.py`
- **Out of Scope**:
  - Unrelated services, NixOS modules, or dashboard UI files.

## Acceptance Criteria
1. `aq-radar-ingest`:
   - Sorts `cisa-kev` vulnerabilities by `dateAdded` descending before slicing `[:limit]`.
   - Includes CVE/security keywords and agentic factory keywords in `DOMAIN_KEYWORDS` so security advisories and agentic videos score `>= 0.25`.
   - Parses YouTube Atom RSS feeds (`<yt:videoId>`, `<media:group><media:description>`) in `fetch_arxiv_papers`.
   - Handles `kernel-org-releases` in `fetch_security_advisories`.
2. `frontier_scan.py`:
   - Does NOT overwrite `last_scan` when `fetcher()` raises an exception; records `last_error` and `last_attempt` while preserving prior `last_scan` so failed/offline sources remain `due: True`.
   - Cleans poisoned error-only `last_scan` entries in `.agents/plans/frontier-evidence-intake/scan-state.json`.
3. `aq-transcribe`:
   - Avoids redundant back-to-back `yt-dlp` calls by extracting video ID from `--dump-json` output.
   - Strips leading/trailing whitespace in the VTT `awk` deduplicator so whitespace-only lines (`" "`) do not reset `prev` and duplicate rolling cues.
4. `aq-durable-sweeper` & `concepts.yaml`:
   - Classifies `agentic_cicd_gates` with keyword scoring and links to best-practices RAG.
5. In-House Software Factory & GitHub Runner Courtesy (`aq-inhouse-gate`, `check-inhouse-ci-courtesy.sh`, `.github/workflows/*.yml`):
   - Converted 11 heavy GitHub Action workflows to `workflow_dispatch:` to enforce in-house runner courtesy.
   - `aq-inhouse-gate` synthesizes all 7 industry/SOTA OSS verification gates locally (`inner_loop_fast_check`, `blueprint_retry_cap`, `blob_size_policy`, `verifier_isolation`, `optional_truthiness_ast`, `github_runner_courtesy`, `proof_of_verification_coverage`).
   - `tier0.d/check-inhouse-ci-courtesy.sh` runs `aq-inhouse-gate verify --courtesy-only` in <0.5s and passes cleanly.
6. `test-radar-ingest.py`, `test-frontier-scan-due.py`, and `test-frontier-sources.py` pass 100%.

## Rollback
`git revert <commit>` restores the previous script and catalog definitions.

## Security Considerations
- All outbound fetches in `frontier_scan.py` continue to pass through `assert_safe_outbound_url` (SSRF protection) and `robots.txt` validation.
- No hardcoded secrets, tokens, or ports introduced.
