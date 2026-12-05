"""Photo facts: ask the model, then enforce the rules deterministically.

The model is allowed to be generous; the pipeline is not. Three checks run
outside the model and can only remove or merge facts:

1. a fact whose content words are already in the anchor text is dropped;
2. near-duplicates inside a bucket are merged, not repeated;
3. buckets and confidences are validated against a fixed vocabulary: an
   unknown bucket becomes ``unit``, a confidence is clamped to 0..1.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .models import Listing
from .prompts import PHOTO_FACTS_BATCH, PHOTO_FACTS_SYSTEM
from .vision import ChatResult, Usage

BUCKETS = ("setting", "building", "unit")
BUCKET_TITLES = {
    "setting": "Setting / location",
    "building": "Building",
    "unit": "Unit interior",
}
STOPWORDS = {
    "the", "and", "with", "from", "that", "this", "there", "their", "into",
    "over", "under", "near", "next", "also", "both", "each", "some", "most",
    "very", "much", "more", "than", "then", "when", "where", "which", "while",
    "have", "has", "are", "was", "were", "been", "being", "for", "not", "but",
    "its", "his", "her", "they", "you", "our", "out", "all", "any", "can",
    "one", "two", "three", "visible", "partly", "appears", "seems", "likely",
}
#: Unicode-aware: a Cyrillic or accented word is a word too, so is_covered() does
#: not silently treat non-English facts as empty and drop them all.
_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", str(text).lower())).strip()


def content_words(text: str) -> set[str]:
    return {word for word in _WORD.findall(normalize(text)) if len(word) >= 3 and word not in STOPWORDS}


@dataclass(slots=True)
class Fact:
    bucket: str
    statement: str
    confidence: float = 0.5
    photos: list[int] = field(default_factory=list)
    already_in_text: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "bucket": self.bucket,
            "statement": self.statement,
            "confidence": round(self.confidence, 2),
            "photos": list(self.photos),
            "already_in_text": self.already_in_text,
        }


@dataclass
class EnrichmentResult:
    facts: list[Fact] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    batches: int = 0
    dropped_as_known: int = 0
    merged: int = 0
    photo_count: int = 0
    model: str = ""

    def by_bucket(self, bucket: str) -> list[Fact]:
        return [fact for fact in self.facts if fact.bucket == bucket]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "photo_count": self.photo_count,
            "batches": self.batches,
            "stats": {
                "facts": len(self.facts),
                "dropped_as_known": self.dropped_as_known,
                "merged_duplicates": self.merged,
                "usage": self.usage.to_dict(),
            },
            "facts": [fact.to_dict() for fact in self.facts],
        }

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return target


def is_covered(statement: str, anchor_text: str, anchor_words: set[str] | None = None, threshold: float = 0.7) -> bool:
    """True when the statement adds nothing to the anchor text."""
    normalized_statement = normalize(statement)
    if normalized_statement and normalized_statement in normalize(anchor_text):
        return True
    words = content_words(statement)
    if not words:
        return True
    known = anchor_words if anchor_words is not None else content_words(anchor_text)
    return len(words & known) / len(words) >= threshold


def parse_facts(payload: str) -> list[Fact]:
    data = _extract_json(payload)
    items: Iterable[Any]
    if isinstance(data, dict):
        items = data.get("facts", [])
    elif isinstance(data, list):
        items = data
    else:
        items = []
    facts: list[Fact] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        statement = str(item.get("statement") or item.get("fact") or "").strip()
        if not statement:
            continue
        bucket = str(item.get("bucket", "unit")).strip().lower()
        if bucket not in BUCKETS:
            bucket = "unit"
        try:
            confidence = float(item.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        facts.append(Fact(bucket=bucket, statement=statement, confidence=min(max(confidence, 0.0), 1.0)))
    return facts


def _extract_json(payload: str) -> Any:
    text = payload.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    start, end = text.find("["), text.rfind("]")
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            pass
    return {}


def merge_facts(facts: Sequence[Fact], similarity: float = 0.82) -> tuple[list[Fact], int]:
    merged: list[Fact] = []
    merged_count = 0
    for fact in facts:
        duplicate = None
        for existing in merged:
            if existing.bucket != fact.bucket:
                continue
            if _similar(existing.statement, fact.statement) >= similarity:
                duplicate = existing
                break
        if duplicate is None:
            merged.append(Fact(**fact.to_dict()))
            continue
        merged_count += 1
        if len(fact.statement) > len(duplicate.statement):
            duplicate.statement = fact.statement
        duplicate.confidence = max(duplicate.confidence, fact.confidence)
        duplicate.photos = sorted(set(duplicate.photos) | set(fact.photos))
    order = {bucket: index for index, bucket in enumerate(BUCKETS)}
    merged.sort(key=lambda item: (order.get(item.bucket, 9), -item.confidence))
    return merged, merged_count


def _similar(first: str, second: str) -> float:
    words_a, words_b = content_words(first), content_words(second)
    if words_a and words_b:
        jaccard = len(words_a & words_b) / len(words_a | words_b)
        if jaccard >= 0.75:
            return 1.0
    return SequenceMatcher(None, normalize(first), normalize(second)).ratio()


def enrich(
    client: Any,
    listing: Listing,
    photo_paths: Sequence[str | Path],
    anchor_text: str | None = None,
    batch_size: int = 4,
    max_images: int | None = None,
    system: str = PHOTO_FACTS_SYSTEM,
) -> EnrichmentResult:
    photos = list(photo_paths)
    if max_images is not None:
        photos = photos[:max_images]
    anchor = anchor_text if anchor_text is not None else listing.anchor_text()
    anchor_words = content_words(anchor)

    result = EnrichmentResult(photo_count=len(photos), model=getattr(client, "model", ""))
    collected: list[Fact] = []

    for start in range(0, len(photos), max(1, batch_size)):
        batch = photos[start : start + batch_size]
        indices = list(range(start + 1, start + len(batch) + 1))
        prompt = PHOTO_FACTS_BATCH.format(
            anchor=anchor[:6000] or "(no listing text)",
            photo_range=f"{indices[0]}-{indices[-1]}",
        )
        response: ChatResult = client.describe_images(batch, prompt, system=system)
        result.usage.add(response.usage)
        result.batches += 1
        for fact in parse_facts(response.text):
            collected.append(
                Fact(
                    bucket=fact.bucket,
                    statement=fact.statement,
                    confidence=fact.confidence,
                    photos=list(indices),
                )
            )

    kept: list[Fact] = []
    for fact in collected:
        if is_covered(fact.statement, anchor, anchor_words=anchor_words):
            result.dropped_as_known += 1
            fact.already_in_text = True
            continue
        kept.append(fact)

    result.facts, result.merged = merge_facts(kept)
    return result


def render_markdown(listing: Listing, result: EnrichmentResult) -> str:
    lines = [
        f"# Photo facts: {listing.address.one_line or listing.title}",
        "",
        f"- photos analysed: {result.photo_count}",
        f"- facts kept: {len(result.facts)}",
        f"- dropped as already stated: {result.dropped_as_known}",
        f"- duplicates merged: {result.merged}",
        f"- tokens: {result.usage.total_tokens} (estimated: {result.usage.estimated})",
        "",
    ]
    for bucket in BUCKETS:
        facts = result.by_bucket(bucket)
        if not facts:
            continue
        lines.append(f"## {BUCKET_TITLES[bucket]}")
        lines.append("")
        for fact in facts:
            photos = ", ".join(str(index) for index in fact.photos) or "-"
            lines.append(f"- {fact.statement} _(photos {photos}; confidence {fact.confidence:.2f})_")
        lines.append("")
    if not result.facts:
        lines.append("_No facts were added: either the photos added nothing, or the anchor already states them._")
        lines.append("")
    return "\n".join(lines)
