"""Plain text search: a substring, case-insensitive. No whole word, no case option, no regular expressions."""
from __future__ import annotations


def _fold(text: str) -> str:
    """Lower case, one character for one, so offsets into the folded text are offsets into the original."""
    return "".join(low if len(low := c.lower()) == 1 else c for c in text)


def find_all(text: str, needle: str) -> list[tuple[int, int]]:
    """(start, end) offsets of every match, left to right, not overlapping; none for an empty needle."""
    if not needle:
        return []
    haystack, folded = _fold(text), _fold(needle)
    matches, start = [], haystack.find(folded)
    while start != -1:
        matches.append((start, start + len(folded)))
        start = haystack.find(folded, start + len(folded))
    return matches


def contains(text: str, needle: str) -> bool:
    return bool(find_all(text, needle))


def nearest(matches: list[tuple[int, int]], offset: int, forward: bool = True) -> int | None:
    """The index of the first match starting at or after `offset` (forward) or the last one ending at or before it
    (backward), wrapping around; None without matches."""
    if not matches:
        return None
    if forward:
        return next((i for i, (start, _) in enumerate(matches) if start >= offset), 0)
    return next((i for i in range(len(matches) - 1, -1, -1) if matches[i][1] <= offset), len(matches) - 1)
