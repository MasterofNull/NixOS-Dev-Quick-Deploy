# Dependabot Release-Notes & Compatibility Audit (2026-12-01)

**Audited by:** `Simurg@gemini/antigravity#8def0e59`
**Scope:** All 15 open Dependabot PRs (`#905–#919`), cross-checked against upstream release notes embedded in each PR, live NixOS `nixpkgs` Python package versions (`Python 3.13.18`), and GitHub workflow usage.
**Policy:** Canonical **Dependency Hygiene** rule (`AGENTS.md`) — read upstream release notes for the full range, adapt configs/workflows in the same PR, validate against live config, and avoid blind churn when `requirements.txt` floors exceed pinned `nixpkgs` versions.

## Key Finding: `requirements.txt` Floor vs. Live NixOS `nixpkgs` Drift

Live system Python (`3.13.18`) versions provided by our pinned `nixpkgs` flake:
- `python-dotenv`: `1.2.2`
- `pydantic`: `2.12.5`
- `pydantic-settings`: `2.12.0`
- `opentelemetry-instrumentation-fastapi`: `0.55b0`
- `sentence-transformers`: `5.4.1`

Every Python `requirements.txt` Dependabot PR below raises `>=` floors **above** what our pinned NixOS `nixpkgs` currently ships. Merging those without either (a) bumping `flake.lock` first (with full release-note review) or (b) verifying that no NixOS/pip consistency check enforces `requirements.txt` against `nixpkgs` risks version-floor drift. Meanwhile, **`#915` (`actions/setup-node` v7)** has a confirmed breaking `NODE_AUTH_TOKEN` behavior change touching `.github/workflows/harness-sdk-release.yml:146`.

---

## Per-PR Triage Matrix

