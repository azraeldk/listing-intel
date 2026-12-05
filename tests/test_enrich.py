from __future__ import annotations

from listing_intel.enrich import (
    EnrichmentResult,
    Fact,
    content_words,
    is_covered,
    merge_facts,
    parse_facts,
    render_markdown,
)
from listing_intel.models import Address, Listing
from listing_intel.vision import ChatResult, Usage

ANCHOR = "Bright corner residence with floor to ceiling glass and ocean views. Pool, gym and valet."


def test_content_words_drops_stopwords() -> None:
    words = content_words("The unit has a large terrace with the ocean view")
    assert "terrace" in words
    assert "the" not in words
    assert "with" not in words


def test_covered_when_restating_anchor() -> None:
    assert is_covered("Ocean views", ANCHOR)
    assert is_covered("Pool, gym and valet", ANCHOR)


def test_partial_restatement_is_kept() -> None:
    # Only two of four content words are in the anchor: the statement still adds
    # the room, so the safe behaviour is to keep it.
    assert not is_covered("Ocean views from the living room", ANCHOR)


def test_not_covered_when_new() -> None:
    assert not is_covered("Keyless lock on the entry door", ANCHOR)


def test_parse_facts_accepts_fenced_json() -> None:
    payload = """```json
    {"facts": [
      {"bucket": "unit", "statement": "Keyless lock on the entry door", "confidence": 0.9},
      {"bucket": "garden", "statement": "Mature palms along the walkway", "confidence": 0.7}
    ]}
    ```"""
    facts = parse_facts(payload)
    assert len(facts) == 2
    assert facts[0].bucket == "unit"
    assert facts[1].bucket == "unit"  # unknown bucket falls back


def test_parse_facts_survives_prose() -> None:
    payload = 'Here you go: {"facts":[{"statement":"Glass shower in the master bath","confidence":0.8}]} Done.'
    facts = parse_facts(payload)
    assert facts[0].statement.startswith("Glass shower")


def test_merge_deduplicates() -> None:
    facts = [
        Fact("unit", "White quartz kitchen island", 0.6, [1]),
        Fact("unit", "A white quartz kitchen island with stools", 0.8, [2]),
        Fact("building", "Pool deck with pergola", 0.7, [3]),
    ]
    merged, count = merge_facts(facts)
    assert count == 1
    assert len(merged) == 2
    unit_fact = next(fact for fact in merged if fact.bucket == "unit")
    assert unit_fact.photos == [1, 2]
    assert unit_fact.confidence == 0.8


def test_render_markdown_has_sections() -> None:
    listing = Listing(address=Address(street_number="1", street_name="Main St", unit="5"))
    result = EnrichmentResult(photo_count=4, model="glm-5.3-flash")
    result.facts = [Fact("unit", "Keyless lock on the entry door", 0.9, [2])]
    markdown = render_markdown(listing, result)
    assert "Unit interior" in markdown
    assert "Keyless lock" in markdown
    assert "photos 2" in markdown


class _StubClient:
    model = "stub"

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls = 0

    def describe_images(self, images, prompt, system=None, **kwargs) -> ChatResult:
        self.calls += 1
        text = self.replies.pop(0)
        return ChatResult(text=text, usage=Usage(100, 50, 150, len(images)))


def test_enrich_drops_facts_already_in_anchor(tmp_path) -> None:
    from listing_intel.enrich import enrich

    for index in range(2):
        (tmp_path / f"{index}.jpg").write_bytes(b"x")
    listing = Listing(public_remarks=ANCHOR)
    client = _StubClient(
        [
            (
                '{"facts":[{"bucket":"unit","statement":"Ocean views","confidence":0.9},'
                '{"bucket":"unit","statement":"Keyless lock on the entry door","confidence":0.8}]}'
            )
        ]
    )
    result = enrich(client, listing, [tmp_path / "0.jpg", tmp_path / "1.jpg"])
    assert result.dropped_as_known == 1
    assert len(result.facts) == 1
    assert result.facts[0].statement.startswith("Keyless")
    assert result.usage.total_tokens == 150


def test_cyrillic_text_is_not_dropped_as_empty() -> None:
    # A non-English statement used to have no "content words" at all, so every
    # fact looked like a restatement and was dropped.
    assert content_words("Кухня с островом и барной стойкой")
    assert not is_covered("Кухня с островом и барной стойкой", "Corner unit with ocean views.")
    assert is_covered("Кухня с островом", "Кухня с островом и барной стойкой у окна")


def test_accented_words_are_content_words() -> None:
    assert "café" in content_words("Café with a terrace")
    assert not is_covered("Café with a terrace", "Corner unit with ocean views.")


def test_zero_images_means_zero_not_all() -> None:
    from listing_intel.enrich import EnrichmentResult, enrich  # noqa: F401  (import kept explicit)

    class Client:
        model = "stub"

        def describe_images(self, *args, **kwargs):
            raise AssertionError("no batch should be sent when max_images=0")

    listing = Listing(public_remarks="Corner unit.")
    result = enrich(Client(), listing, ["a.jpg", "b.jpg"], max_images=0)
    assert result.photo_count == 0
    assert result.batches == 0
    assert result.facts == []
