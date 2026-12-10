# Group D evaluation: general-purpose and sample skills (2026-12-09)

Scope: 13 skills under .agent/skills (symlinked as ~/.claude/skills). Scratch dir: /home/hyperd/.claude/jobs/acc9fd22/tmp/eval-D/. No repo edits.

## Built-in copy discovery
The anthropic-skills:* built-ins (pdf, pptx, xlsx, docx, mcp-builder, theme-factory, web-artifacts-builder) have NO on-disk copy that I could find (searched ~/.claude/plugins, ~/.local/share, / to depth 9). Those pairs are compared by description only. Two on-disk upstream copies exist in the official marketplace:
- skill-creator: ~/.claude/plugins/marketplaces/claude-plugins-official/plugins/skill-creator/skills/skill-creator
- frontend-design: .../plugins/frontend-design/skills/frontend-design
Note: ~/.claude/skills -> repo .agent/skills, so these local skills load as user skills in addition to the built-ins with identical names (routing ambiguity risk for pdf, pptx, xlsx, skill-creator, theme-factory, web-artifacts-builder; mcp-builder not in group).

Ambient dependency gaps (python3 -I): MISSING pypdf, pdfplumber, reportlab, openpyxl, python-pptx, lxml, imageio, markitdown, fitz; binaries MISSING libreoffice/soffice, pdftoppm, qpdf, pandoc, tesseract, imagemagick. OK: PIL, pandas, numpy, defusedxml, yaml, node/npm. Per project rule these are reachable live via `aq-tool <pkg>`; the skills do not mention that.

## Summary table
| Skill | Scripts present | Ran | Overlap | Verdict |
|---|---|---|---|---|
| brand-guidelines | none (text) | n/a, validator OK | none | KEEP (Anthropic brand; project-agnostic) |
| canvas-design | fonts only | n/a | none | KEEP |
| internal-comms | 4 example md | n/a | none | KEEP |
| slack-gif-creator | core/, 13 templates | easing import OK; gif_builder fails (imageio missing) | none | KEEP (deps via aq-tool) |
| template-skill | none | validator passes | skill-creator init_skill generates a better template | MERGE into skill-creator (see below) |
| theme-factory | 10 themes + pdf | files present, refs resolve | anthropic-skills:theme-factory | KEEP (no built-in disk copy to prove parity) |
| pdf | 8 scripts | all py_compile OK; run blocked (no pypdf) | anthropic-skills:pdf | KEEP |
| pptx | scripts/, ooxml/ | validate.py blocked (lxml missing; first-run import error) | anthropic-skills:pptx | KEEP |
| xlsx | recalc.py | blocked: openpyxl + soffice missing | anthropic-skills:xlsx | KEEP |
| skill-creator | init/package/quick_validate | init + validate ran OK | official plugin copy newer | FIX/MERGE (see below) |
| web-artifacts-builder | 2 sh, tar.gz | bash -n OK on both; tarball lists; node v24 | anthropic-skills:web-artifacts-builder | KEEP |
| frontend-design | none | validator OK | official plugin copy newer, different content | FIX (replace body) |
| impeccable | none (HTTP/AIDB driven) | validator FAILS | slash command .claude/commands/impeccable.md | FIX (frontmatter) |

