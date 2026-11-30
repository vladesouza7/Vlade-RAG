"""Slug of a knowledge base from its name, as the API accepts it."""

from __future__ import annotations

import re
import unicodedata

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_LENGTH = 63


def slugify(name: str) -> str:
    """``"Política de Devolução 2026"`` -> ``"politica-de-devolucao-2026"``.

    Lowercase ASCII letters and digits, one hyphen between words, at most 63 characters.
    Returns ``""`` when the name has no letter or digit.
    """
    ascii_text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:MAX_LENGTH].rstrip("-")
