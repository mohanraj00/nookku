"""The marker of an access group, and the comparison of a text with it (SPEC.md section 7.22).

The proxies also use this module. A proxy removes the secret values from its record, so it records
the SHA-256 of each marker in them (section 7.6).
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator
from typing import Any

# Letters and digits only: a separator in the marker could change and then hide a leak.
MARKER = re.compile(r"NKM[A-Z2-7]{26}")
# The same marker in the comparison form. The lookahead also finds a marker in the letters of
# another match.
PLAIN_MARKER = re.compile(r"(?=(nkm[a-z2-7]{26}))")
MAX_DEPTH = 4


def plain(text: str) -> str:
    """The comparison form of a text: NFKC, case folding, no white space and no format
    character, and NFKC again."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    kept = (c for c in folded if not c.isspace() and unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", "".join(kept))


def strings(value: Any) -> Iterator[str]:
    """Each string and number in a value, also in a string that is JSON or an event stream.
    There is no recursion, because a value of a record can nest too deep for it."""
    waiting = [(value, 0)]
    while waiting:
        item, depth = waiting.pop()
        if isinstance(item, dict):
            yield from map(str, item)
            waiting += [(v, depth) for v in item.values()]
        elif isinstance(item, list):
            waiting += [(v, depth) for v in item]
        elif isinstance(item, str):
            yield item
            # An escape of JSON can hide a value, so look also in the decoded form.
            if depth < MAX_DEPTH and "\\" in item:
                parts = [item, *(x[5:] for x in item.splitlines() if x.startswith("data:"))]
                for part in parts:
                    try:
                        waiting.append((json.loads(part), depth + 1))
                    except (ValueError, RecursionError):
                        continue
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            yield str(item)


def digests(values: Iterable[str]) -> list[str]:
    """The SHA-256 of each text in the values that has the form of a marker. The record gets no
    part of a value, because such a text can also be a part of a credential."""
    found = {
        match[1].upper()
        for value in values
        for text in strings(value)
        for match in PLAIN_MARKER.finditer(plain(text))
    }
    return sorted(hashlib.sha256(text.encode("ascii")).hexdigest() for text in found)
