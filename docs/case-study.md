# Case study: two Florida condominiums

Two production buildings, two pilots, one library. The numbers below are aggregates
published with the owner's consent. Unit numbers, gallery links and anything describing
the inside of a specific apartment stay out of this repository on purpose: they are
client data and the consent covers aggregates only.

| Pilot | Building | Public page |
|---|---|---|
| Floor plans by anchor | a two-tower condominium, Sunny Isles Beach, FL | <https://400sunnyislescondofl.com/> |
| Photo facts | an oceanfront condominium, Hallandale Beach, FL | <https://2080oceancondo.com/> |

Both buildings are public, both sites are public, and neither is named in a way that
identifies a seller, a unit or a price.

## 1. Floor plans: what the data looked like

The first building is a two-tower condominium with a public plan library and a long
sales history. The read-only extract gave:

| Measure | Value |
|---|---:|
| Residential records | 167 |
| Active / closed | 23 / 144 |
| Stored photo objects (originals + 2 thumbnail variants) | 16,863 |
| Active-listing thumbnails scored for "looks like a plan" | 772 |
| Thumbnails that turned out to be real plans | **3** |
| Plans in the building's public plan library | 112 (200×115 px thumbnails only) |
| Stack groups after tower + stack + area grouping | 34 |
| Largest group | one stack with 15 listings and 589 photos |

Three findings changed the design:

1. **Stack alone is not a plan key.** One stack holds both a 1,705 SF and a 1,865 SF
   line. They look alike in a list and are different apartments. Grouping must be
   tower + stack + area variant.
2. **Plan detection is rare.** Three real plans in 772 thumbnails means a cheap
   white-background/line-density prefilter plus a human or model decision, not a
   classifier trained on nothing.
3. **The public plan library is a thumbnail index.** At 200×115 px it confirms which
   stack has which line; it cannot supply geometry. The geometric anchor has to be a
   full-size plan from a listing gallery.

## 2. The blind run: measuring the real error

One unit in the sample (3 bed / 2.5 bath, 1,705 SF, 32 photos) had no plan in its
gallery. A sibling unit on the same stack did.

To find out what photos alone are worth, a separate agent reconstructed the unit from
**eight interior photos** and four facts (floor, beds, baths, area). It had no access to
the plan, the page, the database or the web.

| Metric | Result |
|---|---:|
| Room count | 14 vs 13 |
| Bounding box | 14.0 × 10.6 m vs 13.8 × 19.0 m |
| Bounding box area error | **−43.4%** |
| Mean shape IoU | **0.228** |
| Adjacency precision / recall / F1 | 42.9% / 75.0% / 0.545 |
| Living / bedroom / bath area error | +3.4% / −3.8% / −2.3% |
| Kitchen area error | +14.0% |
| Kitchen shape IoU | **0.000** |
| Hallway area error | −63.8% |
| Closet area error | +194.3% |

![Blind reconstruction error](assets/blind-vs-anchor.png)

The pattern is consistent: **areas converge, shapes do not.** A model that recognises
"kitchen with an island" does not thereby know where the kitchen sits relative to the
hall, or that the apartment runs 19 metres along one axis.

## 3. What the anchor changed

The same unit rebuilt from the plan of its sibling, scaled to the 1,705 SF living area:

* topology transferred exactly — 13 rooms, 12 connections, the same stack;
* zero overlaps and zero broken connections after projection;
* gross living area matched to the record with a single uniform scale.

That result is what `listing-intel plan` reproduces, and it is why the library refuses
to guess when no anchor exists.

![Demo plan](assets/plan-1206.png)

*The image above is the offline demo on synthetic data, not a real unit — the real
plans and records are not redistributed.*

## 4. Photo facts: what the text does not say

The second pilot used one oceanfront listing: 26 gallery photos, a full listing page,
and a simple question — how much does the page **not** tell a buyer?

| Bucket | Facts found beyond the text |
|---|---:|
| Setting around the building | 7 |
| The building itself | 7 |
| The unit interior | 16 |
| **Total** | **30** |

The kinds of statement that survived the "already in the text" filter, with the
specifics replaced by their shape:

* the building sits on the first dune line, with the tennis courts and pool deck between
  the tower and the beach — no road to cross;
* the northern neighbours are close: two towers face the living-room windows, so the
  view is asymmetric;
* the entry door has a different access method from the lobby the listing describes;
* laundry is a separate room with two appliances, not a closet.

Cost, measured in an interactive session: **~121,000 tokens** for the page, 26 photos and
the synthesis, including seven duplicate image uploads caused by manual batching. The
pipeline removes that overhead: the same listing through `listing-intel enrich` cost
**68,818 prompt + 1,625 completion tokens** in six requests, and the duplicate uploads
disappear by construction. `listing-intel enrich --dry-run` prints the planning estimate
before any call.

## 5. What carried into the library

| Pilot lesson | Implementation |
|---|---|
| Anchor beats inference | `anchor.py`, `planner.py`, explicit refusal |
| Stack needs an area variant | `units.group_units`, `StackGroup.variant` |
| Photos are the weakest geometry source | blind mode is not implemented; no fallback |
| Facts must add to the text | `enrich.is_covered`, deterministic drop |
| Model output needs a cheap check | `check.py`: overlaps, links, area closure |
| Screenshots are not deliverables | `plan.svg` + `plan.json`, both regenerable |

## 6. Reproducing

The synthetic example in `src/listing_intel/examples/` exercises the same code path with
no real data:

```bash
listing-intel demo --out demo-out
```

Links: [first building](https://400sunnyislescondofl.com/) ·
[second building](https://2080oceancondo.com/) · [method note](method.md)
