# Method note: why the plan is transferred, not inferred

A narrative version with the two production buildings and their public pages is in
[case-study.md](case-study.md). This note keeps the measurements.

This is the evidence behind the design choice in `README.md`. It comes from two pilots
run on two Florida condominiums in November–December 2026 (building pages and aggregate
figures are in [case-study.md](case-study.md)):

* **Data pilot** — 167 residential records from a read-only RESO extract, 16,863 S3
  objects (originals + two thumbnail variants), 772 active-listing thumbnails scored for
  "looks like a plan", 112 plan thumbnails indexed from a saved page.
* **Blind reconstruction** — one unit rebuilt from eight interior photos with no access
  to any plan, no listing page, no database.

## 1. What the data pilot established

| Finding | Consequence for this library |
|---|---|
| 167 records collapse into **34 stack groups** | group by stack, not by listing |
| Stack 19 holds a 1,705 SF and a 1,865 SF line | group by **tower + stack + area variant** |
| Only 3 of 772 active thumbnails were real plans | detection must be cheap and pessimistic |
| The building's public plan library exists only as 200×115 thumbnails | never ship thumbnails as anchors |
| the secondary archive bucket was empty | do not build a fallback that assumes a second copy |

## 2. The blind run, and what it cost

Protocol: a separate agent received **only** eight photos and four facts (floor, 3 bed,
2.5 bath, 1,705 SF living + 155 SF terrace). It was forbidden to read the repository,
the reports, the plan of the anchor unit, the web, or the database. It returned fourteen
rooms with coordinates, then its own overlap and adjacency checks.

Reference: the printed plan of a sibling unit on the same stack, vectorised by hand.

| Metric | Result |
|---|---|
| Room count | 14 vs 13 |
| Corridors | 1 vs 3 |
| Closets | 4 vs 1 |
| Bounding box | 14.0 × 10.6 m vs 13.8 × 19.0 m |
| Bounding box area error | **−43.4%** |
| Long side error | −26.4% |
| Adjacency precision / recall / F1 | 42.9% / 75.0% / **0.545** |
| Mean shape IoU | **0.228** |
| Living / bedroom / bath area error | +3.4% / −3.8% / −2.3% |
| Kitchen area error | +14.0% |
| Kitchen IoU | **0.000** |
| Corridor area error | −63.8% |
| Closet area error | +194.3% |
| Terrace area error | 0.0% |

What this means, in one line: **area constraints work, geometry does not follow from
photos.** A model that is good at "this is a kitchen with an island" is not thereby good
at "the kitchen sits north-east of the hall, and the long axis runs 19 metres".

## 3. Why an anchor fixes it

The same unit rebuilt from the anchor plan of a sibling unit scored:

* exact topology (it is transferred, not guessed);
* gross living area within a fraction of a percent after one uniform scale;
* zero overlaps and zero broken connections after the projection solver.

The cost is a dependency: someone must supply one real plan per stack. That is a
deliberate trade — a plan library of 34 entries beats an unreliable reconstruction of 167
units.

## 4. What the solver does and does not do

The solver is a **local projection**: it moves walls on a shared coordinate grid until
per-room area targets are better satisfied, rejecting infeasible moves. On the shipped
demo it reduces the weighted room-area error from 5.7% to 4.7% in a few passes.

It is not a global optimiser. It cannot invent a room, split a room, or change the
topology. If the anchor is wrong, the result is wrong in the same way — which is why the
library refuses when no anchor exists instead of falling back to photos.

## 5. Token accounting, measured

Three measurements, kept side by side, because they bracket the real range:

| Run | Input | Result |
|---|---|---|
| Interactive pilot, 26 gallery photos + page | ~121,000 tokens total (seven duplicate uploads included) | ~3,700 per image |
| Pipeline call, 2 JPEGs at 1600×1066 (1.71 MP) | **4,724 prompt, 171 completion** | ~2,000 per image |
| Pipeline run, 26 JPEGs, batches of 5 | **68,818 prompt, 1,625 completion** | 2,647 per photo, overhead included |

The screenshots in the interactive run were larger and carried text, which is why they
cost more per image. `TOKENS_PER_IMAGE = 3700` therefore stays as the *planning* figure:
over-estimating a budget is safer than under-estimating it. For a 26-photo listing the
honest range is **52k–96k input tokens**, and `enrich --dry-run` prints the upper bound.

Batching has a visible cost: each request repeats the system prompt and the extraction
instructions, so 26 photos in batches of 5 cost 2,647 tokens per photo, while a single
batch of 2 cost about 2,360. Larger batches amortise the prompt; they also raise the
blast radius of one bad response.

The three rows all go through the shipping code path (`VisionClient` → `enrich` →
`parse_facts`), against `z-ai/glm-5.3-flash` with `reasoning_effort: low`.

## 6. Throughput is latency-bound, not rate-bound

The 26-photo run took **601.7 seconds for 6 requests** — about 100 seconds per request
of five 1.7 MP images. That is 0.6 requests per minute against a 40 RPM ceiling: the
provider's rate limit is 66× away from being the constraint.

Extrapolated over the 167 records of the pilot building at 26 photos each: 1,002
requests, roughly **28 hours sequentially**. Concurrency, not batch size, is the lever
that matters for a real backfill.

## 7. Duplicate detection needs a lower threshold

`merge_facts` defaults to cosine similarity 0.82. On the 26-photo run it merged one pair
out of 56 facts, yet six pairs above 0.70 are plainly the same observation seen in two
batches:

| Similarity | Pair |
|---|---|
| 0.80 | "Dining area furnished with a white rectangular table and six…" / "Dining area with white table and gray upholstered chairs" |
| 0.79 | two statements about the same sliding doors to the terrace |
| 0.74 | two statements about the same washer and dryer in the laundry closet |
| 0.70 | two statements about the same kitchen island |

Ten pairs sit above 0.65, but that band already holds one false positive (a bedroom
statement paired with a living-room one at 0.69). The default is **left at 0.82 on
purpose**: lowering it to 0.70 looks right on this sample and needs a labelled set
before it becomes the shipped behaviour, because a false merge silently deletes a fact.

## 8. Reproducing the numbers

The blind run and the data pilot are not published: their inputs are MLS records,
photographs of private interiors and tenant-specific notes. Only the method and the
aggregate metrics above are public. The synthetic example in
`src/listing_intel/examples/` exercises the same code path with no real data, and
`listing-intel demo` reproduces the solver figures from it offline.
