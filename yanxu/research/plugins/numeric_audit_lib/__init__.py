"""numeric_audit_lib — deterministic statistical self-consistency auditing.

Version 1.0.0 · pure Python · no LLM / network dependency.

Public API
----------
- :func:`audit_document` — five deterministic checks + neutral-wording gate
- :func:`enforce_neutrality` — one-vote-veto neutral wording gate
- :func:`scan_forbidden` — scan text for subjective / accusatory terms

CLI
---
``python -m numeric_audit_lib --input chunks.json --out audit.json``
"""

from .audit import RULE_ORDER, VERSION, audit_document
from .neutrality import (
    FORBIDDEN_TERMS,
    NEUTRAL_REPLACEMENTS,
    enforce_neutrality,
    scan_forbidden,
)

__version__ = VERSION
__all__ = [
    "audit_document",
    "enforce_neutrality",
    "scan_forbidden",
    "FORBIDDEN_TERMS",
    "NEUTRAL_REPLACEMENTS",
    "RULE_ORDER",
    "__version__",
]
