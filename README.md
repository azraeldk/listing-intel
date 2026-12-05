# listing-intel

![CI](https://github.com/azraeldk/listing-intel/actions/workflows/ci.yml/badge.svg)
![License: BSD-3-Clause](https://img.shields.io/badge/license-BSD%203--Clause-blue)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Model: GLM-5.3 Flash](https://img.shields.io/badge/model-GLM--5.3%20Flash-2f6f6a)

**Listing text as the anchor. Photos for what it does not say. A sibling plan for geometry.**

`listing-intel` is a small, dependency-free Python library that turns a real-estate listing
into two things the listing itself usually lacks:

1. **Facts from the photographs** that the text does not state — the setting around the
   building, the building itself, and the interior of the unit.
2. **A floor plan**, taken from a known plan of the same vertical stack and adapted to the
   target unit, when no plan exists in the gallery or on the page.

Input can be a **URL** (any site with schema.org markup, Open Graph tags, or a plain image
gallery) or a **RESO JSON record** (Bridge Interactive, Trestle, or any Data Dictionary
feed). Output is JSON plus a standalone SVG.

Built for and tuned to **GLM-5.3 Flash**, with a pluggable client.

> **Status:** 0.1.0. Licensed BSD-3-Clause, so commercial reuse is allowed from the
> first commit. Reports of what is not covered yet are in
> [Honest limits](#honest-limits).

![Pipeline](docs/assets/pipeline.png)

## Why an anchor, and not "just look at the photos"

The library grew out of a measured pilot on 167 listings of one Florida building. A
blind photo-only reconstruction of one unit — eight interior photos, correct area, no
reference plan — produced a plausible apartment that was **geometrically wrong**:

| Metric | Reference plan | Blind reconstruction |
|---|---:|---:|
| Room areas | — | within ±4% for living, bedrooms, baths |
| Shape IoU (mean) | — | **0.23** |
| Bounding box area | 13.8 × 19.0 m | **−43%** |
| Kitchen position | — | **IoU 0.00** (wrong quadrant) |
| Adjacency F1 | — | 0.55 |

![Blind run error](docs/assets/blind-vs-anchor.png)

Photos carry materials, light and furniture; they do not carry the long axis of the
apartment. So the pipeline does not pretend to reconstruct geometry from scratch: it
**transfers** the topology of a sibling unit on the same stack and scales it to the
target area. Housekeeping details, including the full error table, are in
[docs/method.md](docs/method.md).

## Install

```bash
pip install -e ".[dev]"      # from a checkout, with tests and ruff
pip install "listing-intel[images]"   # after the PyPI release, with pillow
```

Python 3.10+. The core has **no required dependencies**; `pillow` is optional and only
used by the `detect` command.

## Quick start

```bash
listing-intel demo --out demo-out
```

Runs fully offline on a synthetic anchor, prints the solver improvement, and writes
`plan.json` + `plan.svg`. No API key, no network. The committed output of that run is
[docs/demo-plan.svg](docs/demo-plan.svg).

### From a URL

```bash
listing-intel web https://example.com/property/1206 --out out/1206 --download --max-photos 30
```

Extracts the listing from schema.org JSON-LD, falls back to Open Graph and `<img>`
galleries, and (with `--download`) fetches the photos by HTTP.

### From RESO JSON

```bash
listing-intel reso record.json --out out/record
```

Accepts `{"value": [...]}`, a bare record, or a list. Field aliases cover both the
current Data Dictionary and the older vendor spellings — see
[docs/reso-fields.md](docs/reso-fields.md).

### Facts from photos

```bash
export ZAI_API_KEY=<your-key>   # or NVIDIA_API_KEY with --provider nvidia
listing-intel enrich \
  --listing out/1206/listing.json \
  --photos out/1206/photos \
  --out out/1206/facts \
  --batch-size 4 --pause 1
```

Writes `facts.json` and `facts.md`. The model proposes; the pipeline removes. Any fact
whose content words are already in the listing text is dropped, near-duplicates are
merged, and an unknown bucket is folded into `unit` rather than silently dropped.

Estimate before spending:

```bash
listing-intel enrich ... --dry-run
# dry run: 26 photos, 7 batch(es), ~101100 input tokens
```

### Floor plan from an anchor

```bash
listing-intel plan \
  --listing out/1206/listing.json \
  --library anchors.json \
  --out out/1206 \
  --target-area auto
```

Prints the chosen anchor and its score, the solver's area error before/after, and the
diagnostics. Writes `plan.json` (topology + checks) and `plan.svg`.

## Anchor library

A plain JSON file pointing at topologies you already have. Nothing ships with real MLS
plans — that is deliberate.

```json
{
  "version": 1,
  "units": [
    {
      "anchor_id": "east-06-0806",
      "tower": "East",
      "stack": "06",
      "unit": "0806",
      "living_area_sf": 1210,
      "terrace_sf": 123,
      "floors": [4, 18],
      "topology": "plans/east-06-0806.json"
    }
  ]
}
```

Selection scores **stack** first (without it there is no match), then tower, penthouse
flag, area proximity and whether the anchor's floor range covers the target. A unit is
never silently matched to a different stack: the CLI exits with the closest candidate
listed and a non-zero code.

> Group by **tower + stack + area variant**, not stack alone. In the pilot, one stack held
> both a 1,705 SF and a 1,865 SF line — different plans under the same number.

## Topology format

Rooms are axis-aligned rectangles in metres; connections are typed and must sit on a
shared wall.

```json
{
  "rooms": [{"id": "living_1", "type": "living_room", "x": 0, "y": 0, "w": 5.6, "h": 5.2}],
  "connections": [{"from_room_id": "living_1", "to_room_id": "kitchen_1",
                   "wall_on_from_room": "E", "connection_type": "open",
                   "position_ratio": 0.5}]
}
```

`listing-intel` checks three things deterministically and reports them in `plan.json`:
room overlaps, connections without a shared wall, and area closure (rooms vs outline).
Warnings are separate from errors on purpose.

## The solver

`scipy` is not required. `solver.py` does what the pilot wanted SLSQP for, in a way that
fits a laptop:

1. a **uniform scale** fixes the gross living area exactly;
2. **coordinate descent** over the shared wall grid moves internal walls to hit per-room
   targets, rejecting any move that creates an overlap, collapses a room below
   `min_side`, or breaks a declared connection;
3. balconies are weighted 4× so a terrace never silently absorbs the error.

It is a local projection, not a global optimum — and it says so in the report.

## GLM-5.3 Flash specifics

- Default model: `glm-5.3-flash`; default base URL: `https://api.z.ai/api/paas/v4`.
- Key from `ZAI_API_KEY` / `GLM_API_KEY` (`NVIDIA_API_KEY` for `--provider nvidia`); the
  key is scoped to its provider, so a Z.ai token is never sent to another host, and it is
  never logged.
- Photos are sent as base64 data URIs, `batch-size` images per request (default 4).
- `--pause` adds a delay between calls, which keeps token burn predictable while you
  watch the counter.
- `--cache DIR` stores responses keyed by model + prompt + image hashes; re-runs are free
  and deterministic.
- Token accounting comes from the API `usage` block; when a provider omits it, the client
  estimates at ~3,700 tokens per photo (measured in the pilot) and flags
  `"estimated": true`. The planning figure is the conservative one: the measured cost of
  a 1.7 MP JPEG is closer to 2,500.

## Honest limits

- **Plans are schematic**, not surveys. Walls are collapsed into room boundaries; the
  `unallocated` figure only appears when the anchor itself has gaps.
- **No plan detection without vision.** `detect` is a cheap white/line-density prefilter;
  the final "is this a plan" decision belongs to the model or a human.
- **Anchor quality is the ceiling.** If the stack has no plan, the library refuses rather
  than inventing one.
- **Metric depth, SuperPoint/LightGlue and MASt3R are out of scope** for this package:
  they need a GPU stand and they solve a different problem (measuring, not transferring).
- **No data is bundled.** Examples are synthetic; bring your own records and plans.

## Case study

Two production buildings, [one in Sunny Isles Beach](https://400sunnyislescondofl.com/)
and [one in Hallandale Beach](https://2080oceancondo.com/): 167 records, 16,863 stored
photo objects, 772 thumbnails scored, three real plans found — and one blind
reconstruction that missed the shape of the apartment by 43%.

The full write-up, with the error tables and what each finding changed in the code, is
in [docs/case-study.md](docs/case-study.md). The synthetic demo output is
[docs/assets/plan-1206.png](docs/assets/plan-1206.png).

## Providers

The client speaks the OpenAI-compatible chat API, so the same code runs against
any host of the model. Two presets are built in:

| `--provider` | Base URL | Model id | Key variable | Notes |
|---|---|---|---|---|
| `zai` (default) | `https://api.z.ai/api/paas/v4` | `glm-5.3-flash` | `ZAI_API_KEY` | paid, direct |
| `nvidia` | `https://integrate.api.nvidia.com/v1` | `z-ai/glm-5.3-flash` | `NVIDIA_API_KEY` | free trial endpoint, ~40 requests/minute, up to 8 images per request |

```bash
listing-intel enrich --provider nvidia --listing listing.json --photos gallery/
```

The `nvidia` preset sends `reasoning_effort: low`: the endpoint defaults to `max`
thinking, which spends output tokens on reasoning before it answers. It does not send
`clear_thinking`, which that endpoint rejects. If the answer comes back empty while
reasoning is present, the client raises instead of returning nothing — that means the
token budget ran out mid-thought.

Measured on live calls: two 1.71 MP photos cost **4,724 prompt + 171 completion tokens**;
a 26-photo listing in batches of five cost **68,818 + 1,625** and took ten minutes, which
is 0.6 requests per minute against a 40 RPM ceiling. See [docs/method.md](docs/method.md)
for the range and for what the duplicate filter still misses.

For a commercial deployment read the terms of the host you pick: NVIDIA's trial
endpoint is governed by its API Trial Terms of Service, while the model weights are
MIT-licensed.

## Layout

```
src/listing_intel/
  models.py     Listing, Address, Photo
  reso.py       RESO JSON -> Listing (Bridge / Trestle aliases)
  web.py        URL -> Listing + page text (JSON-LD, OG, galleries)
  units.py      unit number -> tower / floor / stack / penthouse, grouping
  anchor.py     anchor library, scoring, refusal
  topology.py   rooms, connections, geometry
  solver.py     dependency-free constraint projection
  check.py      overlaps, broken links, area closure
  svg.py        standalone SVG renderer
  detect.py     "looks like a floor plan" prefilter
  enrich.py     photo facts with deterministic filtering
  vision.py     GLM chat client (urllib, retries, cache, usage)
  planner.py    anchor -> plan pipeline
  prompts.py    the two prompts, JSON-only
  cli.py        command line
  examples/     synthetic Bayline Tower fixture used by `demo`
```

## How this was built

Most of this library was written in **AutoClaw** agent sessions running GLM-5.3 Flash: the
audit before the public release, the privacy and security fixes, the tests and the release
checklist. The maintainer sets the rules and the acceptance criteria, reads every diff and
re-runs the checks — `pytest`, `ruff`, a clean wheel install, `listing-intel demo` — before
anything ships.

## Roadmap

- [ ] batch mode across a whole building, resume-safe
- [ ] plan detection through the vision model, not just heuristics
- [ ] anchor extraction from a plan image (labels + printed areas)
- [ ] optional metric-depth adapter behind an extra
- [ ] HTML report with the plan and the fact list side by side

## License

BSD 3-Clause. See [LICENSE](LICENSE). The licence is chosen for commercial reuse; the
only condition that matters in practice is keeping the copyright notice and not using
the authors' names to endorse derived products.
