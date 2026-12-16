import re

MOVE = {"doc_type", "id", "status", "tags", "title", "triggers"}
NAMES = (
    "aq-workflow", "finding-freshness", "minimal-code",
    "provider-request-error-recovery", "self-improvement", "strict-json-output-contract",
)
for name in NAMES:
    path = ".agent/skills/" + name + "/SKILL.md"
    text = open(path).read()
    match = re.match(r"^---\n(.*?)\n---(\n|$)", text, re.S)
    keep, moved = [], []
    for line in match.group(1).split("\n"):
        key = line.split(":", 1)[0] if re.match(r"^[A-Za-z_][\w-]*:", line) else None
        (moved if key in MOVE else keep).append("  " + line if key in MOVE else line)
    assert moved, name
    tail = []
    while keep and keep[-1] == "":
        tail.append(keep.pop())
    frontmatter = "\n".join(keep + ["metadata:"] + moved + tail)
    open(path, "w").write("---\n" + frontmatter + "\n---" + match.group(2) + text[match.end():])
