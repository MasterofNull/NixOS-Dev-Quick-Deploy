---
name: security-scanner
description: Security audit workflow for this repo - secret scanning (rg patterns, gitleaks), SAST (semgrep), dependency audit (pip-audit/npm audit wrapper, closure scan), systemd/AppArmor hardening and OWASP checks, using rg/fd only. Use for the Rule 10 security gate before commit, when reviewing code or service configs, or when validating hardening or a dependency/CVE alert.
---

# Skill: security-scanner

## Description
Provides systematic security review patterns aligned with OWASP Top 10 and NixOS hardening best practices. Focuses on practical, actionable security checks.

## When to Use
- Reviewing code changes for security issues
- Auditing service configurations
- Checking for hardcoded secrets
- Validating systemd hardening
- Pre-deployment security checks

## Security Audit Protocol

### Phase 1: Quick Scan
Fast checks that catch common issues.

```bash
# Hardcoded secrets (tracked-file types only)
rg -n --glob '*.{py,sh,nix}' -e '(password|secret|api_key|token)\s*=\s*["'"'"'][^"'"'"']+'

# Exposed (non-loopback) listeners
ss -tlnp | rg -v '127\.0\.0\.1|\[::1\]'

# Group/world-writable files in the repo
fd -t f -x stat -c '%a %n' {} | rg '^[0-7]*([2367][0-7]|[0-7][2367]) '

# Insecure env vars (names only, never print values)
env | rg -i '^[^=]*(password|secret|token|key)[^=]*=' | rg -v '_FILE=' | cut -d= -f1
```

### Phase 2: OWASP Top 10 Checklist

| Risk | Check | Command/Pattern |
|------|-------|-----------------|
| A01: Broken Access Control | Auth on endpoints | Check middleware, decorators |
| A02: Cryptographic Failures | Secrets management | Env vars, not hardcoded |
| A03: Injection | Input validation | Parameterized queries |
| A05: Security Misconfiguration | Default configs | Service hardening |
| A06: Vulnerable Components | Dependencies | `npm audit`, `pip-audit` |
| A09: Security Logging | Audit trails | No secrets in logs |

### Phase 3: Service Hardening Check

```bash
# Check systemd hardening
systemctl show <service>.service --property=PrivateTmp,NoNewPrivileges,ProtectSystem,ProtectHome

# Check AppArmor status
aa-status | rg <service>

# Check capabilities
getcap "$(command -v <binary>)"
```

### Phase 4: NixOS-Specific Checks

```bash
# Hardcoded ports in Nix (ports belong in nix/modules/core/options.nix)
rg -n 'port = [0-9]+;' nix/

# Secrets handling
rg -n 'sops|agenix|/run/secrets' nix/

# Plain-text secrets in repo Nix files (not /etc/nixos: this repo is the SSOT)
rg -l -i 'password|secret' --glob '*.nix' nix/ flake.nix
```

## Quick Commands

### Secret Scanning
```bash
# Working tree and history with gitleaks (config: .gitleaks.toml allowlist is picked up automatically)
gitleaks dir . --no-banner --redact
gitleaks git . --no-banner --redact          # full history
gitleaks git . --no-banner --redact --staged # staged changes (pre-commit)

# File content scan — canonical secret guards (the old standalone hygiene script
# was retired; these are the current SSOT paths):
#   - pre-commit/pre-push hooks enforce the secret-pattern SSOT on staged/pushed diffs
#   - check-sops-sync.sh verifies every secrets.nix key exists in the encrypted SOPS file
scripts/governance/tier0.d/check-sops-sync.sh --pre-commit
# Ad-hoc scan using the same high-signal patterns as the pre-commit secret guard:
rg -nI -e 'AKIA[0-9A-Z]{16}' -e 'ghp_[A-Za-z0-9]{36}' -e 'github_pat_[A-Za-z0-9_]{20,}' \
       -e 'sk-[A-Za-z0-9]{20,}' -e 'xox[baprs]-[A-Za-z0-9-]{10,}' \
       -e '-----BEGIN (RSA|EC|OPENSSH|DSA|PGP) PRIVATE KEY-----' . 2>/dev/null \
  || echo "no high-signal secrets found"
```

