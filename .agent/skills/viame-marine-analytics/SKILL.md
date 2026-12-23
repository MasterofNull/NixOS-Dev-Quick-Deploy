---
name: viame-marine-analytics
description: Run sandboxed VIAME marine animal detection, tracking, stereo size measurement, and population estimation pipelines for restoration studies via aq-viame / aq-workspace viame.
---

# VIAME Marine Animal Analytics Skill

Use this skill whenever analyzing marine animal imagery or video for movement tracking, body-size measurement, species classification, or population estimation using **VIAME** (`https://github.com/viame/VIAME`).

## Preconditions
- Rootless Podman is enabled (`mySystem.aiStack.containerRuntime.enable = true`).
- Check readiness first:
  ```bash
  aq-workspace viame status --json
  ```
- If `image_present` is `false`, pull the official image once (on fast internet / `hptower`):
  ```bash
  aq-workspace viame pull
  ```

## Standard Agent Workflows

1. **Discover available marine pipelines:**
   ```bash
   aq-workspace viame list-pipelines --json
   ```
2. **Detect marine animals in a photo survey directory (read-only input mount, zero network):**
   ```bash
   aq-workspace viame detect --input-dir <survey-photos-dir> --output-dir <results-dir>
   ```
3. **Track individual movement across sequential frames:**
   ```bash
   aq-workspace viame track --input-dir <survey-photos-dir> --output-dir <results-dir>
   ```
4. **Measure animal sizes (stereo/calibrated photogrammetry):**
   ```bash
   aq-workspace viame measure --input-dir <stereo-photos-dir> --output-dir <results-dir>
   ```
5. **Summarize detections/tracks into population & species JSON metrics:**
   ```bash
   aq-workspace viame summarize <results-dir>/detections.csv
   ```

## Security & Data Integrity Rules
- Input photo directories are always mounted `:ro` (read-only) — raw field imagery is never modified. `--output-dir` must be disjoint from `--input-dir` (identical or nested paths are rejected) and `input_list.txt` is written with `O_NOFOLLOW` to prevent symlink traversal.
- Inference containers always run with `--network=none` and `--security-opt=no-new-privileges:true`.
- `summarize` includes 9-column unclassified rows under `unknown` and reports malformed confidence scores with row numbers in `warnings[]`.
- Always store derived CSV/JSON outputs alongside survey metadata (date, GPS/site ID, camera calibration) in the restoration study repo.
