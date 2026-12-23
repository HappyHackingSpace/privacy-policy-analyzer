"""How long a document takes to read."""

import math
import re

# Average silent reading speed of adults for non-fiction (Brysbaert, 2019).
WORDS_PER_MINUTE = 238
# Written out instead of \s so the extension's port splits words exactly the same way.
SPACE_PATTERN = (
    "[ \t\n\r\f\v\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]+"
)
_SPACE = re.compile(SPACE_PATTERN)


def reading_time(text: str) -> dict[str, int]:
    """Word count and whole minutes to read it (at least 1 for any text)."""
    words = sum(1 for word in _SPACE.split(text or "") if word)
    minutes = max(1, math.floor(words / WORDS_PER_MINUTE + 0.5)) if words else 0
    return {"words": words, "minutes": minutes}