| PR | Package / Action | Range | File(s) | Upstream Release-Note Highlights | Verdict |
|---|---|---|---|---|---|
| `#912` | `github/codeql-action/upload-sarif` | `4.39.3 → 4.39.5` | `.github/workflows/gitleaks.yml`, `security.yml` | Patch bugfix for diff-informed alert filtering on paths with spaces/special chars; no workflow API break. | **SAFE — READY FOR GEMINI REVIEW** (only `review-disposition` failing) |
| `#916` | `softprops/action-gh-release` | `v1 → v3` | `.github/workflows/test.yml:994` | Major runtime move Node 20 → Node 24 (`ubuntu-latest` supports Node 24). Verify v1→v3 inputs (`files`, `tag_name`, `generate_release_notes`) before merge. | **ADAPT/VERIFY INPUTS** before merge |
| `#915` | `actions/setup-node` | `6.5.0 → 7.1.0` | `.github/workflows/harness-sdk-release.yml:45,133` | **BREAKING:** V7 ESM migration + `NODE_AUTH_TOKEN` behavior change. Line 146 explicitly sets `NODE_AUTH_TOKEN: ${{ env.NPM_TOKEN }}`. | **HOLD — REQUIRES WORKFLOW ADAPTATION** |
| `#906` | `pydantic-settings` | `>=2.7.0 → >=2.16.3` | `dashboard/backend/requirements.txt` | **SECURITY FIX** in default secrets source (nested secrets + symlink loop in `secrets_dir`). Live nixpkgs has `2.12.0`. | **PRIORITY SECURITY** — verify whether `dashboard/backend` uses `secrets_dir` and coordinate with next `flake.lock` bump |
| `#918` | `llama-index-core` | `<0.15,>=0.14.8 → >=0.14.26,<0.15` | `ai-stack/mcp-servers/aidb/requirements.txt` | **BREAKING:** Raises `requires-python` for security fixes across integrations (we run Python `3.13.18`, compatible). CI failing `Flake Validation` + `Manifest test groups` (OOM + `test-aq-land.py` timeout). | **DEFER UNTIL WAVE A CI FIXES LAND**, then verify `aidb` tests |
| `#914` | `sentence-transformers` | `>=3.3.1 → >=6.3.0` | `ai-stack/mcp-servers/nixos-docs/requirements.txt` | **3-MAJOR JUMP (`3 → 6`)**; live nixpkgs ships `5.4.1`. | **HOLD / DO NOT MERGE BLINDLY** — exceeds nixpkgs `5.4.1`; audit v5→v6 breaking changes first |
| `#907` | `aiofiles` | `>=24.1.0 → >=25.1.0` | `dashboard/backend/requirements.txt` | Major bump: drops Python 3.8, removes `types.coroutine` (makes `AiofilesContextManager` an awaitable). Compatible with Python 3.13; verify async usage in `dashboard/backend`. | **VERIFY AFTER WAVE A** |
| `#909` | `sqlalchemy` | `>=2.0.0 → >=2.1.9` | `ai-stack/mcp-servers/hybrid-coordinator/requirements.txt` | Minor bump `2.0 → 2.1`; CI failing `test-aq-land.py` timeout. | **DEFER UNTIL WAVE A**, then verify `hybrid-coordinator` |
| `#910` | `opentelemetry-exporter-otlp` | `>=1.34.0 → >=1.45.2` | `ai-stack/mcp-servers/nixos-docs/requirements.txt` | 11-minor jump; must stay version-aligned with `opentelemetry-instrumentation-fastapi` (`#917`) and nixpkgs (`0.55b0`). | **HOLD — ALIGN WITH NIXPKGS & `#917`** |
| `#917` | `opentelemetry-instrumentation-fastapi` | `>=0.55b0 → >=0.66b2` | `ai-stack/mcp-servers/nixos-docs/requirements.txt` | Live nixpkgs ships `0.55b0`; bumping floor to `0.66b2` breaks alignment with nixpkgs. | **HOLD — ALIGN WITH NIXPKGS & `#910`** |
| `#911` | `pydantic` | `>=2.0.0 → >=2.14.4` | `ai-stack/mcp-servers/hybrid-coordinator/requirements.txt` | Minor bump (`@deprecated` JSON Schema fix); live nixpkgs ships `2.12.5`. | **HOLD — EXCEEDS NIXPKGS `2.12.5`** |
| `#913` | `pydantic` | `>=2.12.5 → >=2.14.4` | `ai-stack/mcp-servers/aidb/requirements.txt` | Same as `#911`; live nixpkgs ships `2.12.5`. | **HOLD — EXCEEDS NIXPKGS `2.12.5`** |
| `#905` | `python-dotenv` | `>=1.0.0 → >=1.2.4` | `dashboard/backend/requirements.txt` | Drops Python 3.9, adds 3.14 support; live nixpkgs ships `1.2.2`. | **HOLD — EXCEEDS NIXPKGS `1.2.2`** |
| `#908` | `python-dotenv` | `>=1.0.0 → >=1.2.4` | `ai-stack/mcp-servers/hybrid-coordinator/requirements.txt` | Same as `#905`; live nixpkgs ships `1.2.2`. | **HOLD — EXCEEDS NIXPKGS `1.2.2`** |
| `#919` | `python-dotenv` | `>=1.2.2 → >=1.2.4` | `ai-stack/mcp-servers/aidb/requirements.txt` | Same as `#905`; live nixpkgs ships `1.2.2`. | **HOLD — EXCEEDS NIXPKGS `1.2.2`** |

## Recommended Action Order
1. **Now (Zero risk):** `#912` (`codeql-action/upload-sarif` `4.39.3 → 4.39.5`) can be reviewed and landed via `aq-land --author-lane dependabot --lanes gemini`.
2. **After Wave A (`#920` + `fix/test-aq-land-timeout`) lands:** Inspect `#916` (`action-gh-release` v3) and adapt `#915` (`setup-node` v7 `NODE_AUTH_TOKEN`).
3. **Coordinated with next `flake.lock` refresh:** Land `#906` (`pydantic-settings` security fix) and align Python `requirements.txt` floors (`#905`, `#907–#911`, `#913–#914`, `#917–#919`) with the actual `nixpkgs` Python versions rather than letting `requirements.txt` drift ahead of NixOS.