## Per-skill evidence
- skill-creator: `init_skill.py tmp-skill --path $T` generated a skeleton; `quick_validate.py` then reported "Description must be a string, got list" because the generated description is `[TODO: ...]` (YAML parses as a list). That is expected placeholder behaviour but means the validator cannot pass a fresh scaffold. Local is a 373-line older copy; official is 485 lines and adds agents/, assets/, eval-viewer/, references/schemas.md, scripts aggregate_benchmark, generate_report, improve_description, run_eval, run_loop, utils; its quick_validate also accepts a `compatibility` key. Local has init_skill.py, references/output-patterns.md and workflows.md which the official copy lacks. Neither contains project-specific content. Official is more complete and newer; local uniquely carries init_skill.py + two reference docs.
- template-skill: 234 bytes, name/description placeholder ("Replace with description of the skill and when Claude should use it."), body "Insert instructions below", plus boilerplate Maintenance block. The description is loaded into every session's skill listing and could trigger spuriously. It is a template, not a skill. It validates structurally, so nothing breaks, but it is noise. Also duplicated in ai-stack/agents/skills/template-skill and referenced in config/capability-index.json and config/capability-triage.json, so any move needs those references updated.
- frontend-design: local = old Anthropic v1 text with an added "Maintenance / Version 1.0.0" project boilerplate and extra "Description / When to Use / Usage" sections. Official plugin copy is a different, newer revision (design-plan-then-critique process, anti-template tells, writing guidance). Diff is a near-total rewrite; no project content in either beyond boilerplate. Local validates.
- impeccable: 4.7 KB, ported from pbakaus/impeccable (Apache 2.0), driven by HTTP at :8003 (/tools/auto-select, /query project=impeccable-design, /skills/impeccable/content) plus `npx impeccable detect`. Validator FAILS: "Unexpected key(s) in SKILL.md frontmatter: source_url, tags, version" (allowed: name, description, license, allowed-tools, metadata). This is project-specific and not duplicated by any built-in. Hard-codes http://127.0.0.1:8003 (violates "never hardcode ports" constraint; should read env/SSOT).
- impeccable vs frontend-design vs command: frontend-design is pure aesthetic guidance with no tooling. impeccable is a command catalog (audit, critique, polish, craft, shape, animate, colorize, typeset, bolder, quieter, distill, overdrive) backed by AIDB. .claude/commands/impeccable.md (3.3 KB) is the same catalog as a slash command with a prerequisites flow (read PRODUCT.md/DESIGN.md, query AIDB, confirm brief) and aq-hints tool sequence. impeccable skill and command overlap heavily; the skill is auto-triggered, the command is explicit. Complementary with frontend-design, not duplicate.
- pdf: all 8 scripts compile; `import pypdf` fails (needs aq-tool). SKILL.md uses forms.md/reference.md which exist.
- pptx: html2pptx.js, inventory/rearrange/replace/thumbnail.py and ooxml/{pack,unpack,validate}.py plus schemas exist; ooxml.md present. validate.py errored on import of `validation` package (lxml missing). SKILL.md says "use find . -name unpack.py", which conflicts with the shell policy hook (minor).
- xlsx: recalc.py needs openpyxl and LibreOffice (soffice); neither on PATH. Cannot recalc here.
- slack-gif-creator: requirements.txt (pillow, imageio, imageio-ffmpeg, numpy) -- imageio absent, so gif_builder import fails; easing import works.
- web-artifacts-builder: both shell scripts parse; tarball valid; needs node (present).
- theme-factory: 10 theme files, showcase pdf referenced and present.
- brand-guidelines, canvas-design, internal-comms: text/fonts/examples only; internal-comms has 4 example files referenced by SKILL.md; no project content. All validate.

## Proposals
1. skill-creator: MERGE upstream. Replace local SKILL.md/scripts with the official plugin copy; carry over init_skill.py and references/output-patterns.md + workflows.md (check that official SKILL.md does not already cover them). Alternative minimal FIX: allow `compatibility` in quick_validate ALLOWED_PROPERTIES. Duplicate-name risk with anthropic-skills:skill-creator remains; consider keeping only one.
2. template-skill: move out of the loadable set into skill-creator, e.g. skill-creator/assets/template-skill/SKILL.md (init_skill.py already templates from code, so it could simply be archived once parity is confirmed). Update config/capability-index.json, capability-triage.json and ai-stack/agents/skills/template-skill. This is a re-home, not a removal.
3. impeccable FIX (exact patch): in frontmatter remove `tags:`, `version:` and `source_url:` lines and add
   `metadata:\n  version: "3.0.6"\n  source_url: https://github.com/pbakaus/impeccable\n  tags: [design, ui, ux, frontend, css]`
   (validator allows `metadata`; confirm metadata values must be strings if the validator is tightened). Replace the hard-coded `127.0.0.1:8003` with `${COORDINATOR_URL}`-style env per SSOT.
4. frontend-design FIX: replace body with the official plugin copy (newer), keep a one-line pointer to impeccable for audit/critique. Drop the "Maintenance" boilerplate. Since it is also installed via the official plugin, avoid double-loading.
5. Duplicate-name routing (pdf, pptx, xlsx, theme-factory, web-artifacts-builder, skill-creator): built-in copies not on disk, so parity unproven; do not archive. If the built-in is preferred, rename local ones (e.g. local-pdf) or add a one-line "project copy" note, rather than removing.
6. Cross-cutting FIX: document in each office skill (pdf, pptx, xlsx, slack-gif-creator) that missing python/binary deps are provided via `aq-tool <pkg>` (pypdf, openpyxl, python-pptx, lxml, imageio, libreoffice, poppler) or a nix devshell; consider a single "office-tools" domain-shell instead of per-skill instructions.
7. Dedupe repo copies: pdf/pptx/xlsx/template-skill also exist under ai-stack/agents/skills; keep one SSOT and sync.
