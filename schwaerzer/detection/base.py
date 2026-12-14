from __future__ import annotations

from dataclasses import dataclass

from ..models import Category


@dataclass
class RawMatch:
    category: Category
    start: int
    end: int
    confidence: float
    rule: str
    source: str = "regex"

    def overlaps(self, other: "RawMatch") -> bool:
        return self.start < other.end and other.start < self.end


def trim_span(text: str, start: int, end: int, chars: str = " \t\r\n,;:.()[]<>\"'") -> tuple[int, int]:
    while start < end and text[start] in chars:
        start += 1
    while end > start and text[end - 1] in chars:
        end -= 1
    return start, end