### SAST (semgrep)
```bash
semgrep --metrics=off --config p/python <path>     # verified working on this host (semgrep 1.161.0)
semgrep --metrics=off --config auto <path>         # auto needs network for the rule registry
```
Always pass `--metrics=off`. The semgrep MCP server (`semgrep_scan`) is the same engine.

### Dependency and secret audit (formerly the security-audit skill)
```bash
scripts/security/security-audit.sh [--repo-root PATH] [--output-dir PATH]
```
- Wrapper that runs `pip-audit` on ai-stack `requirements.txt` files and `npm audit` on `package.json` roots; exits 1 on blocking findings (under `CI=true`, zero pip coverage or an npm audit error is also blocking).
- Report: `${AI_SECURITY_AUDIT_DIR:-~/.local/share/nixos-ai-stack/security}/audit-YYYY-MM-DD.json` and `latest-security-audit.json`.
- `pip-audit` and `vulnix` are not on PATH: run them live via `aq-tool pip-audit` / `aq-tool vulnix`; `npm` is installed. A missing scanner is a coverage gap, not a pass.
- Nix closure (CVE scan of the system closure): `scripts/security/aq-closure-scan --json` (SBOM -> grype); `osv-scanner` and `trivy` are installed for ad-hoc scans.
- Rules: prioritise High/Critical CVEs and AppArmor policy violations (see the apparmor-rules skill); suggest only actionable fixes, never just a list of findings; secrets findings are checked against the `.gitleaks.toml` allowlist.
- Dependency changes follow CLAUDE.md Dependency Hygiene: act only on a failing security gate, scoped to the implicated package; read release notes on every version change.

### Network Security
```bash
# Open ports
ss -tlnp

# Firewall rules: owner act (sudo). Give the owner: sudo iptables -L -n   (or scripts/security/firewall-audit.sh)

# TLS: only for services that actually terminate TLS; loopback stack services are plain HTTP
curl -vI https://<tls-host>:<port> 2>&1 | rg "SSL|TLS|certificate"
```

### Auth & Access
```bash
# Check API auth configuration
rg -n --glob '*.py' 'X-API-Key|Authorization|Bearer'

# Check secret file ownership/modes (names and modes only)
als /run/secrets/

# Sudo configuration is an owner act: ask the owner to run `sudo -l` and paste the result
```

## Security Hardening Checklist

### Service Configuration
- [ ] PrivateTmp=true
- [ ] NoNewPrivileges=true
- [ ] ProtectSystem=strict
- [ ] ProtectHome=true
- [ ] DynamicUser=true (where applicable)
- [ ] CapabilityBoundingSet= (restricted)
- [ ] SystemCallFilter=@system-service

### Secrets Management
- [ ] All secrets in /run/secrets or env vars
- [ ] No hardcoded credentials in code
- [ ] Secrets files have 0600 permissions
- [ ] API keys loaded from _FILE paths

### Network Security
- [ ] Services bind to 127.0.0.1 unless needed
- [ ] HTTPS/TLS for external endpoints
- [ ] Rate limiting configured
- [ ] CORS properly restricted

### Input Validation
- [ ] All user input sanitized
- [ ] Parameterized database queries
- [ ] Path traversal prevention
- [ ] Command injection prevention

## AI Stack Security Commands

```bash
# Run auth hardening checks
scripts/testing/check-api-auth-hardening.sh

# Check MCP security
scripts/testing/check-mcp-health.sh --optional

# Run focused parity (includes security)
scripts/testing/smoke-focused-parity.sh
```

## Token Efficiency Rules
1. Run quick scan first - catches 80% of issues.
2. Use automated scanners before manual review.
3. Focus on externally-exposed surfaces first.
4. Check secrets before code logic.
5. Document all findings with severity and fix.
