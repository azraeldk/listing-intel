"""Unit-number parsing: floor, vertical stack, tower and penthouse.

The rule used by the pilot: the last ``stack_digits`` digits are the stack, the
rest is the floor (``1206`` -> floor 12, stack 06). It is deliberately a rule,
not a lookup, and every parsed value keeps ``parsed=False`` when the input does
not fit, so callers can fall back instead of trusting a guess.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

_PENTHOUSE = re.compile(r"^(?:PTH|PH|PT|P)(?=\d)")
_TOWER = re.compile(r"^([A-Z]{1,2})[-–—/ ]?(?=\d)")
_DIGITS = re.compile(r"^(\d{1,6})([A-Z]?)$")
_PREFIX = re.compile(r"^(?:UNIT|APT|APARTMENT|SUITE|STE|NO)[-–—:/ ]*")
_CLEAN = re.compile(r"[\s#]+")


def normalize_unit(unit: str) -> str:
    text = _CLEAN.sub("", str(unit or "").upper())
    return _PREFIX.sub("", text).strip("-–—/ ")


@dataclass(slots=True)
class StackInfo:
    raw: str = ""
    tower: str = ""
    floor: int | None = None
    stack: str = ""
    penthouse: bool = False
    parsed: bool = False

    @property
    def key(self) -> str:
        return f"{self.tower or '?'}-{self.stack or '?'}"

    @property
    def label(self) -> str:
        parts = [self.tower or "?", "+" if self.penthouse else "", self.stack or "?"]
        return "".join(parts)

    def to_dict(self) -> dict[str, object]:
        return {
            "raw": self.raw,
            "tower": self.tower,
            "floor": self.floor,
            "stack": self.stack,
            "penthouse": self.penthouse,
            "parsed": self.parsed,
        }


def parse_unit(unit: str, stack_digits: int = 2) -> StackInfo:
    """Parse ``1206``, ``0612``, ``PH2008``, ``A-1206``, ``1206A``."""
    raw = str(unit or "").strip()
    if not raw:
        return StackInfo(raw="", parsed=False)

    text = normalize_unit(raw)
    tower = ""
    penthouse = False

    match = _PENTHOUSE.match(text)
    if match:
        penthouse = True
        text = text[match.end():]
    else:
        match = _TOWER.match(text)
        if match:
            tower = match.group(1)
            text = text[match.end():]

    text = text.lstrip("-–—/ ")
    match = _DIGITS.match(text)
    if not match:
        # Unparseable but still useful as a grouping key.
        return StackInfo(raw=raw, tower=tower, penthouse=penthouse, stack=text, parsed=False)

    digits, suffix = match.group(1), match.group(2)
    if stack_digits < 1:
        raise ValueError("stack_digits must be >= 1")

    if len(digits) <= stack_digits:
        floor: int | None = None
        stack = digits.zfill(stack_digits) + suffix
    else:
        floor = int(digits[:-stack_digits])
        stack = digits[-stack_digits:] + suffix

    return StackInfo(
        raw=raw,
        tower=tower,
        floor=floor,
        stack=stack,
        penthouse=penthouse,
        parsed=True,
    )


def infer_tower(*labels: str) -> str:
    """Best-effort tower from building/subdivision names."""
    for label in labels:
        if not label:
            continue
        text = str(label).upper()
        for token in ("EAST", "WEST", "NORTH", "SOUTH"):
            if token in text:
                return token.title()
        match = re.search(r"\bTOWER\s*([A-Z0-9]{1,2})\b", text)
        if match:
            return match.group(1)
        match = re.search(r"\b([A-Z])\s*TOWER\b", text)
        if match:
            return match.group(1)
    return ""


@dataclass(slots=True)
class StackGroup:
    tower: str
    stack: str
    penthouse: bool
    living_area_sf: float | None
    unit_ids: list[str]
    floors: list[int]
    photo_count: int

    @property
    def key(self) -> str:
        return f"{self.tower or '?'}-{self.stack}"

    @property
    def variant(self) -> str:
        area = f"{round(self.living_area_sf)}sf" if self.living_area_sf else "?sf"
        return f"{self.key}/{area}"

    def to_dict(self) -> dict[str, object]:
        return {
            "tower": self.tower,
            "stack": self.stack,
            "key": self.key,
            "variant": self.variant,
            "penthouse": self.penthouse,
            "living_area_sf": self.living_area_sf,
            "unit_ids": self.unit_ids,
            "floors": self.floors,
            "photo_count": self.photo_count,
        }


def group_units(
    listings: Sequence[object],
    stack_digits: int = 2,
    area_tolerance: float = 0.05,
) -> list[StackGroup]:
    """Group listings by tower + stack + area variant.

    Stack alone is not enough: the pilot found stack 19 holding both a 1,705 SF
    and a 1,865 SF line, which are different plans.
    """
    buckets: dict[tuple[str, str, bool], list[tuple[float | None, object]]] = {}
    for listing in listings:
        unit = getattr(listing, "unit_number", "") or getattr(listing, "unit", "")
        info = parse_unit(unit, stack_digits=stack_digits)
        tower = info.tower or infer_tower(
            getattr(listing, "building_name", ""),
            getattr(listing, "subdivision", ""),
        )
        key = (tower, info.stack or "?", info.penthouse)
        buckets.setdefault(key, []).append((getattr(listing, "living_area_sqft", None), listing))

    groups: list[StackGroup] = []
    for (tower, stack, penthouse), items in buckets.items():
        for cluster in _cluster_by_area(items, area_tolerance):
            units = [
                getattr(item, "unit_number", "") or getattr(item, "unit", "")
                for _, item in cluster
            ]
            floors = sorted(
                {
                    info.floor
                    for info in (parse_unit(u, stack_digits=stack_digits) for u in units)
                    if info.floor is not None
                }
            )
            area = next((a for a, _ in cluster if a), None)
            photos = sum(len(getattr(item, "photos", []) or []) for _, item in cluster)
            groups.append(
                StackGroup(
                    tower=tower,
                    stack=stack,
                    penthouse=penthouse,
                    living_area_sf=area,
                    unit_ids=units,
                    floors=floors,
                    photo_count=photos,
                )
            )
    groups.sort(key=lambda g: (-len(g.unit_ids), g.key, g.living_area_sf or 0))
    return groups


def _cluster_by_area(items: Sequence[tuple[float | None, object]], tolerance: float) -> list[list[tuple[float | None, object]]]:
    clusters: list[list[tuple[float | None, object]]] = []
    for area, listing in sorted(items, key=lambda pair: (pair[0] is None, pair[0] or 0)):
        placed = False
        if area:
            for cluster in clusters:
                known = [a for a, _ in cluster if a]
                if known and abs(area - sum(known) / len(known)) / (sum(known) / len(known)) <= tolerance:
                    cluster.append((area, listing))
                    placed = True
                    break
        if not placed:
            clusters.append([(area, listing)])
    return clusters
