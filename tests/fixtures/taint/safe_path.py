from pathlib import Path
import sys

base = Path("documents").resolve()
candidate = (base / sys.argv[1]).resolve()
if candidate.is_relative_to(base):
    candidate.read_text()
