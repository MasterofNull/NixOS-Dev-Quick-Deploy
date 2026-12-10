"""Load the catalog's controlled origin vocabulary."""

import json
import re
from pathlib import Path

DEFAULT_ORIGINS = Path(__file__).resolve().parents[3] / "config" / "advisory-origins.json"
METADATA_ONLY = frozenset({"epss", "exploit-db"})
REQUIRED = METADATA_ONLY | {
    "github-advisory", "cisa-kev", "nvd", "osv", "nixos-security", "vendor-advisory",
    "internal-issue", "internal-error", "internal-review-finding", "internal-scan",
}


def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_origins(path: Path = DEFAULT_ORIGINS) -> dict[str, bool]:
    """Return source names mapped to their metadata-only flag."""
    raw: object = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    if not isinstance(raw, dict):
        raise ValueError("advisory origins must be a JSON object")
    origins: dict[str, bool] = {}
    for name, metadata_only in raw.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name):
            raise ValueError(f"invalid advisory origin: {name!r}")
        if not isinstance(metadata_only, bool):
            raise ValueError(f"advisory origin {name!r} must specify a boolean metadata-only flag")
        origins[name] = metadata_only
    if missing := REQUIRED - origins.keys():
        raise ValueError(f"missing advisory origins: {', '.join(sorted(missing))}")
    if any(not origins[name] for name in METADATA_ONLY):
        raise ValueError("epss and exploit-db must remain metadata-only")
    return origins
