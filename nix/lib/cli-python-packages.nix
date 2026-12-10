# Single source of truth for the CLI python package set. Consumed by BOTH the
# system cliPython (nix/modules/core/base.nix) and the home-manager python
# (nix/home/base.nix, which appends heavy ML/dev extras). The home python is the
# one first on PATH as `python3`, so any dep listed in only one env goes missing
# at runtime (e.g. `No module named 'fido2'`). Add shared deps HERE only.
ps: with ps; [
  httpx
  psycopg # aq-triage advisory catalog
  # pyyaml: governance gates (check-doc-frontmatter, env-contract) and several
  # aq-* CLIs parse YAML; without it they degrade to yaml-free/skip fallbacks.
  pyyaml
  redis
  # Governance/QA gate + Foundation-C crypto dep set. Without these, tier0
  # --pre-commit FAILs and BLOCKS all commits (recurring "missing dep across
  # rebuilds" churn — see issues-backlog tier0-gates-blocked-missing-pydantic):
  #   pydantic     — canon-compiler + evidence-collector gates
  #   jsonschema   — 28 governance/QA validators (canon, evidence, phase0 L1A/L2A, ledger, projections)
  #   pytest       — pytest-driven phase0 checks (round-decision authz, scheduler/backpressure suites)
  #   cryptography — Ed25519 sign/verify in the crypto CLIs (aq-epoch-bump, aq-provision-signer-key) + lease/epoch libs
  pydantic
  jsonschema
  pytest
  ps."pytest-asyncio"
  cryptography
  # Service modules the phase0 QA suite imports to test flag-off/wiring behavior
  # (switchboard, dashboard api, aq-tui-dashboard, local-inference contracts)
  # pull these; without them phase0 checks 0.10.29/30/37-39/42/44 error on import:
  #   fastapi + uvicorn — switchboard + command-center dashboard api
  #   aiohttp           — local-inference contract clients
  #   rich              — aq-tui-dashboard (agent-ops projection test)
  fastapi
  uvicorn
  aiohttp
  rich
  # ACP-P1 WebAuthn signing service: server-side FIDO2/WebAuthn assertion
  # verification + the software-authenticator test suite run under system
  # python. Without it the ACP-P1 build + test-approval-signer.py fail on
  # `import fido2` (nixpkgs has the derivation but it wasn't realized/linked).
  fido2
  # dashboard compatibility-route + visibility-card governance checks import
  # psutil (via the dashboard backend); without it the focused-ci
  # dashboard-compat check FAILs whenever a dashboard file is staged.
  psutil
  # pyflakes — the local-agent post-edit verify/coach gate (AQ_EDIT_VERIFY,
  # agent_executor._lint_check_edited_file) uses it for precise undefined-name
  # detection so a would-crash edit (e.g. `re.match` without `import re`) is caught
  # and coached. Without it the Python path degrades to compile-only (syntax) and
  # misses undefined names. Added 2026-08-26 (motivated by the re-without-import
  # edit the coach let through). Requires a rebuild to take effect.
  pyflakes
]
