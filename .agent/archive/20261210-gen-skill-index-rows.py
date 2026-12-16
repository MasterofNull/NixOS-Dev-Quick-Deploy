"""Add SKILL_INDEX.md rows for skill dirs missing from the index and drop rows whose dir is gone.

Rows are generated from each skill SKILL.md frontmatter (description; metadata tags when present).
"""
import os
import re

import yaml

INDEX = ".agent/SKILL_INDEX.md"
SKILLS = ".agent/skills"
SECTION = "## Additional Skills (generated from .agent/skills/*/SKILL.md)"

text = open(INDEX).read()
dirs = sorted(d for d in os.listdir(SKILLS) if os.path.isfile(f"{SKILLS}/{d}/SKILL.md"))
indexed = set(re.findall(r"^\| `([a-z0-9_-]+)` \|", text, re.M))

# Drop rows whose skill directory no longer exists.
kept = []
for line in text.split("\n"):
    m = re.match(r"^\| `([a-z0-9_-]+)` \|", line)
    if m and m.group(1) not in dirs:
        continue
    kept.append(line)
text = "\n".join(kept)


def cell(value: str, limit: int) -> str:
    value = " ".join(str(value).split()).replace("|", "/")
    return value if len(value) <= limit else value[: limit - 3].rstrip() + "..."


rows = []
for name in dirs:
    if name in indexed:
        continue
    raw = open(f"{SKILLS}/{name}/SKILL.md").read()
    match = re.match(r"^---\n(.*?)\n---", raw, re.S)
    front = yaml.safe_load(match.group(1)) if match else {}
    meta = front.get("metadata") if isinstance(front.get("metadata"), dict) else {}
    tags = meta.get("tags") or name.replace("-", ", ")
    if isinstance(tags, list):
        tags = ", ".join(str(t) for t in tags)
    rows.append(f"| `{name}` | {cell(tags, 80)} | {cell(front.get('description', ''), 220)} |")

if rows and SECTION not in text:
    block = SECTION + "\n\n| Skill | Tags (excerpt) | When to Use |\n|-------|----------------|-------------|\n" + "\n".join(rows) + "\n\n"
    marker = "## Skill Loading Protocol"
    assert marker in text
    text = text.replace(marker, block + marker, 1)

open(INDEX, "w").write(text)
print("added", len(rows), "rows")
