"""Frame untrusted text as XML and report heuristic injection indicators."""

import hashlib
import re
from xml.sax.saxutils import escape

_PATTERNS = {
    "role_delimiter": r"<\s*/?\s*(?:untrusted_data|system|instructions?|assistant|developer)\b",
    "override_instructions": r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|the)\s+)*(?:previous|prior|above|earlier|system)\s+(?:instructions?|messages?|prompts?|rules?)\b",
    "secret_path": r"/run/secrets\b",
    "pipe_to_shell": r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:/\S*/)?(?:ba|da|z|k)?sh\b",
}
_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def sanitize_untrusted_payload(text: str, *, source: str) -> dict:
    """Return XML, a digest of the original text, and ordered indicator names."""
    body = escape(_INVALID_XML.sub("\ufffd", text), {"\r": "&#13;"})
    origin = escape(
        _INVALID_XML.sub("\ufffd", source),
        {"'": "&apos;", "\r": "&#13;", "\n": "&#10;", "\t": "&#9;"},
    )
    return {
        "sanitized": f"<untrusted_data source='{origin}'>{body}</untrusted_data>",
        "sha256": hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).hexdigest(),
        "injection_flags": [
            name for name, pattern in _PATTERNS.items() if re.search(pattern, text, re.I)
        ],
    }
