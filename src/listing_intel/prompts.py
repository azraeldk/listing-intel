"""Prompts. Short, explicit, JSON-only.

They are tuned for GLM-5.3 Flash: the model is asked for a single JSON object,
with the anchor text supplied verbatim and an explicit ban on restating it.
"""

from __future__ import annotations

PHOTO_FACTS_SYSTEM = (
    "You are a real-estate photo analyst. You describe only what is visible in the "
    "photographs. You never repeat facts that the listing text already states. "
    "You answer with one JSON object and nothing else."
)

PHOTO_FACTS_BATCH = """\
Listing text (the anchor). Do not restate any fact from it:
---
{anchor}
---

Photographs {photo_range} of the same property.

Extract facts visible in these photographs and absent from the text above.
Buckets: "setting" (around the building), "building" (the building), "unit" (interior).
One statement per fact, <= 25 words, no prices, no addresses, no agent names.
confidence 0.0-1.0 reflects visibility.

Return JSON only:
{{"facts":[{{"bucket":"setting|building|unit","statement":"...","confidence":0.0}}]}}
"""

