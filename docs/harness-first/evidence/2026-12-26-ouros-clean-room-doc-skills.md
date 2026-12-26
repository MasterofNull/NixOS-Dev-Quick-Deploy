# Ouros Clean-Room Document & Brand Skills · 2026-12-26

Replaced the 3 proprietary Anthropic-licensed skills (`pdf`, `pptx`, `xlsx`) and Anthropic's corporate `brand-guidelines` across both `.agent/skills/` and `ai-stack/agents/skills/` with 100% original Ouros-authored NixOS-native skills under `AGPL-3.0-or-later` (`MasterofNull`). Legacy third-party files were archived to `.agent/archive/20261226-anthropic-doc-skills/`.

## Validation Evidence

Pre-archival scan (`$ python3 scripts/testing/test-clean-room-doc-skills.py`, exit 1) failed closed on the 6 proprietary `LICENSE.txt` files (and against `origin/main` also fails on the 8 pre-replacement `SKILL.md` headers):
```text
$ python3 scripts/testing/test-clean-room-doc-skills.py
.agent/skills/pdf/LICENSE.txt: prohibited notice
.agent/skills/pptx/LICENSE.txt: prohibited notice
.agent/skills/xlsx/LICENSE.txt: prohibited notice
ai-stack/agents/skills/pdf/LICENSE.txt: prohibited notice
ai-stack/agents/skills/pptx/LICENSE.txt: prohibited notice
ai-stack/agents/skills/xlsx/LICENSE.txt: prohibited notice
```

Post-archival validation passed:
```text
$ python3 scripts/testing/test-clean-room-doc-skills.py
All eight document skills passed.
$ ruff check scripts/testing/test-clean-room-doc-skills.py
All checks passed!
```
