# Changelog

## 0.1.0 — 2026-12-04

First cut, licensed **BSD-3-Clause**. Everything below is covered by tests; the vision
client is stubbed in the test suite, so CI needs no API key.

### Added

- `VisionClient.for_provider()` with `zai` and `nvidia` presets, plus `extra` request
  fields; `NVIDIA_API_KEY` is accepted from the environment.
- `enrich --provider` flag.
- `docs/case-study.md` and three figures under `docs/assets/`.
- BSD-3-Clause licence instead of MIT.

### Verified

- First live call through the shipping path: `z-ai/glm-5.3-flash` (NVIDIA trial
  endpoint), 2 photos, **4,724 prompt + 171 completion tokens**, 6 facts parsed.
- First full listing through the same path: 26 photos, 6 requests, **68,818 prompt +
  1,625 completion tokens**, 56 facts, 2 dropped as already stated, 1 merged.
- `reasoning_effort` is lowered to `low`; the endpoint rejects `clear_thinking` as an
  unsupported parameter, so the preset does not send it.

### Changed before the public release

- `reso` no longer copies the whole source record into `raw` unless `--include-raw` is
  passed; `ListOfficeName` is not read at all.
- API keys are scoped per provider, so a `ZAI_API_KEY` is never sent to another host.
- `web` and the photo downloader accept `http(s)` only, follow redirects only into
  `http(s)`, and refuse a page over 10 MB or an image over 25 MB (also after gunzip).
- An anchor's `topology` path cannot leave the library directory, and an absolute path
  needs an explicit opt-in.
- An empty stack no longer matches an anchor.
- Fixes: Unicode-aware content words, cache key covers host/budget/extras, no sleep
  before giving up, `max_images=0`, `detect` fails loudly without pillow, metric
  `floorSize`, ZIP codes are not units, prices are not read out of `<script>`, room
  labels in the SVG, `examples/` loaded through `importlib.resources`.

### Sources

- RESO JSON loader with Bridge / Trestle field aliases and OData envelope support.
- Generic URL source: schema.org JSON-LD (`RealEstateListing`, `Place`, `Apartment`,
  `Offer`), Open Graph fallback, `<img>` / `data-src` / `srcset` gallery extraction.
- Unit number parser: floor, stack, tower prefix, penthouse, letter suffixes.

### Photo facts

- Batched multimodal calls, GLM-5.3 Flash by default.
- Deterministic post-filter: facts already present in the listing text are dropped,
  near-duplicates merged, unknown buckets folded into `unit`.
- Token accounting from the API, with a measured fallback estimate of ~3,700
  tokens/photo; on-disk response cache; `--dry-run` cost preview.

### Floor plans

- Anchor library with stack-first scoring and explicit refusal when no anchor exists.
- Topology format (rectangles + typed connections) compatible with the pilot artefacts.
- Dependency-free projection solver: uniform scale for the gross area, coordinate descent
  for per-room targets, hard constraints on overlaps, room width and connections.
- Diagnostics: overlaps, broken connections, unknown rooms, area closure.
- Standalone SVG renderer with doors, sliding doors, dimensions, scale bar and north arrow.

### CLI

- `web`, `reso`, `detect`, `enrich`, `plan`, `demo`.
- `demo` runs fully offline on synthetic data.

### Known limits

- Schematic geometry only; walls are collapsed into room boundaries.
- No metric depth, no image matching, no automatic extraction of a plan from a photo.
- Plan detection is a heuristic prefilter, not a classifier.
