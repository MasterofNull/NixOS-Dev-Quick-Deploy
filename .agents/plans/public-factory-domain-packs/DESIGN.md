# Design: Public & Community Factory Domain Packs

- **PRD**: `.agent/PROJECT-PUBLIC-FACTORY-DOMAIN-PACKS-PRD.md`
- **Tracker**: `.agents/plans/public-factory-domain-packs/tracker.json`
- **Core Prerequisite**: `.agents/plans/sota-20-layer-factory/DESIGN.md` (`S0–S5b`)
- **Status**: ACTIVE (DP1 Portable Core Kit contract & manifest active; DP2–DP7 queued behind prerequisites)

## 1. Architecture: Core Engine + Composable Open Factory Spec Packs

```mermaid
flowchart TD
    Core["AQ-OS / Portable Factory Core (factory.yaml + contract-validator + pi.dev + Restate/Hatchet)"]
    Core --> DP1["DP1: Portable Core Kit (macOS/Linux/NixOS)"]
    Core --> DP2["DP2: Exploit-Closure & Upstream Reciprocity"]
    Core --> DP3["DP3: Kernel & OS Hardening (nixosTest/KASAN/deploy-rs)"]
    Core --> DP4["DP4: Zero-Stale Language & Dep Upgrades"]
    Core --> DP5["DP5: Secure Web/API/Network Infra (Gatus/Vector/OPA/ARTEX)"]
    Core --> DP6["DP6: Games as Security (Red-vs-Blue Arenas & Netcode Fuzzing)"]
    DP2 --> DP7["DP7: Shared Open Defensive Commons (Semgrep/OPA/Benchmarks)"]
    DP6 --> DP7
    DP7 -.->|nvfetcher / aq-update auto-immunization| Core
```

## 2. Parity-First Shim & Upstream Retirement Contract
Every pack that wraps an upstream OSS tool (`warpdotdev/open-factory-spec`, `pi.dev`, `BaaRai/ARTEX`, `OPA`, `Gatus`, `Vector`, `schemathesis`, `nvfetcher`) MUST:
1. Ship a parity test suite proving no regression vs. AQ-OS baseline.
2. Isolate AQ-OS-specific gaps into a thin extension/overlay registered in `.agent/WORKAROUND-REGISTER.md`.
3. Attach an owner-reviewed upstream PR/issue link as the shim's retirement trigger.
4. Archive the shim once upstream releases the capability in a verified pin.
